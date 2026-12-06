"""Router /admin/* — endpoints administrativos pra admin externo (Streamlit).

Reusa funcoes de db/operacao.py e db/operacao_extracao.py.
Auth Bearer (mesmo BOT_API_TOKEN do /snapshot).
"""
import os
import re
import sys
import uuid
import hmac
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, field_validator

# adiciona db/ ao path pra importar operacao e operacao_extracao
_root = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(_root, "db"))
from operacao import gerar_preview_estruturado, disparar_competencia  # noqa: E402
from operacao_extracao import (  # noqa: E402
    garantir_job_dir, salvar_upload, listar_pdfs,
    extrair_todos, append_sharepoint_todos, atualizar_db_completo,
    corrigir_nome_xlsx, EXTRATORES,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])
_bearer = HTTPBearer(auto_error=False)

# A5 — hardening de upload-pdfs
_MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB por arquivo
_JOB_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_MAGIC_BYTES = {
    ".pdf":  (b"%PDF-",),
    ".xlsx": (b"PK\x03\x04",),
    ".xls":  (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    ".zip":  (b"PK\x03\x04",),
}


def _validar_job_id(job_id: str) -> None:
    if not _JOB_ID_RE.match(job_id):
        raise HTTPException(
            status_code=400,
            detail="job_id inválido (esperado: [a-zA-Z0-9_-]{1,64})",
        )


def _check_job_id_pydantic(v: str) -> str:
    """Validator pra usar em models pydantic (A6)."""
    if not isinstance(v, str) or not _JOB_ID_RE.match(v):
        raise ValueError("job_id inválido (esperado: [a-zA-Z0-9_-]{1,64})")
    return v


async def _ler_e_validar_upload(tipo: str, upload: UploadFile) -> bytes:
    conteudo = await upload.read(_MAX_UPLOAD_BYTES + 1)
    if len(conteudo) > _MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"{tipo}: arquivo excede {_MAX_UPLOAD_BYTES // (1024 * 1024)}MB",
        )
    ext = os.path.splitext(upload.filename or "")[1].lower() or ".pdf"
    expected = _MAGIC_BYTES.get(ext)
    if expected is None:
        raise HTTPException(
            status_code=400,
            detail=f"{tipo}: extensão não suportada: {ext}",
        )
    if not any(conteudo.startswith(magic) for magic in expected):
        raise HTTPException(
            status_code=400,
            detail=f"{tipo}: assinatura do arquivo não bate com {ext}",
        )
    return conteudo


def _auth(creds: HTTPAuthorizationCredentials = Depends(_bearer)):
    expected = os.getenv("BOT_API_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=500, detail="server token not configured")
    if creds is None or not hmac.compare_digest(creds.credentials, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token"
        )


# ============================================================
# PREVIEW + DISPARAR (ja existiam)
# ============================================================

class DispararRequest(BaseModel):
    competencia: str
    crms_aprovados: Optional[list[str]] = None
    dry_run: bool = True


@router.get("/preview-mensagens")
def preview_mensagens(competencia: str, _=Depends(_auth)):
    """Retorna lista estruturada de medicos da competencia com mensagem formatada."""
    try:
        return gerar_preview_estruturado(competencia)
    except Exception as e:
        log.exception("erro em preview_mensagens")
        raise HTTPException(status_code=500, detail=str(e)[:300])


@router.post("/disparar")
def disparar(req: DispararRequest, _=Depends(_auth)):
    """Dispara mensagens. Por default dry_run=True."""
    try:
        return disparar_competencia(
            competencia=req.competencia,
            crms_aprovados=req.crms_aprovados,
            dry_run=req.dry_run,
        )
    except Exception as e:
        log.exception("erro em disparar")
        raise HTTPException(status_code=500, detail=str(e)[:300])


# ============================================================
# UPLOAD + EXTRACAO + SHAREPOINT + ATUALIZAR DB
# ============================================================

@router.post("/upload-pdfs")
async def upload_pdfs(
    glosa: Optional[UploadFile] = File(None),
    produtividade: Optional[UploadFile] = File(None),
    honorarios_consulta: Optional[UploadFile] = File(None),
    honorarios_cirurgia: Optional[UploadFile] = File(None),
    job_id: Optional[str] = Form(None),
    _=Depends(_auth),
):
    """Recebe PDFs por tipo. Cria job_id se nao for fornecido.

    Salva cada PDF em /tmp/fluxbot-extracao/job-{job_id}/{tipo}.pdf
    """
    if job_id:
        _validar_job_id(job_id)
    else:
        job_id = uuid.uuid4().hex[:12]
    job_dir = garantir_job_dir(job_id)

    salvos = {}
    uploads = {
        "glosa": glosa,
        "produtividade": produtividade,
        "honorarios_consulta": honorarios_consulta,
        "honorarios_cirurgia": honorarios_cirurgia,
    }
    for tipo, upload in uploads.items():
        if upload is None:
            continue
        try:
            conteudo = await _ler_e_validar_upload(tipo, upload)
            destino = salvar_upload(job_dir, tipo, upload.filename or "uploaded.pdf", conteudo)
            salvos[tipo] = {"filename": upload.filename, "size": len(conteudo), "path": destino}
        except HTTPException as e:
            log.warning(f"upload de {tipo} rejeitado: {e.detail}")
            salvos[tipo] = {"error": str(e.detail)[:200]}
        except Exception as e:
            log.exception(f"upload de {tipo} falhou")
            salvos[tipo] = {"error": str(e)[:200]}

    return {
        "job_id": job_id,
        "job_dir": job_dir,
        "salvos": salvos,
        "tipos_disponiveis": list(listar_pdfs(job_dir).keys()),
    }


class ExtrairRequest(BaseModel):
    job_id: str
    competencia: str  # YYYY-MM

    _v_job_id = field_validator("job_id")(_check_job_id_pydantic)


@router.post("/extrair")
def extrair(req: ExtrairRequest, _=Depends(_auth)):
    """Extrai os 4 tipos PDF do job. Roda os scripts pipeline-tope via Docker."""
    try:
        return extrair_todos(req.job_id, req.competencia)
    except Exception as e:
        log.exception("erro em extrair")
        raise HTTPException(status_code=500, detail=str(e)[:300])


class SharePointAppendRequest(BaseModel):
    job_id: str
    competencia: str  # YYYY-MM

    _v_job_id = field_validator("job_id")(_check_job_id_pydantic)


@router.post("/sharepoint/append")
def sharepoint_append(req: SharePointAppendRequest, _=Depends(_auth)):
    """Append dos XLSX gerados nos arquivos master do SharePoint."""
    try:
        return append_sharepoint_todos(req.job_id, req.competencia)
    except Exception as e:
        log.exception("erro em sharepoint_append")
        raise HTTPException(status_code=500, detail=str(e)[:300])


class CorrigirNomeRequest(BaseModel):
    job_id: str
    competencia: str
    tipo: str
    crm: Optional[str] = None
    nome_atual: Optional[str] = None
    nome_novo: str

    _v_job_id = field_validator("job_id")(_check_job_id_pydantic)


@router.post("/extracao/corrigir-nome")
def extracao_corrigir_nome(req: CorrigirNomeRequest, _=Depends(_auth)):
    """Edita o XLSX gerado pra trocar nome do medico em linhas que batem o filtro.
    Filtra por CRM (preferido) ou nome_atual. Retorna resumo+qualidade atualizados."""
    try:
        return corrigir_nome_xlsx(
            job_id=req.job_id,
            competencia=req.competencia,
            tipo=req.tipo,
            crm=req.crm,
            nome_atual=req.nome_atual,
            nome_novo=req.nome_novo,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        log.exception("erro em corrigir-nome")
        raise HTTPException(status_code=500, detail=str(e)[:300])


@router.post("/db/atualizar")
def db_atualizar(_=Depends(_auth)):
    """Roda atualizar_db_sharepoint.py — importa Master Excel mais recente do SharePoint
    pra medicos.db do FluxBot. Bloqueia ate finalizar (pode levar 1-2 min)."""
    try:
        return atualizar_db_completo()
    except Exception as e:
        log.exception("erro em db_atualizar")
        raise HTTPException(status_code=500, detail=str(e)[:300])
