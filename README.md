# FluxBot (open-source version)

A WhatsApp bot that lets doctors ask, in plain language, how much they will
receive in their monthly payout (*repasse*) — and why. The doctor asks
“explain my payout”, “why did I receive less?” or “when will it be paid?”,
and the bot answers with the exact numbers for that competence month,
without inventing values.

This repository is a **sanitized open-source version** of a bot that runs in
production at a Brazilian trauma/orthopedics clinic. It is derived from the
production codebase at `main` commit `75ee3b7` (2026-10-20), with all
client-specific data, secrets and real people removed (see
[What was removed](#what-was-removed)).

## What it does

- **Deterministic payout math in code, never in the model.** The payout is
  computed in `db/calculo_repasse.py`:
  `gross = productivity / split_factor + surgery + consultation`,
  `tax = gross * tax_rate`, `net = gross - tax - apportionment - glosa`,
  reconciled to the cent. The LLM only classifies intent and writes the
  opening/closing of the reply.
- **Intent classification in 3 layers** (`bot/intent.py`): free regex first,
  then Claude Haiku (8s timeout), then a menu fallback. No database query
  happens before the doctor is identified.
- **Identity before answers.** A doctor authenticates with CRM + the last 4
  digits of their phone, with a 15-minute lockout after 3 wrong attempts.
  WhatsApp LIDs are resolved through the provider — a LID without a provider
  link never authenticates, and a name alone never authorizes a link.
- **Payout breakdowns:** per doctor and competence month (productivity,
  surgery, consultation, gross, tax, apportionment, glosa, net), glosa
  detail (reason, procedure, insurer, value), procedure lookup by code,
  rankings, top insurers/procedures, year-to-date totals and month-over-month
  comparison. Preliminary payouts are kept separate from final ones — the
  bot only ever shows final payouts.
- **Monthly broadcast** of payouts over WhatsApp, with a dry-run preview
  first (`db/enviar_repasses.py`, `db/preview_mensagens.py`).
- **Dashboard sync** to Supabase (`db/supabase_sync.py`), with a dry run,
  test-CRM exclusion and a target guard that blocks writes to the wrong
  clinic or to the demo database.
- **Privacy by design:** patient content is omitted from conversation logs
  for private intents (`bot/privacidade.py`); financial data is never sent
  to the model.

## Quick start (synthetic data only)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in your own keys — never commit .env
cp config/clinic.example.yaml config/clinic.yaml   # your clinic's rules

# Create the local database with fictional doctors and 24 months of
# synthetic payouts (seeded with random.seed(42), fully reproducible):
python3 db/seed_teste.py

# Run the tests:
python3 -m pytest tests/ -v

# Run the bot (needs Evolution API + Anthropic key in .env):
uvicorn bot.webhook:app --host 0.0.0.0 --port 8000
```

All seed data is fictional: doctors `ANA EXEMPLO`, `BRUNO TESTE` and
`CARLA DEMO` (CRMs `T001`, `999001`, `T003`, phones `5581999990001–3`) and
randomly generated patient names, procedures and values.

## Configuration

Per-clinic rules live in `config/clinic.yaml` (see
`config/clinic.example.yaml` and `db/clinic_config.py`):

| Setting | Example default | Meaning |
|---|---|---|
| `clinic_name` | Clínica Exemplo | Name shown to doctors |
| `split_factor` | 2.0 | Productivity split: 2.0 = 50% clinic / 50% doctor |
| `tax_rate` | 0.20 | Tax on the gross amount |
| `payment_offset_months` | 3 | Competence month + 3 = payment month |
| `clinic_id` | `00000000-…` | Clinic UUID in the dashboard database |

Environment variables (`CLINIC_NAME`, `SPLIT_FACTOR`, `TAX_RATE`,
`PAYMENT_OFFSET_MONTHS`, `CLINIC_ID`, or `CLINIC_CONFIG` pointing at a YAML
file) override the file. Other secrets live in `.env` — see `.env.example`.

## Architecture

```
Doctor (WhatsApp)
  → Evolution API (Docker, WhatsApp Web via Baileys — NOT official)
  → FastAPI webhook (bot/webhook.py)
  → identity check (CRM + last 4 digits / LID resolution)
  → intent classification (regex → Claude Haiku → menu)
  → bot/responder.py queries SQLite and formats the reply
  → Evolution sends the reply back
  → db/supabase_sync.py syncs payouts to the Supabase dashboard
```

> **Transport warning.** This bot uses Evolution API v2.3.7 in Baileys
> (WhatsApp Web) mode, which is **not an official WhatsApp integration**.
> WhatsApp may suspend the number without warning. The official
> WhatsApp Business Platform (Cloud API) is the safe path for a new
> clinic; it requires a verified business, approved templates and a
> transport layer that this codebase does not yet implement. Do not run
> this against a personal number or a production number without
> understanding that risk.

## Tests

`tests/` has 60+ files covering the payout calculation, intent regex,
webhook auth, LID identity, Supabase sync, monthly closing staging and
conversation flows. The CI workflow (`.github/workflows/tests.yml`) runs
`pytest tests/` on Python 3.12 with fake keys and no real integrations;
`test_bot_completo*.py` are excluded there (see `docs/testes-ci.md`).
The `gauntlet/` folder holds a promptfoo evaluation set for the intent
classifier (regex → Haiku cascade).

## What was removed

Compared with the production codebase, this version **does not contain**:

- `backups/*.db` — two 3.8 MB SQLite backups with real payout data.
- The client handoff file and the `docs/superpowers/`
  planning docs, which named the real clinic, its Supabase project, server
  IPs and a staff email.
- The legacy `powerbi/` folder (old loader scripts and a stray auth-test
  artifact).
- All real phone numbers, WhatsApp LIDs, server IPs, SharePoint host/site,
  Supabase project/clinic UUIDs and personal paths — replaced with
  `558199999000x` fictional numbers, `11111111-…` example UUIDs,
  `203.0.113.x` (TEST-NET-3) example IPs and `example.com` hosts.
- Real doctor names/phones in seeds and tests — replaced with fictional
  doctors (`ANA EXEMPLO`, `BRUNO TESTE`, `CARLA DEMO`, …). Patient names
  in the seed generator are a synthetic pool of common Brazilian names.
- The clinic's name in all user-facing strings, prompts and footers —
  replaced with the configurable `Clínica Exemplo`.

## What was changed (not just removed)

- `db/clinic_config.py` (new): per-clinic rules as configuration instead
  of hardcoded values; `db/calculo_repasse.py` now accepts an optional
  `ClinicConfig`.
- `db/constants.py`: the old constants remain only as example defaults.
- The old clinic-specific env var was renamed to the generic `CLINIC_ID`.
- The `alertar_rodrigo` alert helper was renamed `alertar_gestor`.
- `docs/RUNBOOK.md`: server IPs replaced with TEST-NET examples.

## Known limitations (not fixed here)

- **Production divergence:** production runs files from several branches
  plus a commit that is not on the remote (`156dd8c`); the `webhook.py`
  in production is not identical to this `main`. This repo is the `main`
  branch as of 2026-10-20 only — the draft PRs (#23–#32, incl. human
  pause/message grouping, monthly-closing validation, LID-link
  hardening and removal of private artifacts) are **not** included.
- **LID identity is not fully closed:** the draft PR that requires a
  provider LID link is not merged here; identity still relies on the
  CRM + last-4-digits challenge as the second factor.
- **No LLM cost budget:** there is no per-clinic/per-doctor token budget
  or cost ledger yet.
- **SQLite, single writer:** fine for one clinic/installation; move to
  Postgres when more than one instance writes.
- **No data-processing contract / LGPD data map** is included — a real
  clinic deployment needs one before handling real health data.

## License

MIT — see [LICENSE](LICENSE).
