"""Wrapper Langfuse pra rastrear chamadas Haiku (custo, latência, tokens, traces).
No-op se LANGFUSE_PUBLIC_KEY não estiver no ambiente — seguro pra subir antes de configurar."""
import os
import logging
from typing import Optional

log = logging.getLogger(__name__)

_lf = None
_enabled = False

try:
    if os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"):
        from langfuse import Langfuse  # type: ignore
        _lf = Langfuse(
            public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
            secret_key=os.environ["LANGFUSE_SECRET_KEY"],
            host=os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com"),
        )
        _enabled = True
        log.info("Langfuse: ativo")
except Exception as e:
    log.warning(f"Langfuse: desabilitado ({e})")


def track_haiku(
    name: str,
    crm: Optional[str],
    intent: Optional[str],
    input_text: str,
    output_text: str,
    usage: dict,
    model: str,
    latency_ms: int,
) -> None:
    """Registra uma chamada Haiku no Langfuse. No-op se não configurado.
    usage: dict com input_tokens, output_tokens, cache_creation_input_tokens, cache_read_input_tokens."""
    if not _enabled or _lf is None:
        return
    try:
        trace = _lf.trace(
            name=name,
            user_id=crm or "anonymous",
            metadata={"intent": intent, "latency_ms": latency_ms},
            tags=[intent] if intent else None,
        )
        trace.generation(
            name=name,
            model=model,
            input=input_text[:2000],
            output=output_text[:2000],
            usage_details={
                "input": usage.get("input_tokens", 0),
                "output": usage.get("output_tokens", 0),
                "cache_creation_input_tokens": usage.get("cache_creation_input_tokens", 0),
                "cache_read_input_tokens": usage.get("cache_read_input_tokens", 0),
            },
        )
    except Exception as e:
        log.warning(f"Langfuse track falhou: {e}")


def flush() -> None:
    """Force flush antes do shutdown (Langfuse manda em batch async)."""
    if _enabled and _lf is not None:
        try:
            _lf.flush()
        except Exception:
            pass
