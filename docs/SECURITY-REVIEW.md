# Review de Segurança — whatsapp-medicos (FluxBot)

**Data:** 2026-05-14
**Escopo:** code review + security + fluxos críticos + cobertura
**Método:** 4 sub-agents paralelos, leitura estática (sem execução)

Documento de referência permanente — o relatório completo entregue antes da Sprint 1. Sprint 1 (C1+C3+A4) já mergeada; itens abaixo restantes pra Sprints 2+.

---

## Contexto do sistema

- **Entrada:** webhook FastAPI (`bot/webhook.py`) recebendo eventos da Evolution API
- **Roteamento:** regex (`bot/intent_regex.py`) → fallback LLM Anthropic Haiku (`bot/intent.py`)
- **Resposta:** `bot/responder.py` (78KB — god-object) consulta SQLite e formata resposta
- **Persistência:** SQLite (`db/*.py`), sincronizado periodicamente com SharePoint
- **Integrações:** Evolution API, Anthropic, Power BI, SharePoint
- **Stack:** Python + FastAPI + uvicorn + SQLite + anthropic SDK + faster-whisper + pandas

---

## 🚨 CRÍTICOS

### C1 — Webhook sem HMAC ✅ RESOLVIDO (Sprint 1, commit 5e5e28e)
Substituído por header `X-Webhook-Secret` + `ALLOWED_IPS` CIDR-aware.

### C2 — Autorização horizontal forjável
**Arquivos:** `bot/webhook.py:395-444` + `bot/responder.py:341-356`
Identidade do médico vem APENAS de `data.key.remoteJid` do payload. `_auto_registrar_jid()` (linhas 272-289 do webhook.py) vincula JID a CRM no primeiro contato sem qualquer challenge.

**Fix:** o fluxo "CRM + últimos 4 dígitos" que já existe para LID (`bot/webhook.py:540-582`) deve ser obrigatório também para qualquer JID novo. Nunca aceitar vínculo automático.

### C3 — PII massiva em logs + timing attack no admin ✅ RESOLVIDO (Sprint 1)

### C4 — Estado de disambiguação in-memory
**Arquivo:** `bot/responder.py:304`
```python
_pendente_disambiguacao: dict = {}
```
Quebra com `uvicorn --workers >1`. Perde estado em qualquer restart.

**Fix:** persistir em SQLite com o mesmo padrão de `verificacao_pendente` em `bot/estado.py` (3-4 funções: set/get/clear/expire).

### C5 — Health check mente sobre Anthropic
**Arquivo:** `bot/webhook.py:738-744`
`_anth.Anthropic()` apenas instancia o client — não faz request HTTP. UptimeRobot marca verde com Anthropic 100% caída.

**Fix:** `client.models.list()` (cheap call) ou remover o check para não dar falso positivo.

---

## ⚠️ ALTOS

### A1 — Anthropic SDK sem timeout
**Arquivos:** `bot/responder.py:117-142` (`_humanizar`) e `bot/intent.py:218-227`
SDK sem `timeout=` configurado. Webhook FastAPI é síncrono → request thread fica preso 1-3s+.
**Fix:** `anthropic.Anthropic(timeout=8.0)` em ambos. Idealmente migrar handler para `async def` + `httpx.AsyncClient`.

### A2 — Race em `ja_processado` e `checar_rate_limit`
**Arquivo:** `bot/estado.py:310-325, 336-354`
SELECT-then-INSERT sem transação imediata. Duas entregas concorrentes do mesmo `msg_id` ambas obtém `False` no SELECT antes do INSERT → mensagem processada 2×.
**Fix:** `INSERT OR IGNORE` primeiro, depois checar `conn.total_changes` para detectar duplicata atômicamente.

### A3 — ≥6 conexões SQLite por turno 🕒 DEFERIDO (2026-05-18)
**Arquivo:** `bot/responder.py:1422-1561` (fluxo `ultimo_mes`)
Cada helper (`_medico_por_telefone`, `_ultimo_repasse`, `_melhor_mes`, `_acumulado_ano`, `_liquido_anterior`, `_top_procedimentos`) abre/fecha `get_conn()` própria.

**Mitigantes atuais:** WAL mode + `busy_timeout=5000ms` (em `init_db`). Zero `Database is locked` nos logs nos últimos 7 dias. Carga real ~10 médicos ativos.

**Reabrir quando:** (a) `/health.db.ms` consistentemente >50ms, (b) aparecer `Database is locked` nos logs, (c) carga real passar de ~50 médicos ativos, ou (d) chegar volume sustentado >5 msg/min.

**Quando reabrir, fix preferido:** context-manager `with conn_scope() as conn:` em `gerar_resposta` (top do turno), subfunções aceitam `conn` opcional. ~1h30 + testes. Evita threading.local global que complica fixtures de teste.

### A4 — `requirements.txt` sem pinning ✅ RESOLVIDO (Sprint 1)

### A5 — `/admin/upload-pdfs` sem validação ✅ RESOLVIDO (2026-05-18, PR #5, commit b468f5a)
- `job_id` validado contra regex `^[a-zA-Z0-9_-]{1,64}$` no endpoint
- Cap de 25MB por arquivo via `read(MAX + 1)`
- Magic bytes conferidos vs extensão (`%PDF-`, `PK\x03\x04`, OLE)
- HTTPException 400/413 por arquivo (request continua, mas arquivo aparece como erro)

### A6 — `job_id` sem sanitização em mount Docker ✅ RESOLVIDO (2026-05-18, PR #7)
**Arquivo:** `db/operacao_extracao.py:32-44` + `bot/admin_routes.py`
- `garantir_job_dir` agora levanta `JobIdInvalido` se `job_id` falha regex `^[a-zA-Z0-9_-]{1,64}$` (bottom layer)
- 3 models pydantic (`ExtrairRequest`, `SharePointAppendRequest`, `CorrigirNomeRequest`) validam `job_id` via `field_validator` antes do handler (top layer — retorna 422 limpo)
- Defesa em profundidade: requests inválidos morrem em pydantic; mesmo se algo bypassar, `garantir_job_dir` recusa criar dir/mount.

### A7 — Fluxos críticos com ZERO testes

| Intent | Implementação | Cobertura |
|---|---|---|
| `previsao_pagamento` | responder.py:1534 | ❌ Zero testes (inclusive virada de ano dezembro→janeiro) |
| `imposto_anual` | responder.py:473, 1593 | ❌ Zero testes |
| `opt_out` | responder.py:1445 (UPDATE destrutivo) | ✅ Coberto na Sprint 1 (test_opt_out.py) |
| `frustracao`/`escalacao_humana` | responder.py:1458, 1501 | ❌ Zero testes |
| `procedimentos_mes` fallback "último disponível" | responder.py:1675 | ❌ Branch nunca exercitado |
| `glosas_detalhadas` quando mes=None | responder.py:1606 | ❌ Branch nunca exercitado |

### A8 — Hardcode de ano 202[0-9] em 7+ regex
**Arquivo:** `bot/intent_regex.py:137, 152, 175, 185, 211, 224`
```python
r"(?:(?:\s+de)?\s*[-/]?\s*(202[0-9]|2[3-9]))?"
```
**Bot quebra silenciosamente em 01/01/2030.**
**Fix:** trocar para `(20\d{2})`.

---

## 📊 MÉDIOS

- **M1** — `_dicas_repasse` (`bot/responder.py:212-213`) explode se `vlr_liquido` for None. Adicionar `float(rep.get("vlr_liquido") or 0)`.
- **M2** — `_resolver_lid_por_nome` (`bot/webhook.py:141-153`) faz match bidirecional substring → "ANA" casa com "ANA MARIA", "JULIANA", "ANALICE". Risco de vincular LID ao médico errado. Trocar por match por token completo após normalização.
- **M3** — `except Exception: pass` engolindo erros em notificação ao admin (`bot/responder.py:1483, 1525`, `bot/webhook.py:258`). Pelo menos `log.error()`.
- **M4** — `/health` exposto sem auth retornando estado interno (útil para enumeration).
- **M5** — `/snapshot/mensagens` expõe TODO histórico de TODOS médicos com um único Bearer token, sem rate-limit, sem paginação por médico.
- **M6** — `_validar_origem`: comparação direta em set sem `compare_digest`. Timing attack teórico em rede local. (Parcialmente coberto pela Sprint 1 — `_validar_origem` foi removido, mas `_VALID_KEYS` legado pode persistir em outros lugares — checar.)
- **M7** — Virada de ano em `_extrair_comparar_meses` (`intent_regex.py:268`): `"compara dezembro com janeiro"` em jan/2026 vira A=2026-12 e B=2026-01 invertendo cronologia.

---

## 📊 Cobertura — estado atual (pré-Sprint 1)

- 6/31 módulos com teste direto (~19%)
- `pytest-cov` **não está em** `requirements.txt`
- `bot/responder.py` tem ~28/66 funções referenciadas em algum teste

### Top 10 gaps por criticidade

1. `bot/webhook.py` — entry point HTTP (cobertura parcial pós-Sprint 1)
2. `bot/intent.py` — classificador LLM principal
3. `bot/estado.py` — máquina de estados de conversa
4. `bot/transcriber.py` — transcrição de áudio
5. `bot/responder.py::_humanizar` + `_repair_contextual`
6. `bot/responder.py::_buscar_paciente` + `_glosas_detalhadas` + `_formatar_glosas_detalhadas`
7. `bot/responder.py::_top_procedimentos_frequencia`
8. `db/operacao.py` + `db/operacao_extracao.py`
9. `db/enviar_repasses.py` + `db/preview_mensagens.py`
10. `db/recalcular_variacao.py`

### Setup recomendado

`requirements.txt`:
```
pytest-cov>=4.1
```

`.coveragerc`:
```ini
[run]
branch = True
source = bot, db
omit = tests/*, */__init__.py, evolution/*, scripts/*, migrations/*, db/seed_*.py, db/gerar_template_medicos.py, db/importar_tudo.py

[report]
exclude_lines = pragma: no cover, raise NotImplementedError, if __name__ == .__main__.:, if TYPE_CHECKING:
show_missing = True
skip_covered = False
precision = 1
```

---

## 🏗️ Refactor recomendado — `responder.py`

78KB é god-object. Quebrar em 3 fatias:

1. **`bot/data/queries.py`** (~600L) — `_ultimo_repasse`, `_top_*`, `_meses_com_glosa`, `_procedimentos_*`. Puras leituras SQLite.
2. **`bot/formatters.py`** (~500L) — `_formatar_*`. Funções puras dict → str. Testáveis sem DB.
3. **`bot/responder.py`** — `processar()` (dispatch), `_humanizar`, `_repair_contextual`, `_dicas_repasse`.

---

## 📎 Sanity checks já feitos

- ✅ `.env.example` não contém credenciais reais
- ✅ `.gitignore` ignora `.env`
- ✅ Não encontrado `shell=True`, `os.system`, `eval` nos paths produtivos
- ✅ Não encontrado SQL injection real (uso consistente de `?` placeholders)
- ⚠️ `db/seed_teste.py:348-350` usa f-string em DELETE, mas placeholders gerados internamente. Risco baixo (dev-only).
