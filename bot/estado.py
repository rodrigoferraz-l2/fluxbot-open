"""
Rastreia o estado da conversa por número de telefone.
Persiste na tabela `conversas` do banco.
"""
import os
import sys
import json
import time as _time
import sqlite3
from datetime import datetime, timedelta
from typing import Optional

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "db"))
from schema import DB_PATH


def init_estado_db():
    """Inicializa tabelas do estado da conversa. Chamar uma vez no startup."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS conversas (
            telefone              TEXT PRIMARY KEY,
            estado                TEXT NOT NULL DEFAULT 'novo',
            ultima_msg            TEXT,
            falhas_consecutivas   INTEGER DEFAULT 0
        )
    """)
    try:
        conn.execute("ALTER TABLE conversas ADD COLUMN falhas_consecutivas INTEGER DEFAULT 0")
    except Exception:
        pass
    conn.execute("""
        CREATE TABLE IF NOT EXISTS historico_turnos (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            telefone  TEXT NOT NULL,
            role      TEXT NOT NULL,
            content   TEXT NOT NULL,
            criado_em TEXT NOT NULL
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_hist_tel ON historico_turnos(telefone, id)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS msg_dedup (
            msg_id    TEXT PRIMARY KEY,
            criado_em TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS rate_limit (
            telefone  TEXT NOT NULL,
            ts        TEXT NOT NULL
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_rl_tel ON rate_limit(telefone, ts)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS mensagens_log (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            telefone          TEXT NOT NULL,
            crm               TEXT,
            jid               TEXT,
            direcao           TEXT NOT NULL,
            conteudo          TEXT,
            intencao          TEXT,
            evolution_msg_id  TEXT,
            criado_em         TEXT NOT NULL
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_msgs_log_tempo ON mensagens_log(criado_em DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_msgs_log_tel ON mensagens_log(telefone, criado_em DESC)"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pendente_disambiguacao (
            telefone   TEXT PRIMARY KEY,
            payload    TEXT NOT NULL,
            expires_at INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS conversa_contexto (
            telefone       TEXT PRIMARY KEY,
            ultima_intent  TEXT NOT NULL,
            ultimos_params TEXT NOT NULL,
            atualizado_em  INTEGER NOT NULL
        )
    """)
    conn.commit()
    conn.close()


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_estado(telefone: str) -> str:
    """Retorna o estado atual da conversa ('novo' se nunca interagiu ou +24h sem atividade)."""
    conn = _conn()
    row = conn.execute("SELECT estado, ultima_msg FROM conversas WHERE telefone = ?", (telefone,)).fetchone()
    conn.close()
    if not row:
        return "novo"
    if row["ultima_msg"]:
        try:
            ultima = datetime.fromisoformat(row["ultima_msg"])
            if datetime.now() - ultima > timedelta(hours=24):
                return "novo"
        except (ValueError, TypeError):
            pass
    return row["estado"]


def set_estado(telefone: str, estado: str):
    conn = _conn()
    conn.execute("""
        INSERT INTO conversas (telefone, estado, ultima_msg)
        VALUES (?, ?, ?)
        ON CONFLICT(telefone) DO UPDATE SET estado = excluded.estado, ultima_msg = excluded.ultima_msg
    """, (telefone, estado, datetime.now().isoformat()))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Cache LID → telefone real
# ---------------------------------------------------------------------------

def _ensure_lid_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS lid_cache (
            lid          TEXT PRIMARY KEY,
            telefone     TEXT NOT NULL,
            atualizado_em TEXT
        )
    """)
    try:
        conn.execute("ALTER TABLE lid_cache ADD COLUMN atualizado_em TEXT")
    except Exception:
        pass
    conn.commit()


def get_telefone_por_lid(lid: str) -> Optional[str]:
    conn = _conn()
    _ensure_lid_table(conn)
    row = conn.execute(
        "SELECT telefone FROM lid_cache WHERE lid = ?"
        " AND (atualizado_em IS NULL OR atualizado_em >= datetime('now', '-30 days'))",
        (lid,)
    ).fetchone()
    conn.close()
    return row["telefone"] if row else None


def get_falhas(telefone: str) -> int:
    conn = _conn()
    row = conn.execute("SELECT falhas_consecutivas FROM conversas WHERE telefone = ?", (telefone,)).fetchone()
    conn.close()
    return int(row["falhas_consecutivas"]) if row and row["falhas_consecutivas"] else 0


def incrementar_falhas(telefone: str):
    conn = _conn()
    conn.execute("""
        INSERT INTO conversas (telefone, estado, ultima_msg, falhas_consecutivas)
        VALUES (?, 'ativo', ?, 1)
        ON CONFLICT(telefone) DO UPDATE SET
            falhas_consecutivas = COALESCE(falhas_consecutivas, 0) + 1,
            ultima_msg = excluded.ultima_msg
    """, (telefone, datetime.now().isoformat()))
    conn.commit()
    conn.close()


def resetar_falhas(telefone: str):
    conn = _conn()
    conn.execute("UPDATE conversas SET falhas_consecutivas = 0 WHERE telefone = ?", (telefone,))
    conn.commit()
    conn.close()


def salvar_lid(lid: str, telefone: str):
    conn = _conn()
    _ensure_lid_table(conn)
    conn.execute("""
        INSERT INTO lid_cache (lid, telefone, atualizado_em) VALUES (?, ?, ?)
        ON CONFLICT(lid) DO UPDATE SET telefone = excluded.telefone, atualizado_em = excluded.atualizado_em
    """, (lid, telefone, datetime.now().isoformat()))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Verificação pendente de LID — duas etapas: CRM + últimos 4 dígitos do telefone
# ---------------------------------------------------------------------------

# Bloqueio após esgotar as tentativas de identidade. O RUNBOOK sempre anunciou
# 15min; até 2026-08-21 não existia — o código apagava a pendência e a mensagem
# seguinte reabria a rodada com o contador zerado. Como o caminho LID retorna
# antes do rate limit (bot/webhook.py:695 vs :802), não havia freio nenhum.
BLOQUEIO_VERIFICACAO_MIN = 15


def _ensure_verificacao_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS verificacao_pendente (
            lid           TEXT PRIMARY KEY,
            etapa         TEXT NOT NULL DEFAULT 'crm',
            crm           TEXT,
            tentativas    INTEGER NOT NULL DEFAULT 0,
            criado_em     TEXT NOT NULL,
            bloqueado_ate TEXT
        )
    """)
    # migração: adiciona colunas novas em bancos existentes
    for col in ["etapa TEXT NOT NULL DEFAULT 'crm'", "crm TEXT", "bloqueado_ate TEXT"]:
        try:
            conn.execute(f"ALTER TABLE verificacao_pendente ADD COLUMN {col}")
        except Exception:
            pass
    conn.commit()


def verificacao_bloqueada(lid: str) -> Optional[int]:
    """Segundos restantes de bloqueio, ou None se livre.

    Consultada ANTES de qualquer etapa da verificação: enquanto devolve número,
    nenhuma tentativa de CRM ou de dígitos pode ser avaliada.
    """
    conn = _conn()
    _ensure_verificacao_table(conn)
    row = conn.execute(
        "SELECT bloqueado_ate FROM verificacao_pendente WHERE lid = ?", (lid,)
    ).fetchone()
    conn.close()
    if not row or not row["bloqueado_ate"]:
        return None
    try:
        ate = datetime.fromisoformat(row["bloqueado_ate"])
    except (TypeError, ValueError):
        return None
    restante = (ate - datetime.now()).total_seconds()
    return int(restante) if restante > 0 else None


def bloquear_verificacao(lid: str, minutos: int = BLOQUEIO_VERIFICACAO_MIN):
    """Bloqueia o LID e zera o progresso — a linha PERMANECE.

    Apagar a linha era o bug: sem ela, a mensagem seguinte caía no ramo de
    "nenhuma verificação em andamento" e recomeçava do zero.
    """
    ate = (datetime.now() + timedelta(minutes=minutos)).isoformat()
    conn = _conn()
    _ensure_verificacao_table(conn)
    conn.execute("""
        INSERT INTO verificacao_pendente (lid, etapa, crm, tentativas, criado_em, bloqueado_ate)
        VALUES (?, 'crm', NULL, 0, ?, ?)
        ON CONFLICT(lid) DO UPDATE SET
            etapa = 'crm', crm = NULL, tentativas = 0, bloqueado_ate = excluded.bloqueado_ate
    """, (lid, datetime.now().isoformat(), ate))
    conn.commit()
    conn.close()


def iniciar_verificacao(lid: str):
    """Inicia fluxo de verificação — etapa 1: aguardando CRM."""
    conn = _conn()
    _ensure_verificacao_table(conn)
    # WHERE: não reabre rodada nem move criado_em enquanto o bloqueio vale —
    # sem isso o atacante zeraria o cooldown só mandando outra mensagem.
    conn.execute("""
        INSERT INTO verificacao_pendente (lid, etapa, crm, tentativas, criado_em)
        VALUES (?, 'crm', NULL, 0, ?)
        ON CONFLICT(lid) DO UPDATE SET
            etapa = 'crm', crm = NULL, tentativas = 0, criado_em = excluded.criado_em
        WHERE verificacao_pendente.bloqueado_ate IS NULL
           OR verificacao_pendente.bloqueado_ate <= datetime('now', 'localtime')
    """, (lid, datetime.now().isoformat()))
    conn.commit()
    conn.close()


def avancar_verificacao_para_telefone(lid: str, crm: str):
    """Avança para etapa 2: CRM confirmado, aguardando últimos 4 dígitos do telefone."""
    conn = _conn()
    _ensure_verificacao_table(conn)
    conn.execute("""
        UPDATE verificacao_pendente SET etapa = 'telefone', crm = ?, tentativas = 0
        WHERE lid = ?
    """, (crm, lid))
    conn.commit()
    conn.close()


def get_verificacao_pendente(lid: str) -> Optional[dict]:
    """Retorna {'etapa': str, 'crm': str|None, 'tentativas': int} ou None."""
    conn = _conn()
    _ensure_verificacao_table(conn)
    row = conn.execute(
        "SELECT etapa, crm, tentativas FROM verificacao_pendente WHERE lid = ?"
        " AND criado_em >= datetime('now', '-1 hour')"
        " AND (bloqueado_ate IS NULL OR bloqueado_ate <= ?)",
        (lid, datetime.now().isoformat())
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def incrementar_tentativa_verificacao(lid: str):
    conn = _conn()
    _ensure_verificacao_table(conn)
    conn.execute(
        "UPDATE verificacao_pendente SET tentativas = tentativas + 1 WHERE lid = ?", (lid,)
    )
    conn.commit()
    conn.close()


def remover_verificacao_pendente(lid: str):
    conn = _conn()
    _ensure_verificacao_table(conn)
    conn.execute("DELETE FROM verificacao_pendente WHERE lid = ?", (lid,))
    conn.commit()
    conn.close()


# manter compatibilidade com chamadas antigas (inicio do fluxo)
def salvar_verificacao_pendente(lid: str):
    iniciar_verificacao(lid)


# ---------------------------------------------------------------------------
# Histórico de turnos (multi-turn context para o classificador)
# ---------------------------------------------------------------------------

def get_historico(telefone: str, n: int = 6) -> list:
    """Retorna os últimos n turnos da conversa como lista de dicts {role, content}.
    n=6 → 3 pares user/assistant. Ignora turnos de sessões encerradas (+24h).
    """
    conn = _conn()
    rows = conn.execute("""
        SELECT role, content FROM historico_turnos
        WHERE telefone = ?
          AND criado_em >= datetime('now', '-24 hours')
        ORDER BY id DESC
        LIMIT ?
    """, (telefone, n)).fetchall()
    conn.close()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def adicionar_turno(telefone: str, role: str, content: str):
    """Salva um turno no histórico. Mantém no máximo 20 turnos por telefone."""
    conn = _conn()
    conn.execute(
        "INSERT INTO historico_turnos (telefone, role, content, criado_em) VALUES (?, ?, ?, ?)",
        (telefone, role, content, datetime.now().isoformat()),
    )
    conn.execute("""
        DELETE FROM historico_turnos
        WHERE telefone = ? AND id NOT IN (
            SELECT id FROM historico_turnos WHERE telefone = ? ORDER BY id DESC LIMIT 20
        )
    """, (telefone, telefone))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Deduplicação de mensagens (persiste entre restarts)
# ---------------------------------------------------------------------------

def ja_processado(msg_id: str) -> bool:
    """Retorna True se msg_id já foi visto na última hora. Registra se não foi.

    Atômico: usa INSERT OR IGNORE — se total_changes == 0, a linha já existia."""
    conn = _conn()
    try:
        conn.execute("DELETE FROM msg_dedup WHERE criado_em < datetime('now', '-1 hour')")
        cur = conn.execute(
            "INSERT OR IGNORE INTO msg_dedup (msg_id, criado_em) VALUES (?, ?)",
            (msg_id, datetime.now().isoformat()),
        )
        ja_existia = cur.rowcount == 0
        conn.commit()
        return ja_existia
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Rate limiting persistente
# ---------------------------------------------------------------------------

RATE_LIMIT_MAX    = 10
RATE_LIMIT_JANELA = 60  # segundos


def checar_rate_limit(telefone: str) -> bool:
    """Retorna True se dentro do limite, False se excedeu. Persiste entre restarts.

    Atômico: BEGIN IMMEDIATE garante exclusão mútua entre checagem e insert."""
    conn = _conn()
    try:
        conn.isolation_level = None  # controle manual de transação
        conn.execute("BEGIN IMMEDIATE")
        janela = (datetime.now() - timedelta(seconds=RATE_LIMIT_JANELA)).isoformat()
        conn.execute("DELETE FROM rate_limit WHERE ts < ?", (janela,))
        count = conn.execute(
            "SELECT COUNT(*) FROM rate_limit WHERE telefone = ?", (telefone,)
        ).fetchone()[0]
        if count >= RATE_LIMIT_MAX:
            conn.execute("COMMIT")
            return False
        conn.execute(
            "INSERT INTO rate_limit (telefone, ts) VALUES (?, ?)",
            (telefone, datetime.now().isoformat()),
        )
        conn.execute("COMMIT")
        return True
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Log de mensagens WhatsApp (para admin externo)
# ---------------------------------------------------------------------------

import re as _re_pii

_RE_CPF = _re_pii.compile(r'\b(\d{3}\.?\d{3}\.?\d{3}-?\d{2}|\d{11})\b')
_RE_TEL_BR = _re_pii.compile(r'(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4,5}[-\s]?\d{4}')
_RE_EMAIL = _re_pii.compile(r'\b[\w._%+-]+@[\w.-]+\.[A-Za-z]{2,}\b')


def _redact_pii(texto: str) -> str:
    """Mascara CPF, telefone e e-mail em texto livre antes de persistir."""
    if not texto:
        return texto
    t = _RE_CPF.sub('***CPF***', texto)
    t = _RE_TEL_BR.sub('***TEL***', t)
    t = _RE_EMAIL.sub('***EMAIL***', t)
    return t


from bot.privacidade import INTENTS_PRIVADOS, registro_privado


def gravar_mensagem_log(
    telefone: str,
    direcao: str,
    conteudo: str,
    jid: Optional[str] = None,
    crm: Optional[str] = None,
    intencao: Optional[str] = None,
    evolution_msg_id: Optional[str] = None,
    criado_em_override: Optional[str] = None,
) -> Optional[int]:
    """Grava uma linha em mensagens_log com PII redacted (CPF/tel/email).
    Retorna o id da linha (ou None em falha) — usado pra preencher intencao/crm
    depois da classificação. NUNCA levanta exceção — o fluxo do bot não pode
    parar por causa de log."""
    try:
        if intencao in INTENTS_PRIVADOS:
            conteudo_safe = registro_privado(intencao)
        else:
            conteudo_safe = _redact_pii(conteudo) if direcao == "in" else conteudo
        conn = _conn()
        cur = conn.execute(
            """INSERT INTO mensagens_log
                 (telefone, crm, jid, direcao, conteudo, intencao,
                  evolution_msg_id, criado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (telefone, crm, jid, direcao, conteudo_safe, intencao,
             evolution_msg_id,
             criado_em_override or datetime.now().isoformat()),
        )
        row_id = cur.lastrowid
        conn.commit()
        conn.close()
        return row_id
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"gravar_mensagem_log falhou: {e}")
        return None


def atualizar_mensagem_log(row_id: Optional[int], intencao: Optional[str] = None,
                           crm: Optional[str] = None) -> None:
    """Preenche intencao/crm numa linha já gravada do mensagens_log (a linha 'in'
    é gravada ANTES da classificação, de propósito — nunca perder o inbound).
    Tolerante a falha, como todo o logging."""
    if not row_id:
        return
    try:
        conn = _conn()
        conn.execute(
            "UPDATE mensagens_log SET intencao = COALESCE(?, intencao), crm = COALESCE(?, crm), conteudo = COALESCE(?, conteudo) WHERE id = ?",
            (intencao, crm, registro_privado(intencao) if intencao in INTENTS_PRIVADOS else None, row_id),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f"atualizar_mensagem_log falhou: {e}")


# ---------------------------------------------------------------------------
# Disambiguação pendente (paciente com vários candidatos) — persistente
# ---------------------------------------------------------------------------

def set_pendente_disambiguacao(telefone: str, dados: dict, ttl_seconds: int = 300) -> None:
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO pendente_disambiguacao (telefone, payload, expires_at) VALUES (?, ?, ?)",
        (telefone, json.dumps(dados), int(_time.time()) + ttl_seconds),
    )
    conn.commit()
    conn.close()


def get_pendente_disambiguacao(telefone: str) -> Optional[dict]:
    conn = _conn()
    row = conn.execute(
        "SELECT payload, expires_at FROM pendente_disambiguacao WHERE telefone = ?",
        (telefone,),
    ).fetchone()
    if not row:
        conn.close()
        return None
    if row["expires_at"] < int(_time.time()):
        conn.execute("DELETE FROM pendente_disambiguacao WHERE telefone = ?", (telefone,))
        conn.commit()
        conn.close()
        return None
    conn.close()
    try:
        return json.loads(row["payload"])
    except Exception:
        return None


def clear_pendente_disambiguacao(telefone: str) -> None:
    conn = _conn()
    conn.execute("DELETE FROM pendente_disambiguacao WHERE telefone = ?", (telefone,))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Contexto conversacional curto (I — memória de 10min)
# ---------------------------------------------------------------------------

_CONTEXTO_TTL_SECONDS = 600  # 10 min


def set_contexto(telefone: str, intent: str, params: dict) -> None:
    """Registra último intent + params do médico pra interpretar perguntas seguintes ambíguas."""
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO conversa_contexto (telefone, ultima_intent, ultimos_params, atualizado_em) VALUES (?, ?, ?, ?)",
        (telefone, intent, json.dumps(params or {}), int(_time.time())),
    )
    conn.commit()
    conn.close()


def get_contexto(telefone: str) -> Optional[dict]:
    """Retorna {'intent': ..., 'params': {...}} se há contexto dentro do TTL, senão None."""
    conn = _conn()
    row = conn.execute(
        "SELECT ultima_intent, ultimos_params, atualizado_em FROM conversa_contexto WHERE telefone = ?",
        (telefone,),
    ).fetchone()
    if not row:
        conn.close()
        return None
    if int(_time.time()) - row["atualizado_em"] > _CONTEXTO_TTL_SECONDS:
        conn.execute("DELETE FROM conversa_contexto WHERE telefone = ?", (telefone,))
        conn.commit()
        conn.close()
        return None
    conn.close()
    try:
        params = json.loads(row["ultimos_params"])
    except Exception:
        params = {}
    return {"intent": row["ultima_intent"], "params": params}


def clear_contexto(telefone: str) -> None:
    conn = _conn()
    conn.execute("DELETE FROM conversa_contexto WHERE telefone = ?", (telefone,))
    conn.commit()
    conn.close()


def listar_mensagens_log(
    desde: Optional[str] = None,
    limit: int = 500,
) -> list:
    """Lista mensagens mais recentes primeiro (uso: rota /snapshot/mensagens)."""
    conn = _conn()
    sql = "SELECT * FROM mensagens_log"
    params: list = []
    if desde:
        sql += " WHERE criado_em >= ?"
        params.append(desde)
    sql += " ORDER BY criado_em DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]
