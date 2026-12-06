# Sprint 1 Segurança — Descoberta e Plano

**Data:** 2026-05-14
**Escopo:** C1 (HMAC webhook), C3 (PII em logs), A4 (pinning requirements)
**Status:** Investigação em andamento

---

## 1. Topologia atual (descoberta)

### Componentes confirmados pelo repo

| Componente | Onde | Porta | Como roda |
|---|---|---|---|
| FluxBot FastAPI | VM Oracle Cloud (203.0.113.11) | 8000 | systemd `fluxbot` |
| Evolution API v2.3.7 | Mesma VM, Docker | 8080 | docker-compose (`evolution/docker-compose.yml`) |
| Postgres (Evolution) | Docker | interno | docker-compose |
| Redis (Evolution) | Docker | interno | docker-compose |
| SQLite (FluxBot) | Disco da VM | — | `medicos.db` |

### Pistas no repo

- `evolution/docker-compose.yml` declara `extra_hosts: host.docker.internal:host-gateway` → Evolution provavelmente alcança o FluxBot via `http://host.docker.internal:8000/webhook`.
- **Não existe** script no repo que configure a URL do webhook na Evolution. Foi feito manualmente via API.
- `EVOLUTION_APIKEY` é usada tanto pra:
  - Outbound: FluxBot → Evolution (`/chat/findContacts/...`, `/message/sendText/...`)
  - Inbound: validar `payload.apikey` quando Evolution → FluxBot (em `_validar_origem`)
- `RESTRICT_IP=true` no `.env.example` esperando origem `127.0.0.1`/`::1`. **Problema:** se Evolution roda em Docker e chama via `host.docker.internal`, a origem na perspectiva do FastAPI é o IP do bridge Docker (geralmente `172.17.0.1` ou similar), **não** `127.0.0.1`. Confirmar na VM.

### Confirmado na VM (SSH 2026-05-14)

- ✅ **Caddy ativo** em `:8443` (basic_auth → localhost:8080 Evolution) e `:8444` → localhost:8001. **Não** proxya o webhook do bot.
- ✅ **Webhook URL configurado na Evolution:**
  ```
  url: http://host.docker.internal:8000/webhook
  headers: null
  enabled: true
  events: MESSAGES_UPSERT, MESSAGES_UPDATE, CONTACTS_UPSERT, CONTACTS_UPDATE
  ```
- ✅ **RESTRICT_IP=false** no `.env` de prod (a apikey no body é o único defense atual)
- ✅ **Origem real** das requisições nos logs: `172.19.0.4` (IP do container Evolution na rede `evolution_default`). **Não** é 127.0.0.1 nem 172.17.0.1 — confirma que `RESTRICT_IP=true` com whitelist atual quebraria tudo.
- ✅ **uvicorn bind:** `--host 0.0.0.0 --port 8000` (systemd) — exposto em todas as interfaces da VM
- ✅ **UFW inativo** — só Oracle Security List controla acesso externo
- ✅ **Externo:** portas 8000 e 8080 **bloqueadas pela Oracle SL** (timeout de fora). Confirmado via curl externo.
- ✅ **Evolution v2.3.7 webhook config aceita `headers` custom** (campo existe no schema do retorno)

### Implicação prática

Atacante externo precisa primeiro entrar na Oracle VCN ou ganhar shell na VM. Não é internet-direct, mas qualquer pivot interno (outra VM no mesmo subnet, container malicioso, dev que clonou .env) consegue forjar /webhook trivialmente.

**Risco residual hoje:** alto-médio. Não é "qualquer um com internet", mas é "qualquer um com acesso lateral à VCN ou à `.env`".

---

## 2. Risco C1 — diagnóstico

**Estado atual:** `_validar_origem` confia em `payload["apikey"]` ser igual a `EVOLUTION_APIKEY` ou `EVOLUTION_INSTANCE_TOKEN`. Mesma chave usada outbound. Vazamento em qualquer lugar (log, env exposta, cliente HTTP debug) permite forjar mensagens.

**Vetor de ataque:**
1. Atacante obtém `EVOLUTION_APIKEY`
2. POST direto no `/webhook` com `remoteJid` de qualquer médico
3. Bot processa, consulta SQLite, responde no JID do atacante — **leak total de dados financeiros**

**Por que `RESTRICT_IP` não basta:**
- Atrás de qualquer proxy, `request.client.host = 127.0.0.1` (sempre passa)
- Mesmo sem proxy, se o atacante tiver acesso a outra instância na mesma VM/rede, ainda passa

---

## 3. Fix proposto (a confirmar com a gestão)

### Camadas (defense in depth)

1. **Secret dedicado em header (`X-Webhook-Secret`)**
   - Nova env: `WEBHOOK_SECRET` (gerar via `python3 -c "import secrets;print(secrets.token_urlsafe(32))"`)
   - Validar com `hmac.compare_digest` (constant time)
   - Configurar Evolution pra enviar via `WEBHOOK_HEADERS` (ex: `WEBHOOK_HEADERS=[{"name":"X-Webhook-Secret","value":"..."}]`)
   - **Independente** da `EVOLUTION_APIKEY` — vazamento dela não compromete inbound

2. **Manter checagem do `apikey` no body como fallback** durante migração (rolar em fases)
   - Fase A: aceitar header OU body (ambos válidos) + log warning quando só body chega
   - Fase B (após confirmar todos os deliveries vêm com header): exigir header

3. **IP allowlist real**
   - Se há proxy: ler `X-Forwarded-For` (primeiro IP) com `request.headers.get("x-forwarded-for", "").split(",")[0].strip()`
   - Whitelist: o IP do container Evolution (Docker bridge) ou IP público fixo

### O que NÃO vou fazer agora

- **HMAC verdadeiro sobre o body**: exigiria Evolution assinar payload com chave compartilhada. Evolution v2.3.7 **não suporta nativamente** (até onde sei). Header secret + TLS resolve 95% do risco.
- **Mover pra `async def` + httpx**: refactor maior, fica pra Sprint 2 (A1).

---

## 4. Plano de implementação (atualizado pós-descoberta)

### Fase A — código aceita header opcional (compat zero-downtime)

1. Em `bot/webhook.py`:
   - Nova env opcional: `WEBHOOK_SECRET`
   - `_validar_origem(payload, request)` passa a aceitar:
     - **OU** `X-Webhook-Secret` header válido (via `hmac.compare_digest`)
     - **OU** `payload.apikey` em `_VALID_KEYS` (path atual — mantido pra compat)
   - Log warning quando só vem via body (vai sumir após Fase B)
2. Em `_validar_origem`: trocar comparação `in _VALID_KEYS` por `hmac.compare_digest` iterando (constant-time também pra apikey).
3. Reabilitar `RESTRICT_IP` com whitelist correta: aceitar `127.0.0.1`, `::1`, **e o IP do container Evolution** (172.19.0.4) — ou um CIDR `172.19.0.0/16`. Configurável via env `ALLOWED_IPS`.

### Fase B — Evolution passa a mandar header (deploy ops)

4. Gerar secret: `python3 -c "import secrets;print(secrets.token_urlsafe(32))"`
5. `.env` do FluxBot: `WEBHOOK_SECRET=...`
6. Atualizar webhook na Evolution via API:
   ```bash
   curl -X POST http://localhost:8080/webhook/set/medicos-repasse \
     -H "apikey: $EVOLUTION_APIKEY" -H "Content-Type: application/json" \
     -d '{"webhook":{"url":"http://host.docker.internal:8000/webhook",
                     "headers":{"X-Webhook-Secret":"<SECRET>"},
                     "enabled":true,
                     "events":["MESSAGES_UPSERT","MESSAGES_UPDATE","CONTACTS_UPSERT","CONTACTS_UPDATE"]}}'
   ```
   *(formato exato do endpoint a confirmar — v2.3.7 usa `/webhook/set/{instance}`)*
7. Validar nos logs do FluxBot que os webhooks estão chegando com header (warning antigo deve sumir)
8. Após 24-48h sem warning: exigir header (remover fallback do body)

### Fase C — bloqueio definitivo

9. Em `bot/webhook.py`: remover aceitação de `payload.apikey` no body. Header obrigatório.
10. `RESTRICT_IP=true` com whitelist apropriada.
11. Considerar mover bind do uvicorn de `0.0.0.0` pra apenas `127.0.0.1` + ajustar Evolution pra chamar via `localhost:8000` (mas isso quebra `host.docker.internal` — alternativa é deixar 0.0.0.0 + UFW interno bloqueando tudo exceto docker bridge).
