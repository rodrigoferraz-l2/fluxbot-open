"""
Sync FluxBot SQLite → FluxBoard Supabase.

Plugado ao final de db/atualizar_db_sharepoint.py.
Best-effort: nunca propaga exception pro caller.

Spec: docs/superpowers/specs/2026-06-10-fluxbot-supabase-sync-design.md
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from datetime import date

import requests
from supabase import create_client, Client

logger = logging.getLogger(__name__)

DEMO_UUID = "00000000-0000-0000-0000-000000000001"
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

# CRMs de teste (seed_teste.MEDICOS_TESTE): ANA EXEMPLO, BRUNO TESTE, CARLA DEMO.
# Ficam no SQLite pra testar o bot, mas NUNCA vão pro FluxBoard (senão poluem os
# relatórios do médico com dado fake). Cobre variações de crm entre seed e DB.
# "nan" não é médico: é a linha-cabeçalho da própria clínica (GLOSA ACATADA MR,
# cód. 11362) que um import antigo transformou em registro — o Supabase rejeita
# e o sync logava 7-8 erros por rodada (achado 2026-08-10).
CRMS_TESTE = ("T001", "0001", "999001", "999002", "T003", "nan")


def assert_safe_target(clinic_id: str) -> None:
    """Bloqueia escrita acidental em clínicas erradas.

    Levanta ValueError se:
    - clinic_id for o UUID da Demo Alpha (seed)
    - clinic_id for vazio ou não bater formato UUID
    """
    if not clinic_id or not _UUID_RE.match(clinic_id.lower()):
        raise ValueError(f"clinic_id inválido: {clinic_id!r}")
    if clinic_id == DEMO_UUID:
        raise ValueError(f"Bloqueado: target é Demo Alpha ({DEMO_UUID})")


def _competencia_to_date(competencia: str) -> str:
    """'2026-05' → '2026-05-01' pra coluna date do Supabase."""
    if not competencia or len(competencia) != 7:
        raise ValueError(f"competencia inválida: {competencia!r}")
    return f"{competencia}-01"


def map_repasse(row: dict, clinic_id: str, status: str = "final",
                doctor_id: str | None = None) -> dict:
    """Mapeia 1 linha de FluxBot.repasses pro payload de FluxBoard.repasses.

    `row` deve responder a `row[key]` (dict ou sqlite3.Row).

    `doctor_id` (FluxBoard.profiles.id, resolvido do CRM via `_carregar_doctor_map`)
    só entra no payload quando NÃO é None — porque o upsert atualiza toda coluna
    presente, e mandar None sobrescreveria com null um doctor_id que o trigger
    de signup (migration 0004) já tenha amarrado. CRM sem médico cadastrado fica
    fora do payload → coluna intacta (segue amarrada por CRM na RLS).

    `source_pdf_id` NÃO é enviado: o SQLite do FluxBot não persiste referência
    ao PDF de origem (tabela `repasses` não tem coluna de proveniência) — não há
    fonte pra popular. Coberto no relatório da Task 10 como follow-up do extrator.
    """
    payload = {
        "clinic_id": clinic_id,
        "doctor_crm": row["crm"],
        "competencia": _competencia_to_date(row["competencia"]),
        "faturamento_total": row["vlr_bruto"],
        "impostos": row["vlr_imposto"],
        "rateio": row["vlr_rateio"],
        "total_glosa": row["vlr_glosa"],
        "total_liquido": row["vlr_liquido"],
        "vlr_consulta": row["vlr_consulta"],
        "vlr_cirurgia": row["vlr_cirurgia"],
        "vlr_produtividade": row["vlr_produtividade"],
        "status": status,
    }
    if doctor_id is not None:
        payload["doctor_id"] = doctor_id
    return payload


def carregar_doctor_map(supabase: "Client", clinic_id: str) -> dict[str, str]:
    """Resolve CRM→profile_id dos médicos JÁ CADASTRADOS da clínica.

    A fonte do doctor_id é `profiles` (criado no signup) — `clinic_doctors` só
    tem CRM→nome, sem uuid. Médico ainda sem cadastro simplesmente não aparece
    no mapa, e o repasse dele fica sem doctor_id (isolado por CRM na RLS até o
    signup, quando o trigger amarra). Best-effort: erro vira mapa vazio.
    """
    resp = (
        supabase.table("profiles")
        .select("id, crm")
        .eq("clinic_id", clinic_id)
        .eq("role", "medico")
        .execute()
    )
    return {r["crm"]: r["id"] for r in resp.data if r.get("crm")}


def map_procedimento(row: dict, repasse_id: str) -> dict:
    """Mapeia 1 linha de FluxBot.procedimentos pro payload de FluxBoard.repasse_items.

    `tipo` ('cirurgia' | 'consulta') vira `origem`.
    Campos `motivo` e `vlr_base` ficam None (só preenchidos por map_glosa).
    """
    row = dict(row)
    try:
        from .procedimento_reference import resolve
    except ImportError:
        from procedimento_reference import resolve
    original = row.get("procedimento_original")
    if original is None:
        original = row["procedimento"]
    mapped = resolve(row.get("cod_proc"), original, row.get("competencia"), row["tipo"])
    return {
        "repasse_id": repasse_id,
        "data_atendimento": _data_opcional(row["data_realizacao"]),
        "origem": row["tipo"],
        "procedimento": mapped["procedimento"],
        "codigo_procedimento": mapped["codigo_procedimento"],
        "procedimento_original": mapped["procedimento_original"],
        "procedimento_referencia": mapped["procedimento_referencia"],
        "paciente_nome": row["paciente"],
        "convenio": row["convenio"],
        "valor": row["vlr_repasse"],
        "motivo": None,
        "vlr_base": None,
    }


def _data_opcional(valor):
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    if not isinstance(valor, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', valor):
        raise ValueError('Data de procedimento inválida')
    return date.fromisoformat(valor).isoformat()


def map_glosa(row: dict, repasse_id: str) -> dict:
    """Mapeia 1 linha de FluxBot.glosas pro payload de FluxBoard.repasse_items.

    Convenção: glosa vira item com origem='glosa' e valor negativo
    (isGlosa do FluxBoard checa origem='glosa').
    """
    procedimento = row["procedimento"] or row["grupo"]
    return {
        "repasse_id": repasse_id,
        "data_atendimento": None,
        "origem": "glosa",
        "procedimento": procedimento,
        "paciente_nome": row["paciente"],
        "convenio": row["convenio"],
        "valor": -abs(row["vlr_desconto"]),
        "motivo": row["motivo"],
        "vlr_base": row["vlr_base"],
    }


def map_medico(row: dict, clinic_id: str) -> dict:
    """Mapeia 1 linha de FluxBot.medicos pro payload de FluxBoard.clinic_doctors.

    Alimenta o registro CRM→nome lido pelo app (ranking, produção, etc.).
    """
    return {
        "clinic_id": clinic_id,
        "crm": row["crm"],
        "nome": row["nome"],
        "ativo": bool(row["ativo"]),
    }


def format_alerta(sucessos: int, erros: list[tuple[str, str, str]],
                  duracao_s: float) -> str | None:
    """Formata corpo do alerta WhatsApp. Retorna None se zero erros.

    `erros` é lista de (crm, competencia, mensagem).
    """
    if not erros:
        return None
    head = (
        f"🔴 FluxBoard sync — {len(erros)} erros\n\n"
        f"Sucessos: {sucessos} repasses\n"
        f"Falhas:   {len(erros)} repasses\n"
        f"Duração:  {duracao_s:.0f}s\n\n"
        f"Falhas detalhadas:"
    )
    linhas = [f"• {crm} / {comp} — {msg}" for crm, comp, msg in erros[:5]]
    extras = ""
    if len(erros) > 5:
        extras = f"\n• ...e mais {len(erros) - 5}"
    rodape = "\n\nLog completo: journalctl -u fluxbot -n 200"
    return head + "\n" + "\n".join(linhas) + extras + rodape


_PII_TOKENS = ("paciente_nome", "paciente", "cpf", "nome")


def _safe_error_msg(e: Exception) -> str:
    """Scrub PII from exception messages before logging or alerting.

    If the message references known PII fields, return only the exception type.
    Otherwise return type + first line truncated to 120 chars.
    Digits triggers (CPF, account numbers) also force suppression.
    """
    text = str(e).split("\n")[0]
    lower = text.lower()
    has_pii_keyword = any(tok in lower for tok in _PII_TOKENS)
    # Heuristic: 5+ consecutive digits could be CPF/phone/conta — suppress
    has_long_digit_run = bool(re.search(r"\d{5,}", text))
    if has_pii_keyword or has_long_digit_run:
        return f"{type(e).__name__} (detalhes ocultados — checar journalctl)"
    return f"{type(e).__name__}: {text[:120]}"


def alertar_gestor(titulo: str, corpo: str) -> None:
    """Manda mensagem WhatsApp pro gestor via Evolution API.

    Best-effort: se WHATSAPP_ALERT_JID ausente, retorna silencioso.
    Se Evolution cair, loga e segue (não propaga).
    """
    jid = os.environ.get("WHATSAPP_ALERT_JID")
    if not jid:
        return
    url_base = os.environ.get("EVOLUTION_URL", "")
    instance = os.environ.get("EVOLUTION_INSTANCE", "")
    api_key = os.environ.get("EVOLUTION_API_KEY", "")
    if not (url_base and instance and api_key):
        logger.warning("alertar_gestor: EVOLUTION_* incompleto, pulando alerta")
        return
    try:
        requests.post(
            f"{url_base}/message/sendText/{instance}",
            json={"number": jid, "text": f"{titulo}\n\n{corpo}"},
            headers={"apikey": api_key},
            timeout=5,
        )
    except Exception:
        logger.exception("Falha ao enviar alerta WhatsApp (engolida)")


def _abrir_sqlite_ro(path: str) -> sqlite3.Connection:
    """Abre SQLite em read-only (DB já está em WAL mode)."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def run_sync(target_clinic_id: str, sqlite_path: str,
             dry_run: bool = False, limit: int | None = None,
             status: str = "final", *, analytics: bool = False,
             competencia: str | None = None) -> dict:
    """Orquestra sync FluxBot SQLite → FluxBoard Supabase.

    Retorna resumo {sucessos, erros, duracao_s, items_planejados (só dry_run)}.
    Em dry_run, não cria client Supabase nem grava nada — só mapeia e conta.
    """
    assert_safe_target(target_clinic_id)
    if analytics:
        if status != 'final' or limit is not None:
            raise ValueError('Analytics exige status final e competência completa, sem limit')
        from db.analise_sync import sincronizar_competencia
        return sincronizar_competencia(target_clinic_id, sqlite_path, competencia,
                                        dry_run=dry_run)
    if competencia is not None:
        raise ValueError('Filtro de competência exige analytics=True')
    inicio = time.monotonic()

    # Fonte pela flag: 'preliminar' vem do staging (invisível ao bot); 'final'
    # da tabela real. Literal fechado — seguro interpolar.
    tabela_fonte = "repasses_preliminar" if status == "preliminar" else "repasses"

    conn = _abrir_sqlite_ro(sqlite_path)
    try:
        _ph = ",".join("?" * len(CRMS_TESTE))
        sql_repasses = (
            f"SELECT * FROM {tabela_fonte} WHERE crm NOT IN ({_ph}) "
            "ORDER BY crm, competencia"
        )
        if limit is not None:
            sql_repasses += f" LIMIT {int(limit)}"
        repasses = conn.execute(sql_repasses, CRMS_TESTE).fetchall()

        if dry_run:
            sucessos = 0
            items_planejados = 0
            for r in repasses:
                _ = map_repasse(dict(r), target_clinic_id, status)   # valida mapeamento
                procs = conn.execute(
                    "SELECT * FROM procedimentos WHERE crm=? AND competencia=?",
                    (r["crm"], r["competencia"]),
                ).fetchall()
                glosas = conn.execute(
                    "SELECT * FROM glosas WHERE crm=? AND competencia=?",
                    (r["crm"], r["competencia"]),
                ).fetchall()
                items_planejados += len(procs) + len(glosas)
                sucessos += 1
            duracao = time.monotonic() - inicio
            logger.info("dry_run: %d repasses, %d items, %.1fs",
                        sucessos, items_planejados, duracao)
            return {
                "sucessos": sucessos,
                "erros": [],
                "duracao_s": duracao,
                "items_planejados": items_planejados,
                "dry_run": True,
            }

        # Modo real
        supabase = create_client(
            os.environ["SUPABASE_URL"],
            os.environ["SUPABASE_SERVICE_ROLE_KEY"],
        )

        # Registro de médicos (CRM→nome) → clinic_doctors. Best-effort: uma falha
        # aqui não derruba o sync de repasses.
        try:
            medicos = conn.execute(
                f"SELECT crm, nome, ativo FROM medicos WHERE crm NOT IN ({_ph})",
                CRMS_TESTE,
            ).fetchall()
            payload_medicos = [map_medico(dict(m), target_clinic_id) for m in medicos]
            if payload_medicos:
                supabase.table("clinic_doctors").upsert(
                    payload_medicos, on_conflict="clinic_id,crm"
                ).execute()
            logger.info("sync medicos: %d", len(payload_medicos))
        except Exception as e:
            logger.error("sync medicos falhou (engolido): %s", _safe_error_msg(e))

        # CRM→doctor_id dos médicos cadastrados (best-effort): amarra o repasse
        # ao profile já no sync, cobrindo o caminho de UPDATE do upsert (o trigger
        # before-insert só pega o primeiro INSERT). CRM sem cadastro fica de fora.
        try:
            doctor_map = carregar_doctor_map(supabase, target_clinic_id)
            logger.info("sync doctor_map: %d médicos cadastrados", len(doctor_map))
        except Exception as e:
            doctor_map = {}
            logger.error("carregar doctor_map falhou (engolido): %s", _safe_error_msg(e))

        sucessos = 0
        erros: list[tuple[str, str, str]] = []

        for r in repasses:
            crm = r["crm"]
            comp = r["competencia"]
            try:
                payload = map_repasse(dict(r), target_clinic_id, status,
                                      doctor_id=doctor_map.get(crm))
                resp = (
                    supabase.table("repasses")
                    .upsert(payload, on_conflict="clinic_id,doctor_crm,competencia")
                    .execute()
                )
                repasse_id = resp.data[0]["id"]

                supabase.table("repasse_items").delete().eq(
                    "repasse_id", repasse_id
                ).execute()

                procs = conn.execute(
                    "SELECT * FROM procedimentos WHERE crm=? AND competencia=?",
                    (crm, comp),
                ).fetchall()
                glosas = conn.execute(
                    "SELECT * FROM glosas WHERE crm=? AND competencia=?",
                    (crm, comp),
                ).fetchall()
                items = (
                    [map_procedimento(dict(p), repasse_id) for p in procs]
                    + [map_glosa(dict(g), repasse_id) for g in glosas]
                )
                if items:
                    supabase.table("repasse_items").insert(items).execute()
                sucessos += 1
                logger.info("sync ok: %s/%s — %d items", crm, comp, len(items))
            except Exception as e:
                safe_msg = _safe_error_msg(e)
                erros.append((crm, comp, safe_msg))
                logger.error("sync falhou: %s/%s — %s", crm, comp, safe_msg)
                continue

        duracao = time.monotonic() - inicio
        resumo = {"sucessos": sucessos, "erros": erros, "duracao_s": duracao}

        msg = format_alerta(sucessos, erros, duracao)
        if msg:
            alertar_gestor("FluxBoard sync", msg)

        return resumo
    finally:
        conn.close()
