"""Router /snapshot/* — leitura para admin externo. Auth via Bearer token."""
import os
import hmac
import time
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from bot.estado import listar_mensagens_log

router = APIRouter(prefix="/snapshot", tags=["snapshot"])
_bearer = HTTPBearer(auto_error=False)
_start_time = time.time()
BOT_ID = "fluxbot"
VERSION = "0.1.0"


def _auth(creds: HTTPAuthorizationCredentials = Depends(_bearer)):
    expected = os.getenv("BOT_API_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=500, detail="server token not configured")
    if creds is None or not hmac.compare_digest(creds.credentials, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="invalid token")


@router.get("/health")
def health(_=Depends(_auth)):
    return {
        "status": "ok",
        "bot_id": BOT_ID,
        "version": VERSION,
        "uptime_seconds": int(time.time() - _start_time),
        "db_ok": True,
    }


@router.get("/mensagens")
def mensagens(desde: str = None, limit: int = 500, _=Depends(_auth)):
    limit = max(1, min(limit, 5000))
    rows = listar_mensagens_log(desde=desde, limit=limit)
    return [
        {
            "msg_id": str(r["id"]),
            "contato_id": r["telefone"],
            "contato_nome": None,
            "canal": "whatsapp",
            "direcao": r["direcao"],
            "conteudo": r["conteudo"],
            "intencao": r["intencao"],
            "criado_em": r["criado_em"],
        }
        for r in rows
    ]
