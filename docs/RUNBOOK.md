# FluxBot — Runbook Operacional

Procedimentos operacionais pra rodar, debugar e manter o FluxBot em produção. Mantenha atualizado: se algo aqui ficou desatualizado, corrija no mesmo PR da mudança.

## Topologia rápida

| Item | Valor |
|---|---|
| VM | `203.0.113.10` (Hetzner CX23, hostname `fluxbot`) — migrado da Oracle `203.0.113.11` em 2026-06-27 |
| Usuário SSH | `root`, só por chave (`ssh-key-2026-04-23.key`) |
| Código na VM | `/opt/fluxbot` — **não é clone git**; deploy é por arquivo via `scp` |
| venv | `/opt/fluxbot/venv` (Python 3.12 via uv) |
| Service | `systemctl: fluxbot.service` |
| Porta interna | `8000` (uvicorn) |
| Evolution API | `http://localhost:8080` (Docker, bind 127.0.0.1) |
| DB | `/opt/fluxbot/db/medicos.db` (SQLite, WAL mode) |
| Webhook auth | `X-Webhook-Secret` (HMAC) + `ALLOWED_IPS=172.18.0.0/16,127.0.0.1` |
| Admin auth | Bearer `BOT_API_TOKEN` em `/admin/*` e `/snapshot/*` |

Os comandos abaixo usam o alias `fluxbot` — configurar uma vez no `~/.ssh/config` da máquina de operação:

```
Host fluxbot
  HostName 203.0.113.10
  User root
  IdentityFile ~/.ssh/ssh-key-2026-04-23.key
```

Topologia: uma VM com o bot (FastAPI) + Evolution API em Docker, SQLite local e sync para o dashboard via Supabase.

---

## Operações comuns

### Health check
```bash
ssh fluxbot 'curl -s http://localhost:8000/health' | jq
```
Resposta esperada: `status=ok` com `checks.{db,evolution,anthropic}.ok=true`. Se algum check falhar, ver seção [Diagnóstico de falha](#diagnóstico-de-falha).

### Logs ao vivo
```bash
ssh fluxbot 'journalctl -u fluxbot -f --no-hostname'
```
Logs históricos com filtro:
```bash
ssh fluxbot 'journalctl -u fluxbot --since "1 hour ago" -p warning..err'
```

### Restart do serviço
```bash
ssh fluxbot 'systemctl restart fluxbot && sleep 3 && systemctl is-active fluxbot'
```

### Status do Evolution
```bash
ssh fluxbot 'docker ps --filter name=evolution --format "{{.Status}}"'
```
Se Evolution está down: `docker restart <container>` ou ver `docker logs <container> --tail 50`.

---

## Deploy de mudança nova (procedimento padrão)

Premissa: mudança commitada em `main` no GitHub. **A VM não é clone git** — o deploy é
por arquivo, do clone local pra VM.

```bash
# 1. atualizar o clone local
git pull --ff-only origin main

# 2. backup na VM do(s) arquivo(s) que vão mudar
ssh fluxbot 'cp /opt/fluxbot/bot/arquivo.py /opt/fluxbot/bot/arquivo.py.bak-$(date +%Y%m%d)'

# 3. subir o(s) arquivo(s) — mesma árvore: bot/…, db/…, scripts/…
scp bot/arquivo.py fluxbot:/opt/fluxbot/bot/arquivo.py

# 4. import check ANTES do restart — pegadinha: db/ não está no PYTHONPATH do systemd
#    (só entra via sys.path.insert em runtime); o check correto importa o app inteiro
ssh fluxbot 'cd /opt/fluxbot && PYTHONPATH=/opt/fluxbot:/opt/fluxbot/bot ./venv/bin/python -c "import bot.webhook" && echo IMPORT_OK'

# 5. restart + health
ssh fluxbot 'systemctl restart fluxbot.service && sleep 3 && systemctl is-active fluxbot.service && curl -s http://localhost:8000/health'
```

Validação pós-deploy:
1. `/health` retorna ok
2. `journalctl -u fluxbot -f` por ~1min — "Application startup complete", sem traceback
3. Smoke manual: mandar 1 mensagem de teste pelo WhatsApp e validar resposta

Se quebrar: restaurar o `.bak-AAAAMMDD` por cima + restart.

---

## Diagnóstico de falha

### `/health.anthropic.ok=false`
Possíveis causas:
- API key expirada/inválida → verificar `ANTHROPIC_API_KEY` no `.env` da VM
- Rate limit → checar quota em https://console.anthropic.com
- Timeout (>8s) → ver `bot/intent.py:31` e `bot/responder.py:16` que usam `timeout=8.0`

### `/health.evolution.ok=false` ou `state != "open"`
- Container Evolution caiu → `docker restart`
- Sessão WhatsApp expirou (QR code precisa rescan) → acessar Evolution Manager UI
- Network interno do Docker quebrou → `docker network ls` e `inspect`

### `/health.db.ok=false`
Raro com SQLite local. Causa típica: disco cheio. `df -h` na VM.

### `Database is locked` nos logs
- Confirmar WAL mode ativo: `sqlite3 db/medicos.db "PRAGMA journal_mode"` deve retornar `wal`
- Se aparecer recorrente, é gatilho pra reabrir [A3 no SECURITY-REVIEW](SECURITY-REVIEW.md#a3--6-conexões-sqlite-por-turno-)

### Bot não responde
1. `/health` ok? Se não, ver acima.
2. Logs mostram webhook chegando? `journalctl -u fluxbot -f` enquanto manda msg.
3. Se webhook não chega: Evolution não está enviando. Checar config do webhook no Evolution Manager.
4. Se webhook chega mas retorna 401: `X-Webhook-Secret` mal configurado. Comparar `.env` da VM com o `headers` no Evolution.
5. Se 403: IP origem fora de `ALLOWED_IPS`.

---

## Rotação de segredos

### `WEBHOOK_SECRET` (auth do webhook Evolution → bot)

1. Gerar novo: `python3 -c "import secrets;print(secrets.token_urlsafe(32))"`
2. Editar `.env` na VM: `ssh fluxbot 'cd /opt/fluxbot && nano .env'` — só altera `WEBHOOK_SECRET`
3. Atualizar Evolution antes de restartar bot:
```bash
curl -X POST "http://localhost:8080/webhook/set/<instance>" \
  -H "apikey: $EVOLUTION_APIKEY" \
  -H "Content-Type: application/json" \
  -d '{"webhook":{"url":"...","headers":{"X-Webhook-Secret":"<novo>"},...}}'
```
4. `systemctl restart fluxbot`
5. Smoke test (mandar 1 msg)

### `ANTHROPIC_API_KEY`
1. Gerar nova no console Anthropic
2. Editar `.env`, restart, validar `/health.anthropic`
3. Revogar a antiga **só após** confirmar que nova funciona

### `BOT_API_TOKEN` (auth Streamlit admin)
1. Gerar novo (mesma técnica do WEBHOOK_SECRET)
2. Editar `.env` da VM + secrets do Streamlit admin (em `~/projetos/admin-bots/`)
3. Restart bot + admin

**Regra:** nunca cole segredos no chat do Claude. Gere direto na máquina alvo via SSH. Ver `feedback_segredos_nao_no_chat.md`.

---

## Backup e restore do SQLite

### Backup manual
```bash
ssh fluxbot 'cd /opt/fluxbot && sqlite3 db/medicos.db ".backup db/medicos-$(date +%Y%m%d-%H%M%S).db.bak"'
```

### Restore
1. Parar service: `systemctl stop fluxbot`
2. Mover atual (em `/opt/fluxbot`): `mv db/medicos.db db/medicos.db.broken-$(date +%s)`
3. Copiar backup: `cp db/medicos-XXXXXXXX.db.bak db/medicos.db`
4. Start: `systemctl start fluxbot`
5. Validar `/health` + smoke

### Backup automático
Backups manuais ficam em `db/medicos-*.db.bak`. Não há rotação automática hoje (TODO: cron + S3).

---

## Disparo de mensagens (operação principal)

### Pipeline mensal
1. Upload de PDFs/XLSX via Streamlit admin (`http://<admin-host>`): glosa, produtividade, honorários (consulta + cirurgia)
2. `/admin/extrair?job_id=...&competencia=YYYY-MM` — extrai via Docker `pipeline-tope-extractor`
3. `/admin/sharepoint/append?job_id=...&competencia=...` — append nos XLSX master
4. `/admin/db/atualizar?competencia=...` — sincroniza SQLite com XLSX
5. `/admin/preview-mensagens?competencia=...` — gera lista de médicos + mensagem formatada
6. Revisar nomes/CRMs (endpoint `/admin/corrigir-nome` se houver erro)
7. `/admin/disparar` com `dry_run=true` primeiro, depois `dry_run=false`

### Conferir status de disparo
- Endpoint `/snapshot/mensagens?dias=7` retorna agregado IN/OUT por dia
- Logs `mensagens_log` na DB: `sqlite3 db/medicos.db "SELECT direcao, COUNT(*) FROM mensagens_log WHERE criado_em >= date('now','-7 days') GROUP BY direcao"`

### Diagnóstico de inativos
```bash
ssh fluxbot 'cd /opt/fluxbot && ./venv/bin/python scripts/diagnose_inativos.py'
```
Saída agregada (sem PII): buckets de médicos que receberam mas não responderam, pico de disparo, janela 60d.

---

## Fluxo de verificação de identidade (challenge JID)

Implementado por C2 (Sprint 2). Quando médico com telefone cadastrado escreve pela primeira vez:
1. Bot detecta JID novo (sem `whatsapp_jid` no cadastro)
2. Pede CRM
3. Médico envia CRM (só dígitos, ver `CRM_ALIASES` pra códigos da clínica)
4. Bot confere e pede últimos 4 dígitos do telefone
5. Se confere: vincula `whatsapp_jid` ao cadastro, segue fluxo normal
6. Após 3 tentativas erradas: bloqueia por 15min (`verificacao_pendente.bloqueado_ate`)

O mesmo desafio roda por um segundo caminho: remetente `@lid` que não resolve para
nenhum médico (`bot/webhook.py`, bloco do LID). **Esse caminho retorna antes do rate
limit**, então o bloqueio de 15min é o único freio que ele tem — foi por isso que a
ausência dele virou risco de acesso indevido (item R, 2026-08-21).

Enquanto o bloqueio vale, nenhuma etapa é avaliada e a linha **não** é apagada: apagar
era o bug original, porque a mensagem seguinte reabria a rodada com o contador zerado.

### Resetar verificação de um médico (debug)
A chave de `verificacao_pendente` é `lid` — que guarda o número LID **ou** o telefone,
conforme o caminho que iniciou o desafio. (Antes de 2026-08-21 este comando dizia
`WHERE telefone=...`, coluna que nunca existiu.) O `DELETE` também limpa o bloqueio.
```bash
ssh fluxbot 'cd /opt/fluxbot && sqlite3 db/medicos.db "UPDATE medicos SET whatsapp_jid=NULL WHERE crm=''XXXXX''; DELETE FROM verificacao_pendente WHERE lid=''55819...''"'
```
Para só liberar o bloqueio, preservando o progresso:
```bash
ssh fluxbot 'cd /opt/fluxbot && sqlite3 db/medicos.db "UPDATE verificacao_pendente SET bloqueado_ate=NULL WHERE lid=''55819...''"'
```

---

## Comandos `gh` úteis

```bash
gh pr create --title "..." --body "..."   # criar PR
gh pr list --state open                   # PRs abertos
gh pr merge <num> --squash --delete-branch # merge squash
gh issue list --state open                # issues abertas
gh issue view <num>                       # detalhe
gh issue close <num> --reason "not planned" # fechar
gh run list --limit 5                     # CI runs (se houver)
```

---

## Smoke health check automatizado

Script: `scripts/smoke_health.py`. Roda via cron a cada 5min, chama `/health`, alerta no Telegram em transições ok→fail e fail→ok. Re-alerta a cada hora se permanecer down.

### Setup inicial (uma vez)

1. **Criar bot Telegram:**
   - Mandar `/newbot` para [@BotFather](https://t.me/BotFather)
   - Anotar o `Bot Token` retornado

2. **Pegar chat_id:**
   - Mandar `/start` (qualquer msg) para o seu bot
   - Abrir `https://api.telegram.org/bot<TOKEN>/getUpdates`
   - Copiar `result[0].message.chat.id`

3. **Adicionar ao `.env` da VM** (não cole no chat — gere/edite diretamente via SSH):
   ```
   TELEGRAM_BOT_TOKEN=<token>
   TELEGRAM_CHAT_ID=<chat_id>
   ```

4. **Testar manualmente:**
   ```bash
   ssh fluxbot 'cd /opt/fluxbot && ./venv/bin/python scripts/smoke_health.py; echo exit=$?'
   ```
   Saída esperada: exit=0, nenhum alerta (porque `/health` está ok).

5. **Forçar alerta de teste:** parar o fluxbot por ~10s, rodar o script, ver msg chegar no Telegram, voltar fluxbot:
   ```bash
   ssh fluxbot 'systemctl stop fluxbot && ./venv/bin/python /opt/fluxbot/scripts/smoke_health.py; systemctl start fluxbot && sleep 3 && ./venv/bin/python /opt/fluxbot/scripts/smoke_health.py'
   ```

6. **Instalar cron a cada 5min:**
   ```bash
   ssh fluxbot 'crontab -l 2>/dev/null | grep -v smoke_health; echo "*/5 * * * * cd /opt/fluxbot && ./venv/bin/python scripts/smoke_health.py >> /tmp/fluxbot-smoke.log 2>&1" | crontab -'
   ssh fluxbot 'crontab -l | grep smoke'
   ```

### Variáveis ajustáveis
- `SMOKE_RE_ALERT_SECONDS` (default 3600) — intervalo de re-alerta enquanto permanece down
- `SMOKE_LATENCY_MS` (default 3000) — limite acima do qual um check verde mas lento dispara alerta

### Estado do alerta
- Arquivo: `/tmp/fluxbot-smoke-state.json` (sobrevive a runs, perde-se em reboot — aceitável: primeiro run pós-reboot avalia OK e segue)
- Log: `/tmp/fluxbot-smoke.log` se cron rodando

---

## Última auditoria
- 2026-05-18 — Sprint 1 ✅, Sprint 2 ✅, A5 ✅, A3 deferido, A6 parcial. Ciclo de segurança encerrado, fase manutenção.
