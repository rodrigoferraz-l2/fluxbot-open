"""
Funcoes de operacao (preview + disparo) usadas pelos endpoints HTTP admin.

Mantem db/enviar_repasses.py e db/preview_mensagens.py INTOCADOS como CLI/fallback.
Aqui sao as versoes em funcao, sem input() interativo, retornando dados estruturados.
"""
import os
import sys
import time
import logging
import requests
from datetime import datetime
from typing import Optional

sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn
from mensagem import formatar_mensagem, formatar_apresentacao

log = logging.getLogger(__name__)

EVOLUTION_URL = os.environ.get("EVOLUTION_URL", "")
EVOLUTION_INSTANCE = os.environ.get("EVOLUTION_INSTANCE", "")
EVOLUTION_APIKEY = os.environ.get("EVOLUTION_APIKEY", "")
DELAY_ENTRE_ENVIOS = 5
DELAY_APRES_RELAT = 60


def _enriquecer_medico(conn, crm: str, competencia: str, mes_referencia: str) -> dict:
    """Coleta dados extras pra montar a mensagem: melhor mes, acumulado ano, liquido anterior."""
    melhor_row = conn.execute(
        "SELECT competencia, vlr_liquido FROM repasses WHERE crm = ? ORDER BY vlr_liquido DESC LIMIT 1",
        (crm,),
    ).fetchone()
    melhor_mes = dict(melhor_row) if melhor_row else None

    ano_ref = int(mes_referencia.split("-")[0])
    acum_row = conn.execute(
        "SELECT SUM(vlr_liquido) as total FROM repasses WHERE crm = ? AND mes_referencia LIKE ?",
        (crm, f"{ano_ref}-%"),
    ).fetchone()
    acumulado_ano = acum_row["total"] if acum_row else None

    ano, mes = map(int, competencia.split("-"))
    comp_ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"
    ant_row = conn.execute(
        "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?",
        (crm, comp_ant),
    ).fetchone()
    liquido_anterior = ant_row["vlr_liquido"] if ant_row else None

    return {
        "melhor_mes": melhor_mes,
        "acumulado_ano": acumulado_ano,
        "liquido_anterior": liquido_anterior,
    }


def gerar_preview_estruturado(competencia: str, conn=None) -> dict:
    """Retorna lista estruturada de medicos com mensagem formatada + status.

    Cada item:
      crm, nome, telefone, sexo, vlr_bruto, vlr_liquido, mensagem_enviada,
      vai_disparar (bool), motivo_skip (str|None), mensagem (str)
    """
    own_conn = conn is None
    if own_conn:
        conn = get_conn()
    try:
        rows = conn.execute("""
            SELECT m.crm, m.nome, m.telefone, m.link_powerbi, m.rateio_fixo, m.ativo, m.sexo,
                   m.apresentacao_enviada,
                   r.competencia, r.mes_referencia, r.vlr_produtividade, r.vlr_cirurgia,
                   r.vlr_consulta, r.vlr_bruto, r.vlr_imposto, r.vlr_rateio,
                   r.vlr_glosa, r.vlr_liquido, r.variacao_pct, r.num_procedimentos,
                   r.mensagem_enviada, r.id as repasse_id
            FROM repasses r
            JOIN medicos m ON m.crm = r.crm
            WHERE r.competencia = ? AND m.ativo = 1
            ORDER BY m.nome
        """, (competencia,)).fetchall()

        resultado = []
        for row in rows:
            med = dict(row)
            rep = dict(row)
            motivo_skip = None
            vai_disparar = True

            if med["mensagem_enviada"]:
                motivo_skip = "ja_enviado"
                vai_disparar = False
            elif not med["telefone"]:
                motivo_skip = "sem_telefone"
                vai_disparar = False
            elif rep["vlr_bruto"] == 0:
                motivo_skip = "bruto_zero"
                vai_disparar = False
            elif rep["vlr_liquido"] < 0:
                motivo_skip = "liquido_negativo"
                vai_disparar = False

            extras = _enriquecer_medico(conn, med["crm"], rep["competencia"], rep["mes_referencia"])
            try:
                mensagem = formatar_mensagem(
                    med, rep,
                    extras["melhor_mes"],
                    extras["acumulado_ano"],
                    extras["liquido_anterior"],
                )
            except Exception as e:
                mensagem = f"(erro ao formatar: {e})"
                vai_disparar = False
                motivo_skip = motivo_skip or "erro_formatacao"

            resultado.append({
                "crm": med["crm"],
                "nome": med["nome"],
                "telefone": med["telefone"] or "",
                "sexo": med["sexo"],
                "vlr_bruto": rep["vlr_bruto"],
                "vlr_liquido": rep["vlr_liquido"],
                "mensagem_enviada": bool(med["mensagem_enviada"]),
                "apresentacao_enviada": bool(med.get("apresentacao_enviada", 0)),
                "vai_disparar": vai_disparar,
                "motivo_skip": motivo_skip,
                "mensagem": mensagem,
            })

        # totais agregados
        total = len(resultado)
        a_disparar = sum(1 for r in resultado if r["vai_disparar"])
        ja_enviados = sum(1 for r in resultado if r["motivo_skip"] == "ja_enviado")
        sem_telefone = sum(1 for r in resultado if r["motivo_skip"] == "sem_telefone")
        bruto_zero = sum(1 for r in resultado if r["motivo_skip"] == "bruto_zero")
        liq_neg = sum(1 for r in resultado if r["motivo_skip"] == "liquido_negativo")

        return {
            "competencia": competencia,
            "total": total,
            "a_disparar": a_disparar,
            "ja_enviados": ja_enviados,
            "sem_telefone": sem_telefone,
            "bruto_zero": bruto_zero,
            "liquido_negativo": liq_neg,
            "medicos": resultado,
        }
    finally:
        if own_conn:
            conn.close()


def _enviar_evolution(telefone: str, texto: str) -> bool:
    """Envio direto via Evolution API. Levanta excecao em falha HTTP."""
    if not (EVOLUTION_URL and EVOLUTION_INSTANCE and EVOLUTION_APIKEY):
        raise RuntimeError("EVOLUTION_URL/INSTANCE/APIKEY nao configurados no .env")
    url = f"{EVOLUTION_URL}/message/sendText/{EVOLUTION_INSTANCE}"
    headers = {"apikey": EVOLUTION_APIKEY, "Content-Type": "application/json"}
    r = requests.post(url, headers=headers, json={"number": telefone, "text": texto}, timeout=15)
    r.raise_for_status()
    return True


def disparar_competencia(
    competencia: str,
    crms_aprovados: Optional[list] = None,
    dry_run: bool = True,
    conn=None,
) -> dict:
    """Dispara mensagens para a competencia.

    Args:
        competencia: 'YYYY-MM'
        crms_aprovados: lista de CRMs aprovados pra disparar. Se None, dispara todos com vai_disparar=True
        dry_run: se True, nao faz envio real, so retorna o que SERIA feito
        conn: conexao opcional (pra testes)

    Retorna:
        {
          competencia, dry_run, total_avaliados, disparados, ignorados, falhas,
          detalhes: [{crm, nome, status, erro?, apresentacao_enviada_agora?}]
        }
    """
    own_conn = conn is None
    if own_conn:
        conn = get_conn()

    detalhes = []
    disparados = 0
    ignorados = 0
    falhas = 0

    try:
        preview = gerar_preview_estruturado(competencia, conn=conn)
        medicos = preview["medicos"]
        crms_aprovados_set = set(crms_aprovados) if crms_aprovados is not None else None

        for med in medicos:
            crm = med["crm"]
            nome = med["nome"]
            telefone = med["telefone"]

            # filtro por aprovacao manual
            if crms_aprovados_set is not None and crm not in crms_aprovados_set:
                detalhes.append({"crm": crm, "nome": nome, "status": "nao_aprovado"})
                ignorados += 1
                continue

            if not med["vai_disparar"]:
                detalhes.append({"crm": crm, "nome": nome, "status": med["motivo_skip"]})
                ignorados += 1
                continue

            if dry_run:
                detalhes.append({"crm": crm, "nome": nome, "status": "dry_run_ok"})
                disparados += 1
                continue

            # disparo real
            try:
                apresentacao_enviada_agora = False
                if not med["apresentacao_enviada"]:
                    # busca dados completos do medico pra apresentacao
                    med_row = conn.execute(
                        "SELECT crm, nome, sexo FROM medicos WHERE crm = ?", (crm,)
                    ).fetchone()
                    apres = formatar_apresentacao(dict(med_row))
                    _enviar_evolution(telefone, apres)
                    conn.execute(
                        "UPDATE medicos SET apresentacao_enviada = 1 WHERE crm = ?",
                        (crm,),
                    )
                    conn.commit()
                    apresentacao_enviada_agora = True
                    time.sleep(DELAY_APRES_RELAT)

                _enviar_evolution(telefone, med["mensagem"])
                # marca repasse como enviado
                conn.execute("""
                    UPDATE repasses
                    SET mensagem_enviada = 1, data_envio = ?
                    WHERE competencia = ? AND crm = ?
                """, (datetime.now().isoformat(), competencia, crm))
                conn.commit()

                detalhes.append({
                    "crm": crm, "nome": nome, "status": "enviado",
                    "apresentacao_enviada_agora": apresentacao_enviada_agora,
                })
                disparados += 1
                time.sleep(DELAY_ENTRE_ENVIOS)
            except Exception as e:
                log.exception(f"falha enviando para {crm} {nome}")
                detalhes.append({"crm": crm, "nome": nome, "status": "falha", "erro": str(e)[:200]})
                falhas += 1

        return {
            "competencia": competencia,
            "dry_run": dry_run,
            "total_avaliados": len(medicos),
            "disparados": disparados,
            "ignorados": ignorados,
            "falhas": falhas,
            "detalhes": detalhes,
        }
    finally:
        if own_conn:
            conn.close()
