"""
Webhook FastAPI — recebe eventos da Evolution API e responde ao médico.

Iniciar:
    uvicorn bot.webhook:app --host 0.0.0.0 --port 8000 --reload
"""
import os
import sys
import json
import hmac
import ipaddress
import logging
import requests
from typing import Optional, Tuple
from datetime import datetime, timedelta
from fastapi import FastAPI, Request, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
from dotenv import load_dotenv

_root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, _root)
load_dotenv(os.path.join(_root, ".env"))

from bot.intent import classificar_completo
from bot.responder import processar, check_disambiguacao, filtrar_cross_tenant, _medico_por_telefone
from bot.sugestoes import sugestoes_para
from bot.apoio_conversa import classificar as classificar_apoio
from bot.esclarecimentos import classificar as classificar_esclarecimento
from bot.dialogo_semantico import classificar_dialogo_piloto, INTENT as INTENT_DIALOGO, CAMPOS as PARAMS_DIALOGO
from bot.analise_repasse import classificar_analise, INTENT as INTENT_ANALISE, PARAMS as PARAMS_ANALISE
from bot.controle_conversa import classificar_controle
from bot.ranking_consulta import classificar as classificar_ranking
from bot.procedimento_codigo import (
    classificar_codigo, INTENTS_CODIGO, PARAMS_CONTEXTO as PARAMS_CODIGO,
    REGISTRO_PRIVADO,
)
from bot.estado import (
    get_estado, set_estado, get_telefone_por_lid, salvar_lid,
    get_falhas, incrementar_falhas, resetar_falhas,
    get_historico, adicionar_turno, init_estado_db,
    ja_processado, checar_rate_limit,
    iniciar_verificacao, avancar_verificacao_para_telefone,
    get_verificacao_pendente, incrementar_tentativa_verificacao, remover_verificacao_pendente,
    verificacao_bloqueada, bloquear_verificacao,
    get_contexto, set_contexto, clear_contexto, clear_pendente_disambiguacao,
)


from bot.contexto_consultas import CAMPOS_POR_INTENT, continuacao_mensal
from bot.privacidade import INTENTS_PRIVADOS, registro_privado

# I — campos de intent que valem herdar do contexto anterior (curto, conservador)
_CTX_HERDAVEIS = ("mes", "ano", "tipo", "convenio", "paciente", "campo", "limite", "inverter", "ordenar_por", "_escopo_resolvido")
_INTENTS_SEM_CTX = frozenset({
    "falha_tecnica", "fallback_menu", "desconhecido", "saudacao", "ajuda", "link_painel", "consulta_exploratoria_invalida",
    "frustracao", "sou_ia", "opt_out", "cancelar_consulta", "escalacao_humana", "encerramento", "confirmacao_breve", "apoio_conversa",
})


def _herdar_params_contexto(intent: dict, ctx_params: dict) -> None:
    """Preenche campos ausentes do intent com valores do contexto anterior.

    Heurística "ano todo descarta mês": se o intent atual já explicita ano
    ou total_geral, NÃO herdar `mes` (médico claramente perguntou pelo ano).
    """
    pediu_ano = bool(intent.get("total_geral")) or intent.get("ano") not in (None, "")
    permitidos = CAMPOS_POR_INTENT.get(intent.get("intent"), ("mes", "ano"))
    for k in permitidos:
        if k == "ano" and intent.get("mes"):
            continue
        if k == "mes" and pediu_ano:
            continue
        if intent.get(k) in (None, "") and k in ctx_params:
            intent[k] = ctx_params[k]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from db.schema import init_db
    init_db()
    init_estado_db()
    log.info("Banco inicializado.")
    yield


app = FastAPI(title="FluxBot", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

from bot.snapshot import router as snapshot_router
from bot.admin_routes import router as admin_router
app.include_router(snapshot_router)
app.include_router(admin_router)

EVOLUTION_URL      = os.environ["EVOLUTION_URL"]
EVOLUTION_INSTANCE = os.environ["EVOLUTION_INSTANCE"]
EVOLUTION_APIKEY   = os.environ["EVOLUTION_APIKEY"]
ADMIN_NUMBER       = os.environ.get("ADMIN_NUMBER", "")
NUMERO_GESTAO      = os.environ.get("NUMERO_GESTAO", "")

# Deduplicação e rate limiting agora persistidos em SQLite via estado.py


# ---------------------------------------------------------------------------
# Autenticação do webhook — header secret + IP allowlist
# ---------------------------------------------------------------------------
# WEBHOOK_SECRET é OBRIGATÓRIO em produção. Configurar Evolution para enviar
# o mesmo valor via header `X-Webhook-Secret`:
#   POST /webhook/set/{instance} body: {"webhook":{"headers":{"X-Webhook-Secret":"..."}}}
#
# ALLOWED_IPS (opcional, CSV de IPs ou CIDRs): restringe origem da requisição.
# Em produção típica: "172.19.0.0/16,127.0.0.1" (rede do container Evolution).
# Vazio = sem restrição de IP (header secret é a defesa).

WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "").strip()
_ALLOWED_IPS_RAW = os.environ.get("ALLOWED_IPS", "").strip()


def _parse_allowed_ips(raw: str) -> list:
    nets = []
    for chunk in raw.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            nets.append(ipaddress.ip_network(chunk, strict=False))
        except ValueError:
            log.warning(f"ALLOWED_IPS inválido ignorado: {chunk!r}")
    return nets


_ALLOWED_NETS = _parse_allowed_ips(_ALLOWED_IPS_RAW)


def _mask_tel(tel: str) -> str:
    """Mascara telefone preservando os 4 últimos dígitos. Ex: '5581999998888' -> '***8888'."""
    s = "".join(c for c in (tel or "") if c.isdigit())
    return f"***{s[-4:]}" if s else "***"


def _mask_nome(nome: str) -> str:
    """Mantém só o primeiro nome (resto vira inicial). Ex: 'Carlos Exemplo' -> 'Carlos E.'."""
    partes = (nome or "").strip().split()
    if not partes:
        return "?"
    if len(partes) == 1:
        return partes[0]
    return f"{partes[0]} {partes[-1][:1]}."


def _ip_autorizado(client_ip: str) -> bool:
    if not _ALLOWED_NETS:
        return True  # sem allowlist configurada
    try:
        ip = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    return any(ip in net for net in _ALLOWED_NETS)


def _secret_autorizado(request: Request) -> bool:
    if not WEBHOOK_SECRET:
        return False  # fail-closed: sem secret configurado, nada passa
    recebido = request.headers.get("x-webhook-secret", "")
    return bool(recebido) and hmac.compare_digest(recebido, WEBHOOK_SECRET)


def _telefone_whatsapp(valor) -> Optional[str]:
    """Aceita número ou JID de telefone; nunca transforma @lid em telefone."""
    if not isinstance(valor, str):
        return None
    for sufixo in ("@s.whatsapp.net", "@c.us"):
        if valor.endswith(sufixo):
            valor = valor[:-len(sufixo)]
            break
    return valor if valor.isascii() and valor.isdigit() else None


def resolver_lid(lid_numerico: str) -> Optional[str]:
    """Consulta Evolution para encontrar o telefone real de um contato LID.
    Retorna o número limpo (só dígitos) ou None se não encontrado.
    """
    cached = get_telefone_por_lid(lid_numerico)
    if cached and cached != lid_numerico and _telefone_whatsapp(cached) == cached:
        return cached
    try:
        r = requests.post(
            f"{EVOLUTION_URL}/chat/findContacts/{EVOLUTION_INSTANCE}",
            headers={"apikey": EVOLUTION_APIKEY, "Content-Type": "application/json"},
            json={"where": {}},
            timeout=10,
        )
        r.raise_for_status()
        dados = r.json()
        contatos = dados if isinstance(dados, list) else []

        # Só um vínculo explícito entre este LID e um JID de telefone resolve.
        # pushName e substring de outro ID não são prova de identidade.
        ids_lid = (lid_numerico, f"{lid_numerico}@lid")
        for c in contatos:
            if not isinstance(c, dict):
                continue
            jid = c.get("remoteJid", "")
            if c.get("id") in ids_lid and isinstance(jid, str) and jid.endswith("@s.whatsapp.net"):
                telefone = _telefone_whatsapp(jid)
                if telefone:
                    salvar_lid(lid_numerico, telefone)
                    return telefone

    except Exception as e:
        log.error(f"Erro ao resolver LID ...{lid_numerico[-4:]}: {e}")
    return None


import re as _re
_RE_TITULO = _re.compile(r'\bDr\.?\s*|\bDra\.?\s*', _re.IGNORECASE)


def _resolver_lid_por_nome(lid_numerico: str, push_name: str) -> Optional[str]:
    """Cruza pushName com medicos. Desempate: se múltiplos batem, filtra quem tem telefone.
    Retorna telefone do médico, ou None se ambíguo/não encontrado.
    Não salva o LID — a verificação CRM+dígitos deve confirmar antes.
    """
    if not push_name:
        return None
    try:
        from db.schema import get_conn
        conn = get_conn()
        rows = conn.execute(
            "SELECT telefone, nome FROM medicos WHERE ativo = 1"
        ).fetchall()
        conn.close()

        nome_clean = _RE_TITULO.sub("", push_name).strip().upper()
        matches = [
            row for row in rows
            if nome_clean and (
                nome_clean in _RE_TITULO.sub("", row["nome"]).strip().upper()
                or _RE_TITULO.sub("", row["nome"]).strip().upper() in nome_clean
            )
        ]

        # Desempate: se ambíguo, filtra só quem tem telefone cadastrado
        if len(matches) > 1:
            com_tel = [r for r in matches if r["telefone"]]
            if len(com_tel) == 1:
                matches = com_tel
                log.info(f"LID ...{lid_numerico[-4:]}: desempate por telefone cadastrado → {_mask_nome(com_tel[0]['nome'])}")

        if len(matches) == 1:
            telefone = matches[0]["telefone"]
            if not telefone:
                return None
            log.info(f"LID ...{lid_numerico[-4:]} candidato via nome → {_mask_tel(telefone)} (pendente verificação)")
            return telefone
    except Exception as e:
        log.error(f"Erro ao resolver LID por nome: {e}")
    return None


def _get_crm_da_mensagem(texto: str) -> Optional[str]:
    """Retorna o primeiro CRM válido encontrado no texto, sem salvar nada."""
    import re
    numeros = re.findall(r"\b(\d{4,6})\b", texto)
    if not numeros:
        return None
    try:
        from db.schema import get_conn
        conn = get_conn()
        for crm in numeros:
            row = conn.execute(
                "SELECT crm FROM medicos WHERE crm = ? AND ativo = 1", (crm,)
            ).fetchone()
            if row:
                conn.close()
                return row["crm"]
        conn.close()
    except Exception as e:
        log.error(f"Erro ao buscar CRM: {e}")
    return None


def _resolver_crm_da_mensagem(lid_numerico: str, texto: str) -> Optional[str]:
    """Extrai CRM do texto e retorna o telefone do médico se encontrado (sem salvar LID)."""
    import re
    numeros = re.findall(r"\b(\d{4,6})\b", texto)
    if not numeros:
        return None
    try:
        from db.schema import get_conn
        conn = get_conn()
        for crm in numeros:
            row = conn.execute(
                "SELECT telefone FROM medicos WHERE crm = ? AND ativo = 1 AND telefone != ''",
                (crm,)
            ).fetchone()
            if row:
                conn.close()
                return row["telefone"]
        conn.close()
    except Exception as e:
        log.error(f"Erro ao resolver CRM: {e}")
    return None


def _verificar_ultimos_digitos(lid_numerico: str, crm: str, texto: str) -> Optional[str]:
    """Verifica se o texto contém os últimos 4 dígitos do telefone cadastrado para o CRM."""
    import re
    digitos = texto.strip()
    if not re.fullmatch(r"[0-9]{4}", digitos):
        return None
    sufixo = digitos
    try:
        from db.schema import get_conn
        conn = get_conn()
        row = conn.execute(
            "SELECT telefone FROM medicos WHERE crm = ? AND ativo = 1 AND telefone != ''",
            (crm,)
        ).fetchone()
        conn.close()
        if row and row["telefone"].endswith(sufixo):
            salvar_lid(lid_numerico, row["telefone"])
            return row["telefone"]
    except Exception as e:
        log.error(f"Erro ao verificar dígitos: {e}")
    return None


_INTENTS_DB = {
    "acumulado_ano", "procedimentos_ano", "pacientes_ano",
    "top_convenios", "top_procedimentos", "mes_especifico",
    "ultimo_mes", "buscar_paciente", "melhor_mes", "comparar_meses",
    "acumulado_historico", "top_total_geral", "procedimentos_total_geral",
    "meses_glosa", "campo_isolado", "procedimentos_mes",
}


def _enviar_digitando(jid: str):
    try:
        requests.post(
            f"{EVOLUTION_URL}/chat/sendPresence/{EVOLUTION_INSTANCE}",
            headers={"apikey": EVOLUTION_APIKEY, "Content-Type": "application/json"},
            json={"number": jid, "presence": "composing", "delay": 2000},
            timeout=5,
        )
    except Exception:
        pass


def _alt_telefone_br(tel: str) -> str:
    """Formato alternativo BR: adiciona/remove nono dígito."""
    if tel.startswith("55"):
        if len(tel) == 12:
            return tel[:4] + "9" + tel[4:]
        if len(tel) == 13 and tel[4] == "9":
            return tel[:4] + tel[5:]
    return tel


def _crm_autenticado(telefone_db: str) -> Optional[str]:
    """CRM do médico dono deste telefone, pra ativar o filtro cross-tenant.

    Usa o MESMO resolvedor que processar() (_medico_por_telefone): resolve por
    formato BR alternativo (nono dígito) e por whatsapp_jid. Antes o filtro fazia
    match exato de telefone e ficava desligado, sem log, justamente pros médicos
    com formato divergente — a última defesa contra vazamento (achado 1, 2026-07).
    """
    med = _medico_por_telefone(telefone_db)
    return med["crm"] if med else None


def _msg_bloqueado(segundos: int) -> str:
    """Mensagem de bloqueio. Genérica de propósito: não revela se o CRM existe,
    nem em que etapa o atacante parou."""
    minutos = max(1, (segundos + 59) // 60)
    return ("Muitas tentativas de confirmação. Por segurança, aguarde "
            f"{minutos} minuto(s) antes de tentar de novo.")


def _verificar_ou_registrar_jid(telefone_db: str, jid_resposta: str, texto: str) -> bool:
    """Verifica identidade (CRM + últimos 4 dígitos) antes de vincular whatsapp_jid.

    Retorna True se a mensagem foi consumida pelo fluxo de verificação (caller
    deve retornar sem processar o intent). False se o médico já está verificado
    ou se o telefone não bate com nenhum cadastro (segue fluxo normal).
    """
    try:
        from db.schema import get_conn
        alt = _alt_telefone_br(telefone_db)
        conn = get_conn()
        row = conn.execute(
            "SELECT crm, nome, telefone, whatsapp_jid, sexo FROM medicos WHERE ativo = 1 AND (telefone = ? OR telefone = ?)",
            (telefone_db, alt),
        ).fetchone()
        conn.close()
    except Exception as e:
        log.error(f"Erro ao consultar médico para verificação JID ({_mask_tel(telefone_db)}): {e}")
        return False

    if not row:
        return False  # não cadastrado — segue fluxo normal
    if row["whatsapp_jid"]:
        return False  # já verificado — passa direto

    MAX_TENT = 3

    bloqueio = verificacao_bloqueada(telefone_db)
    if bloqueio is not None:
        log.warning(f"Verificação bloqueada para {_mask_tel(telefone_db)} — faltam {bloqueio}s")
        enviar(jid_resposta, _msg_bloqueado(bloqueio))
        return True

    verificacao = get_verificacao_pendente(telefone_db)

    if verificacao is None:
        iniciar_verificacao(telefone_db)
        enviar(jid_resposta,
            "Olá! 👋 Antes de continuar, preciso confirmar sua identidade.\n\n"
            "Por favor, me informe seu *número de CRM* (somente os dígitos).")
        log.info(f"JID novo ({_mask_tel(telefone_db)}) bate com cadastro de {_mask_nome(row['nome'])} — iniciando verificação")
        return True

    etapa      = verificacao["etapa"]
    tentativas = verificacao["tentativas"]

    if etapa == "crm":
        crm_enviado = _get_crm_da_mensagem(texto)
        if crm_enviado and crm_enviado == row["crm"]:
            avancar_verificacao_para_telefone(telefone_db, crm_enviado)
            enviar(jid_resposta,
                "✅ CRM confirmado!\n\n"
                "Agora, informe os *últimos 4 dígitos* do número de celular cadastrado na clínica.")
        elif tentativas >= MAX_TENT:
            bloquear_verificacao(telefone_db)
            log.warning(f"Verificação: limite de tentativas (CRM) para {_mask_tel(telefone_db)} — bloqueado")
            enviar(jid_resposta,
                "Não consegui confirmar seu cadastro. Entre em contato com a gestão da clínica.")
        else:
            incrementar_tentativa_verificacao(telefone_db)
            enviar(jid_resposta,
                "CRM não confere. Informe apenas os *dígitos do seu CRM* "
                f"(tentativa {tentativas + 1}/{MAX_TENT}).")
        return True

    if etapa == "telefone":
        import re as _re_local
        digitos = texto.strip()
        if _re_local.fullmatch(r"[0-9]{4}", digitos) and row["telefone"].endswith(digitos):
            try:
                from db.schema import get_conn
                conn = get_conn()
                conn.execute("UPDATE medicos SET whatsapp_jid = ? WHERE crm = ?",
                             (telefone_db, row["crm"]))
                conn.commit()
                conn.close()
            except Exception as e:
                log.error(f"Erro ao gravar whatsapp_jid pós-verificação ({_mask_tel(telefone_db)}): {e}")
                enviar(jid_resposta, "Não consegui concluir a verificação. Tente novamente em instantes.")
                return True
            remover_verificacao_pendente(telefone_db)
            enviar(jid_resposta, "✅ Identidade confirmada! Pode continuar.")
            # K — boas-vindas pós-verificação: ensina capacidades no primeiro contato
            primeiro_nome = (row["nome"] or "").split()[0] if row["nome"] else ""
            tratamento = "Dra." if (row["sexo"] or "M").upper() == "F" else "Dr."
            saudacao = f"{tratamento} {primeiro_nome}".strip()
            enviar(
                jid_resposta,
                f"✨ Pronto, {saudacao}! Agora você pode me perguntar coisas como:\n\n"
                "• \"meu repasse de fevereiro\"\n"
                "• \"top 5 procedimentos do ano\"\n"
                "• \"meses com glosa\"\n"
                "• \"comparar abril com março\"\n\n"
                "É só perguntar do seu jeito — eu interpreto."
            )
            log.info(f"JID verificado: {_mask_nome(row['nome'])} → {_mask_tel(telefone_db)}")
        elif tentativas + 1 >= MAX_TENT:
            bloquear_verificacao(telefone_db)
            enviar(jid_resposta,
                "Não consegui confirmar sua identidade após várias tentativas. "
                "Entre em contato com a gestão da clínica.")
        else:
            incrementar_tentativa_verificacao(telefone_db)
            enviar(jid_resposta,
                "Dígitos não conferem. Informe os *últimos 4 dígitos* do celular cadastrado "
                f"(tentativa {tentativas + 1}/{MAX_TENT}).")
        return True

    return False


def enviar(telefone: str, texto: str, intencao: str = None, crm: str = None):
    resp = requests.post(
        f"{EVOLUTION_URL}/message/sendText/{EVOLUTION_INSTANCE}",
        headers={"apikey": EVOLUTION_APIKEY, "Content-Type": "application/json"},
        json={"number": telefone, "text": texto},
        timeout=15,
    )
    resp.raise_for_status()
    # Log apenas após envio confirmado — tolerante a falha
    try:
        from bot.estado import gravar_mensagem_log
        evol_id = None
        try:
            evol_id = (resp.json() or {}).get("key", {}).get("id")
        except Exception:
            pass
        gravar_mensagem_log(
            telefone=telefone, direcao="out", conteudo=texto,
            intencao=intencao, crm=crm,
            evolution_msg_id=evol_id,
        )
    except Exception as e:
        log.error(f"gravar_mensagem_log(out) falhou: {e}")


def _enviar_para_lid(lid_numerico: str, texto: str) -> bool:
    """Tenta enviar para contato LID — primeiro resolve o telefone real via cache/API."""
    # Tenta resolver o telefone real antes de tentar formatos @lid
    telefone = get_telefone_por_lid(lid_numerico) or resolver_lid(lid_numerico)
    if telefone:
        try:
            enviar(telefone, texto)
            log.info(f"LID ...{lid_numerico[-4:]}: enviado via telefone {_mask_tel(telefone)}")
            return True
        except Exception as e:
            log.warning(f"LID ...{lid_numerico[-4:]}: falhou via telefone {_mask_tel(telefone)}: {e}")

    # Fallback: tenta formatos @lid (Evolution API v2.2+ suporta)
    for fmt in (f"{lid_numerico}@lid", lid_numerico):
        try:
            requests.post(
                f"{EVOLUTION_URL}/message/sendText/{EVOLUTION_INSTANCE}",
                headers={"apikey": EVOLUTION_APIKEY, "Content-Type": "application/json"},
                json={"number": fmt, "text": texto},
                timeout=15,
            ).raise_for_status()
            log.info(f"LID ...{lid_numerico[-4:]}: enviado via '{fmt}'")
            return True
        except Exception as e:
            log.warning(f"LID ...{lid_numerico[-4:]}: falhou com '{fmt}': {e}")
    return False


def _processar_contacts_upsert(contacts):
    """Salva LID→telefone de eventos contacts.upsert."""
    if not isinstance(contacts, list):
        contacts = [contacts]
    salvos = 0
    for c in contacts:
        lid_raw   = c.get("lid", "")
        phone_raw = c.get("remoteJid", "") or c.get("jid", "")
        if "@lid" in lid_raw and phone_raw and "@lid" not in phone_raw:
            lid_num   = lid_raw.replace("@lid", "")
            phone_num = phone_raw.replace("@s.whatsapp.net", "").replace("@c.us", "")
            if lid_num and phone_num and phone_num.isdigit():
                salvar_lid(lid_num, phone_num)
                salvos += 1
    if salvos:
        log.info(f"contacts.upsert: {salvos} mapeamento(s) LID salvos")


def _processar_lid_mapping(mappings):
    """Salva LID→telefone de eventos lid-mapping.update."""
    if not isinstance(mappings, list):
        mappings = [mappings]
    salvos = 0
    for m in mappings:
        lid_raw = m.get("lid", "")
        pn_raw  = m.get("pn", "")
        if lid_raw and pn_raw:
            lid_num   = lid_raw.replace("@lid", "")
            phone_num = pn_raw.replace("@s.whatsapp.net", "").replace("@c.us", "")
            if lid_num and phone_num and phone_num.isdigit():
                salvar_lid(lid_num, phone_num)
                salvos += 1
    if salvos:
        log.info(f"lid-mapping.update: {salvos} mapeamento(s) LID salvos")


def extrair_mensagem(payload: dict) -> Optional[Tuple]:
    """
    Extrai (jid_resposta, telefone_db, texto, audio_data, push_name).
    telefone_db é None para LID sem número resolvível (exige identificação).
    - texto preenchido e audio_data None para mensagens de texto
    - texto None e audio_data preenchido para áudios (PTT ou gravado)
    """
    try:
        data = payload.get("data", {})

        key = data.get("key", {})
        if key.get("fromMe"):
            return None

        if payload.get("event") not in ("messages.upsert", "messages.update"):
            return None

        jid = key.get("remoteJid", "")

        if "@g.us" in jid or not jid:
            return None

        jid_resposta = jid

        telefone_db = (
            _telefone_whatsapp(key.get("remoteJidAlt"))
            or _telefone_whatsapp(key.get("senderPn"))
            or (_telefone_whatsapp(jid) if jid.endswith("@s.whatsapp.net") else None)
        )
        if jid.endswith("@lid"):
            lid_numerico = jid[:-len("@lid")]
            # Payloads antigos expunham os campos fora de key ou em participant.
            telefone_db = (telefone_db
                           or _telefone_whatsapp(data.get("remoteJidAlt"))
                           or _telefone_whatsapp(data.get("participant"))
                           or _telefone_whatsapp(key.get("participant")))
            if telefone_db:
                salvar_lid(lid_numerico, telefone_db)
            else:
                cached = get_telefone_por_lid(lid_numerico)
                if cached != lid_numerico:
                    telefone_db = _telefone_whatsapp(cached)
            if telefone_db:
                jid_resposta = telefone_db
        elif telefone_db:
            # Preserva o destino legado quando remoteJid já é o telefone escolhido.
            if telefone_db != _telefone_whatsapp(jid):
                jid_resposta = telefone_db
        else:
            return None

        push_name = data.get("pushName", "")
        msg = data.get("message", {})

        texto = (
            msg.get("conversation")
            or msg.get("extendedTextMessage", {}).get("text")
            or ""
        ).strip()

        if texto:
            return jid_resposta, telefone_db, texto, None, push_name

        if msg.get("audioMessage") or msg.get("pttMessage"):
            audio_data = {"key": data.get("key", {}), "message": msg}
            return jid_resposta, telefone_db, None, audio_data, push_name

        return None
    except Exception:
        return None


_MAX_PAYLOAD_BYTES = 512 * 1024  # 512 KB — payloads legítimos da Evolution não passam de ~50 KB
_MAX_TEXTO = 1000  # pergunta legítima de repasse é curta; trunca o resto antes do LLM/DB (custo)


def _sem_conteudo_textual(texto: str) -> bool:
    """True se a mensagem não tem nenhuma letra nem dígito (só emoji/símbolo/
    pontuação, ex: '👍'). Não vale chamar o LLM nem ecoar — cai no menu de ajuda."""
    return not any(c.isalnum() for c in (texto or ""))


@app.post("/webhook")
async def webhook(request: Request):
    client_ip = request.client.host if request.client else ""

    if not _ip_autorizado(client_ip):
        log.warning(f"Webhook rejeitado — IP fora da allowlist: {client_ip}")
        raise HTTPException(status_code=403, detail="Forbidden")

    if not _secret_autorizado(request):
        log.warning(f"Webhook rejeitado — X-Webhook-Secret ausente/inválido (ip={client_ip})")
        raise HTTPException(status_code=403, detail="Forbidden")

    body = await request.body()
    if len(body) > _MAX_PAYLOAD_BYTES:
        log.warning(f"Payload oversized: {len(body)} bytes de {client_ip}")
        raise HTTPException(status_code=413, detail="Payload too large")

    import json as _json_body
    try:
        payload = _json_body.loads(body)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    # Todo o processamento pesado (Haiku, Evolution, SQLite) é síncrono — roda no
    # threadpool pra não bloquear o event loop (médicos simultâneos serializavam).
    return await run_in_threadpool(_processar_webhook, payload)


def _processar_webhook(payload: dict) -> dict:
    event = payload.get("event", "").lower().replace("_", ".")

    if event == "contacts.upsert":
        _processar_contacts_upsert(payload.get("data", []))
        return {"status": "ok"}

    if event == "contacts.update":
        _processar_contacts_upsert(payload.get("data", []))
        return {"status": "ok"}

    if event == "lid-mapping.update":
        _processar_lid_mapping(payload.get("data", []))
        return {"status": "ok"}

    resultado = extrair_mensagem(payload)

    if resultado is None:
        return {"status": "ignored"}

    jid_resposta, telefone_db, texto, audio_data, push_name = resultado

    # Deduplicação por message ID — Evolution pode disparar o mesmo evento 2-3x
    msg_id = payload.get("data", {}).get("key", {}).get("id", "")
    if msg_id and ja_processado(msg_id):
        return {"status": "duplicate"}

    if audio_data:
        log.info(f"Áudio recebido de {_mask_tel(telefone_db)} — transcrição desativada, pedindo texto")
        enviar(
            jid_resposta,
            "Por enquanto consigo entender só mensagens de texto. "
            "Pode digitar sua pergunta? 😊"
        )
        return {"status": "ok"}

    if not texto:
        return {"status": "ignored"}

    # LID sem número não pode ser consultado como telefone/whatsapp_jid.
    if jid_resposta.endswith("@lid"):
        lid_numerico = jid_resposta[:-len("@lid")]

        # Bloqueio ANTES de tudo. Este caminho retorna sem passar pelo rate
        # limit (linha ~802), então é o único freio que existe aqui.
        bloqueio = verificacao_bloqueada(lid_numerico)
        if bloqueio is not None:
            log.warning(f"Verificação bloqueada para LID ...{lid_numerico[-4:]} — faltam {bloqueio}s")
            _enviar_para_lid(lid_numerico, _msg_bloqueado(bloqueio))
            return {"status": "ok"}

        # Verifica se está em fluxo de verificação em andamento
        verificacao = get_verificacao_pendente(lid_numerico)
        if verificacao is not None:
            etapa      = verificacao["etapa"]
            tentativas = verificacao["tentativas"]
            MAX_TENT   = 3

            if etapa == "crm":
                crm_encontrado = _resolver_crm_da_mensagem(lid_numerico, texto)
                if crm_encontrado:
                    # CRM válido — avança para etapa 2
                    crm_row = _get_crm_da_mensagem(texto)
                    avancar_verificacao_para_telefone(lid_numerico, crm_row)
                    _enviar_para_lid(lid_numerico,
                        "✅ CRM encontrado!\n\n"
                        "Agora, para confirmar sua identidade, informe os *últimos 4 dígitos* "
                        "do número de celular cadastrado na clínica.")
                elif tentativas >= MAX_TENT:
                    bloquear_verificacao(lid_numerico)
                    log.warning(f"Verificação: limite (CRM) para LID ...{lid_numerico[-4:]} — bloqueado")
                    _enviar_para_lid(lid_numerico,
                        "Não consegui confirmar seu cadastro. "
                        "Entre em contato com a gestão da clínica para regularizar seu acesso.")
                else:
                    incrementar_tentativa_verificacao(lid_numerico)
                    _enviar_para_lid(lid_numerico,
                        "CRM não encontrado. Por favor, informe apenas os *dígitos do seu CRM* "
                        f"(tentativa {tentativas + 1}/{MAX_TENT}).")
                return {"status": "ok"}

            elif etapa == "telefone":
                crm       = verificacao["crm"]
                telefone_resolvido = _verificar_ultimos_digitos(lid_numerico, crm, texto)
                if telefone_resolvido:
                    remover_verificacao_pendente(lid_numerico)
                    jid_resposta = telefone_resolvido
                    telefone_db  = telefone_resolvido
                    log.info(f"LID ...{lid_numerico[-4:]} verificado (CRM+tel) → {_mask_tel(telefone_resolvido)}")
                    _enviar_para_lid(lid_numerico, "✅ Identidade confirmada! Pode continuar.")
                    # Consome a mensagem: sem este return o fluxo caía em
                    # _verificar_ou_registrar_jid e pedia verificação de novo (achado 4).
                    # A próxima pergunta do médico resolve via lid_cache (salvar_lid).
                    return {"status": "ok"}
                elif tentativas >= MAX_TENT:
                    bloquear_verificacao(lid_numerico)
                    log.warning(f"Verificação: limite (dígitos) para LID ...{lid_numerico[-4:]} — bloqueado")
                    _enviar_para_lid(lid_numerico,
                        "Não consegui confirmar sua identidade após várias tentativas. "
                        "Entre em contato com a gestão da clínica para regularizar seu acesso.")
                    return {"status": "ok"}
                else:
                    incrementar_tentativa_verificacao(lid_numerico)
                    _enviar_para_lid(lid_numerico,
                        "Dígitos não conferem. Informe os *últimos 4 dígitos* do celular "
                        f"cadastrado na clínica (tentativa {tentativas + 1}/{MAX_TENT}).")
                    return {"status": "ok"}
        else:
            telefone_resolvido = resolver_lid(lid_numerico)
            telefone_candidato = None  # candidato por nome — requer verificação

            if not telefone_resolvido:
                telefone_candidato = _resolver_lid_por_nome(lid_numerico, push_name)

            if telefone_resolvido:
                jid_resposta = telefone_resolvido
                telefone_db  = telefone_resolvido
                log.info(f"LID resolvido → {_mask_tel(telefone_resolvido)}")
            else:
                # Não resolvido — inicia verificação CRM+telefone
                # Se temos candidato por nome, envia a pergunta para o telefone cadastrado
                # (única forma de alcançar LID que não aceita envio direto)
                iniciar_verificacao(lid_numerico)
                nome_exib = push_name or "Doutor(a)"
                msg_crm = (
                    f"Olá, {nome_exib}! 👋 Preciso confirmar sua identidade.\n\n"
                    f"Por favor, me informe seu *número de CRM* (somente os dígitos)."
                )
                enviado = False
                if telefone_candidato:
                    try:
                        enviar(telefone_candidato, msg_crm)
                        enviado = True
                        log.info(f"LID ...{lid_numerico[-4:]}: verificação enviada via candidato {_mask_tel(telefone_candidato)}")
                    except Exception as e:
                        log.warning(f"LID ...{lid_numerico[-4:]}: falhou envio via candidato: {e}")
                if not enviado:
                    _enviar_para_lid(lid_numerico, msg_crm)
                if ADMIN_NUMBER:
                    try:
                        enviar(ADMIN_NUMBER,
                            f"ℹ️ LID não identificado — aguardando CRM:\n"
                            f"Nome: {push_name or 'desconhecido'}\nID: {lid_numerico}")
                    except Exception as e:
                        log.error(f"Erro ao notificar admin: {e}")
                return {"status": "ok"}

    # Verificação antes de vincular JID (impede auto-registro silencioso)
    if "@lid" not in jid_resposta and _verificar_ou_registrar_jid(telefone_db, jid_resposta, texto):
        return {"status": "ok"}

    # Rate limiting
    if not checar_rate_limit(telefone_db):
        log.warning(f"Rate limit excedido para {_mask_tel(telefone_db)}")
        return {"status": "rate_limited"}

    # Trunca input absurdo antes de logar/classificar: perguntas legítimas são
    # curtas; protege o custo do LLM e o DB. O payload já é capado em 512KB.
    if len(texto) > _MAX_TEXTO:
        texto = texto[:_MAX_TEXTO]

    import time as _time
    _t_start = _time.time()
    log.info(f"Mensagem de {_mask_tel(telefone_db)} ({len(texto)} chars)")

    # Log para admin externo — tolerante a falha. Guarda o id pra preencher
    # intencao/crm depois da classificação (a linha é gravada antes, de propósito).
    from bot.estado import gravar_mensagem_log, atualizar_mensagem_log
    _ctx = get_contexto(telefone_db)
    _intent_controle = classificar_controle(texto)
    _intent_ranking = None if _intent_controle else classificar_ranking(texto, _ctx)
    _intent_esclarecimento = None if _intent_controle or _intent_ranking else classificar_esclarecimento(texto, _ctx)
    _intent_codigo = None if _intent_controle or _intent_ranking or _intent_esclarecimento else classificar_codigo(texto, _ctx)
    log_in_id = gravar_mensagem_log(
        telefone=telefone_db,
        direcao="in",
        conteudo=REGISTRO_PRIVADO if (_intent_codigo or (_intent_esclarecimento or {}).get("intent") in INTENTS_PRIVADOS) else texto,
        jid=jid_resposta,
        evolution_msg_id=msg_id,
    )

    resposta_enviada = False
    try:
        # G — feedback imediato: bot mostra "digitando..." antes mesmo de
        # classificar o intent (classificação pode demorar 1-3s via Anthropic).
        _enviar_digitando(jid_resposta)

        estado    = get_estado(telefone_db)
        historico = get_historico(telefone_db)
        if _intent_controle:
            intent = _intent_controle
        elif _intent_ranking:
            intent = _intent_ranking
        elif _intent_esclarecimento:
            intent = _intent_esclarecimento
        elif _intent_codigo:
            intent = _intent_codigo
        elif (_apoio := classificar_apoio(texto, _ctx)):
            intent = _apoio
        elif _sem_conteudo_textual(texto):
            # Outros símbolos sem texto: mostra ajuda, sem chamar o modelo.
            intent = {"intent": "ajuda"}
        else:
            intent = (check_disambiguacao(telefone_db, texto)
                      or classificar_dialogo_piloto(texto, _ctx, _crm_autenticado(telefone_db))
                      or classificar_analise(texto, _ctx)
                      or continuacao_mensal(texto, _ctx)
                      or classificar_completo(texto, historico=historico))
        # I — herda parâmetros do último intent reconhecido (TTL 10min).
        # Não herda em intents sem contexto (saudacao/ajuda/fallback_menu/…): herdar
        # 'mes' num fallback ou saudação faz a resposta seguir um mês antigo indevido.
        if (_ctx and not intent.get('_escopo_resolvido') and _ctx.get("intent") not in INTENTS_CODIGO
                and intent.get("intent") not in _INTENTS_SEM_CTX | INTENTS_CODIGO | {INTENT_ANALISE, INTENT_DIALOGO}):
            _anteriores = _ctx.get("params") or {}
            if _ctx.get("intent") != intent.get("intent"):
                _anteriores = {k: v for k, v in _anteriores.items() if k in ("mes", "ano")}
            _herdar_params_contexto(intent, _anteriores)
        log.info("Intent: %s", intent.get("intent"))

        # Preenche intencao/crm na linha 'in' do mensagens_log — sem isso a
        # coluna intencao fica sempre vazia e a reconstrução de conversa no
        # admin vira adivinhação (achado da análise 2026-08-10).
        try:
            _crm_log = _crm_autenticado(telefone_db)
        except Exception:
            _crm_log = None
        atualizar_mensagem_log(log_in_id, intencao=intent.get("intent"), crm=_crm_log)

        adicionar_turno(telefone_db, "user", registro_privado(intent.get("intent")) if intent.get("intent") in INTENTS_PRIVADOS else texto)

        # Saudação extra removida — médico já viu welcome pós-verificação de identidade.
        # Enviar boas-vindas adicional antes da resposta real confunde (parece ignorar a pergunta).

        falhas = get_falhas(telefone_db)
        resposta = processar(telefone_db, intent, estado, texto, historico=historico, falhas=falhas)

        # Output filter cross-tenant: bloqueia resposta se vazar nome de outro médico.
        # Usa o MESMO resolvedor que processar() (_crm_autenticado): match por formato
        # BR alternativo e whatsapp_jid. Antes era match exato de telefone e o filtro
        # ficava desligado quando o formato divergia (achado 1, 2026-07).
        try:
            _crm_aut = _crm_autenticado(telefone_db)
            if _crm_aut:
                resposta_filtrada, vazamentos = filtrar_cross_tenant(resposta, _crm_aut)
                if vazamentos:
                    log.error(
                        f"CROSS_TENANT_LEAK tel={_mask_tel(telefone_db)} crm={_crm_aut} "
                        f"intent={intent.get('intent')} vazou={vazamentos[:3]}"
                    )
                    if ADMIN_NUMBER:
                        try:
                            enviar(ADMIN_NUMBER,
                                f"🚨 CROSS-TENANT LEAK bloqueado\n"
                                f"Médico: {_crm_aut}\nIntent: {intent.get('intent')}\n"
                                f"Vazou: {', '.join(vazamentos[:3])}")
                        except Exception:
                            pass
                    resposta = resposta_filtrada
        except Exception as _e_ct:
            log.warning(f"Filtro cross-tenant falhou: {_e_ct}")

        if intent.get("intent") in ("opt_out", "cancelar_consulta", "escalacao_humana", "encerramento"):
            clear_contexto(telefone_db)
            clear_pendente_disambiguacao(telefone_db)

        # I — registra contexto pra próximos turnos (só intents reconhecidos)
        if intent.get("intent") and intent["intent"] not in _INTENTS_SEM_CTX:
            campos_ctx = (PARAMS_DIALOGO if intent["intent"] == INTENT_DIALOGO else
                          PARAMS_ANALISE if intent["intent"] == INTENT_ANALISE else
                          ('mes', 'ano', 'base_periodo', 'assunto') if intent['intent'] == 'esclarecimento_financeiro' else
                          PARAMS_CODIGO if intent["intent"] in INTENTS_CODIGO else _CTX_HERDAVEIS)
            ctx_params = {k: intent[k] for k in campos_ctx if intent.get(k) not in (None, "")}
            set_contexto(telefone_db, intent["intent"], ctx_params)

        intt = intent.get("intent", "")
        if intt in ("fallback_menu", "desconhecido"):
            incrementar_falhas(telefone_db)
            if get_falhas(telefone_db) >= 2:
                if NUMERO_GESTAO:
                    resposta += (
                        f"\n\n💬 Posso te passar pra equipe da clínica?\n"
                        f"📞 {NUMERO_GESTAO}\n"
                        f"_(ou diga \"falar com gestão\")_"
                    )
                else:
                    resposta += "\n\nO contato da gestão não está disponível aqui. Para atendimento humano, procure o administrativo da clínica."
        elif intt != "falha_tecnica":
            resetar_falhas(telefone_db)
            # H — anexa sugestões follow-up pra intents do banco
            sugs = sugestoes_para(intt) if not _ctx and "?" not in resposta else ""
            if sugs:
                resposta = f"{resposta}\n\n{sugs}"

        enviar(jid_resposta, resposta, intencao=intt, crm=_crm_log)
        resposta_enviada = True
        adicionar_turno(telefone_db, "assistant", registro_privado(intt) if intt in INTENTS_PRIVADOS else resposta)

        # Telemetria não deve bloquear nem modificar a resposta financeira.
        try:
            from bot.estado import _conn as _conn_qualidade
            from bot.qualidade_conversa import registrar as _registrar_qualidade
            _cq = _conn_qualidade()
            try:
                _sinal = _registrar_qualidade(_cq, telefone_db, texto, resposta, intt)
            finally:
                _cq.close()
            if _sinal['tipo']:
                log.warning('QUALIDADE tipo=%s tel=%s sinais=%s', _sinal['tipo'], _mask_tel(telefone_db), _sinal['sinais'])
                if _sinal['alertar'] and ADMIN_NUMBER:
                    try:
                        enviar(ADMIN_NUMBER, 'FluxBot: possível dificuldade na conversa. '
                               f"Sinal: {_sinal['tipo']}. Conta: {_mask_tel(telefone_db)}. "
                               'Revisar no admin; o sinal não comprova erro. Nenhuma transcrição incluída.')
                    except Exception:
                        log.warning('QUALIDADE alerta não entregue')
        except Exception:
            log.warning('QUALIDADE registro indisponível')

        set_estado(telefone_db, "ativo")
        # Log estruturado pra métricas
        elapsed_ms = int((_time.time() - _t_start) * 1000)
        log.info(
            f"METRIC tel={_mask_tel(telefone_db)} intent={intt} estado={estado} "
            f"falhas={falhas} elapsed_ms={elapsed_ms} resp_len={len(resposta)}"
        )

    except Exception as e:
        log.error(f"Erro ao processar mensagem de {_mask_tel(telefone_db)}: {e}")
        # Sem isto o médico ficava no silêncio total quando algo estourava no
        # meio do processamento (achado 5). Só avisa se a resposta ainda não saiu.
        if not resposta_enviada:
            try:
                enviar(jid_resposta,
                    "Tive um problema pra responder agora. 🙏 Pode mandar sua pergunta de novo em instantes?")
            except Exception:
                pass

    return {"status": "ok"}


_health_anthropic_cache: dict = {}


@app.get("/health")
def health():
    """Health check completo: DB, Haiku, Evolution API.
    Retorna 200 se tudo OK, 503 se algum componente falha.
    Útil pra UptimeRobot / monitoramento externo."""
    import time
    checks = {}
    overall_ok = True

    # 1. SQLite acessível
    t0 = time.time()
    try:
        from db.schema import get_conn
        conn = get_conn()
        conn.execute("SELECT 1 FROM medicos LIMIT 1").fetchone()
        conn.close()
        checks["db"] = {"ok": True, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        checks["db"] = {"ok": False, "error": str(e)[:80], "ms": int((time.time() - t0) * 1000)}
        overall_ok = False

    # 2. Evolution API alcançável (instance connection)
    t0 = time.time()
    try:
        r = requests.get(
            f"{EVOLUTION_URL}/instance/connectionState/{EVOLUTION_INSTANCE}",
            headers={"apikey": EVOLUTION_APIKEY},
            timeout=3,
        )
        ok = r.status_code == 200
        if ok:
            state = r.json().get("instance", {}).get("state", "?")
            checks["evolution"] = {"ok": state == "open", "state": state, "ms": int((time.time() - t0) * 1000)}
            if state != "open":
                overall_ok = False
        else:
            checks["evolution"] = {"ok": False, "http": r.status_code, "ms": int((time.time() - t0) * 1000)}
            overall_ok = False
    except Exception as e:
        checks["evolution"] = {"ok": False, "error": str(e)[:80], "ms": int((time.time() - t0) * 1000)}
        overall_ok = False

    # 3. Anthropic API utilizável (chamada REAL de 1 token; cacheado por 60s).
    # ⚠️ Não usar models.list: ele não gasta crédito e responde OK mesmo com a
    # conta zerada — foi assim que o bot ficou mudo com health verde (2026-08-10).
    # Custo desta checagem: ~10 tokens por smoke (5min) ≈ centavos/mês.
    t0 = time.time()
    cached = _health_anthropic_cache.get("result")
    if cached and (time.time() - cached["t"]) < 60:
        checks["anthropic"] = cached["payload"]
        if not cached["payload"].get("ok"):
            overall_ok = False
    else:
        try:
            import anthropic as _anth
            from bot.intent import CLAUDE_MODEL as _health_model
            _anth.Anthropic(timeout=6.0).messages.create(
                model=_health_model,
                max_tokens=1,
                messages=[{"role": "user", "content": "ok"}],
            )
            payload = {"ok": True, "ms": int((time.time() - t0) * 1000)}
        except Exception as e:
            payload = {"ok": False, "error": str(e)[:120], "ms": int((time.time() - t0) * 1000)}
            overall_ok = False
        _health_anthropic_cache["result"] = {"t": time.time(), "payload": payload}
        checks["anthropic"] = payload

    response_body = {"status": "ok" if overall_ok else "degraded", "checks": checks}
    if not overall_ok:
        # Retorna 503 pra UptimeRobot detectar
        return JSONResponse(content=response_body, status_code=503)
    return response_body
