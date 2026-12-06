# Sprint 2 de Segurança — Plano

**Status:** ✅ concluído em 2026-05-14 (PR #1, commit `227b402`). Em produção desde então. Sprint 1 foi reaplicada depois (commit `71a84a6`, "sprint-1-replay", PR #3) porque o deploy da Sprint 2 acidentalmente sobrescreveu mudanças da Sprint 1 — recuperado sem incidente em prod.
**Validação 2026-05-18:** `/health` retorna `checks.anthropic.ok=true` com latência real (C5); código de `_verificar_ou_registrar_jid` em `bot/webhook.py:320` confirma C2; `timeout=8.0` em `bot/intent.py:31` e `bot/responder.py:16` confirma A1; `INSERT OR IGNORE` em `bot/estado.py:319` confirma A2; tabela `pendente_disambiguacao` + funções em `bot/estado.py:80,409-442` confirmam C4.
**Backlog não coberto aqui** (continua em `SECURITY-REVIEW.md`): A3 — pool de conexões SQLite; A5 — hardening de `/admin/upload-pdfs`.
**Base:** [SECURITY-REVIEW.md](SECURITY-REVIEW.md) (revisão completa) + [SECURITY-SPRINT-1.md](SECURITY-SPRINT-1.md) (descoberta da topologia)
**Estimativa original:** 3-4h focadas

---

## Itens

| Item | Tipo | Esforço | Onde |
|---|---|---|---|
| C2 — auto-registro JID exige CRM+sufixo | Crítico | ~1h30 | `bot/webhook.py`, reusar fluxo LID |
| C4 — `_pendente_disambiguacao` → SQLite | Crítico | ~30min | `bot/responder.py:304`, padrão `verificacao_pendente` |
| C5 — `/health` checa Anthropic de verdade | Crítico | ~10min | `bot/webhook.py:738-744` |
| A1 — timeout Anthropic SDK | Alto | ~5min | `bot/responder.py:117`, `bot/intent.py:218` |
| A2 — `ja_processado` atômico | Alto | ~20min | `bot/estado.py:310-325, 336-354` |

Total: ~2h45 de código + ~30min testes + ~30min deploy/validação + ~30min margem.

---

## Ordem recomendada

1. **A1 (timeout) + A2 (race)** — quick wins, 25min, baixo risco. Faz primeiro pra ganhar momentum.
2. **C5 (/health real)** — 10min, trivial. Continua quick.
3. **C4 (estado em SQLite)** — 30min, refatoração pequena seguindo padrão existente.
4. **C2 (JID auto-register)** — 1h30, mais delicado. Toca fluxo de auth. **Risco maior:** quebrar médicos já cadastrados se a lógica de "JID novo" não for bem distinguida de "JID já vinculado".

---

## Hints de implementação

### C2 — JID auto-register

**Estado atual** (`bot/webhook.py:272-289`):
```python
def _auto_registrar_jid(telefone_db: str):
    # se médico ativo tem o telefone batendo, vincula whatsapp_jid sem perguntar
```

**Fix proposto:**
- Detectar quando o JID que está chegando é **novo** (médico tem telefone cadastrado mas `whatsapp_jid IS NULL`)
- Ao invés de vincular silenciosamente, **iniciar fluxo de verificação** (mesmo `iniciar_verificacao` usado para LID em `bot/webhook.py:540-582`)
- Só vincular após CRM + últimos 4 dígitos confirmados
- Cuidado especial com médicos já vinculados (whatsapp_jid preenchido) — esses **NÃO** devem ser re-verificados

**Casos de teste obrigatórios:**
- Médico com telefone cadastrado, JID novo → entra em verificação
- Médico com `whatsapp_jid` já preenchido → passa direto
- JID que não bate com nenhum telefone → comportamento atual (não cadastrado)
- Médico passa pela verificação → JID é vinculado

### C4 — Estado em SQLite

**Padrão de referência:** `bot/estado.py` já tem tabela `verificacao_pendente` com funções `iniciar_verificacao`, `get_verificacao_pendente`, `avancar_verificacao_para_telefone`, `remover_verificacao_pendente`, `incrementar_tentativa_verificacao`.

Criar 4 funções análogas pra disambiguação:
- `set_pendente_disambiguacao(telefone, dados, ttl_seconds=300)`
- `get_pendente_disambiguacao(telefone)` — retorna None se expirou
- `clear_pendente_disambiguacao(telefone)`
- Schema: `pendente_disambiguacao(telefone PK, payload TEXT, expires_at INTEGER)`

### C5 — /health Anthropic real

```python
# em /health, na seção Anthropic:
try:
    _anth.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"]).models.list(limit=1)
    checks["anthropic"] = {"ok": True, "ms": ...}
except Exception as e:
    checks["anthropic"] = {"ok": False, "error": str(e)[:80]}
    overall_ok = False
```

Cuidado: `models.list()` cobra 0 mas consome rate limit. Cachear resultado por 60s pra não estourar.

### A1 — Timeout

```python
# bot/responder.py e bot/intent.py
client = anthropic.Anthropic(timeout=8.0)
```

### A2 — `ja_processado` atômico

```python
def ja_processado(msg_id: str) -> bool:
    conn = get_conn()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO mensagens_processadas (msg_id, ts) VALUES (?, ?)",
            (msg_id, int(time.time()))
        )
        conn.commit()
        # se total_changes == 0, a linha já existia (duplicata)
        return conn.total_changes == 0
    finally:
        conn.close()
```

Análogo pra `checar_rate_limit`.

---

## Testes a adicionar

| Teste | Cobre |
|---|---|
| `test_webhook_auto_jid.py::test_jid_novo_inicia_verificacao` | C2 |
| `test_webhook_auto_jid.py::test_jid_existente_passa_direto` | C2 |
| `test_disambiguacao_persiste.py::test_set_get_clear` | C4 |
| `test_disambiguacao_persiste.py::test_expira_apos_ttl` | C4 |
| `test_health.py::test_health_falha_se_anthropic_quebra` | C5 |
| `test_estado.py::test_ja_processado_atomico` | A2 |
| `test_estado.py::test_rate_limit_atomico` | A2 |

---

## Deploy (padrão Sprint 1)

1. Branch `security/sprint-2` a partir do `main`
2. `pytest` antes (verde)
3. Implementar item a item, commit por item
4. `pytest` depois (verde)
5. Push + PR
6. Deploy: ssh na VM (203.0.113.11, `ubuntu`), `git fetch && git checkout security/sprint-2`, `./venv/bin/pip install -r requirements.txt` (se mudou), `sudo systemctl restart fluxbot`
7. Validar via `journalctl -u fluxbot -f`
8. Merge

**Importante:** se Sprint 2 mexer em coisas que afetam Evolution config, atualizar webhook **antes** do restart (mesma sequência da Sprint 1).

---

## Referências cruzadas

- Topologia VM: [memory: project_fluxbot_topologia](./docs/RUNBOOK.md)
- Padrão de segredos: [memory: feedback_segredos_nao_no_chat](./docs/SECURITY-REVIEW.md)
- Sem atribuição Claude: [memory: feedback_sem_atribuicao_claude](./docs/SECURITY-REVIEW.md)
