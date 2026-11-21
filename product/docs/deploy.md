# Deploying Recruit Agent (phase 10)

The app runs locally with `make up`. Putting the public demo online needs accounts that
only Mani can create, so this is the plan and the checklist, not something the repo does
on its own.

## Shape (the plan's default: Railway for the backend, Vercel for the dashboard)

| Piece | Where | Notes |
|-------|-------|-------|
| API (`uvicorn app.api.main:app`) | Railway service from `product/Dockerfile` | Public: `/apply`, `/call`, `/try`, `/vapi/llm/...`; everything else needs the recruiter token |
| Worker (`arq app.workers.worker.WorkerSettings`) | Railway service, same image | Crons: inbox poll, call sweep, retention (hourly), weekly re-grade (off unless switched on) |
| Postgres, Redis | Railway add-ons | Run `alembic upgrade head` on deploy (the API's start command already does) |
| CV files | S3 compatible bucket with server side encryption (Cloudflare R2 or AWS S3 Sydney) | `S3_ENDPOINT_URL`, `S3_BUCKET`, keys |
| Dashboard | Vercel (`product/dashboard`) | `API_URL` = the Railway API URL; `RECRUITER_TOKEN`, `DASHBOARD_PASSWORD`, `SESSION_SECRET` as Vercel secrets |

## Environment (production)

Set every value in `.env.example`, with these differences:
- `ENVIRONMENT=production` (refuses missing secrets, turns off the phase 0 test routes).
- `PUBLIC_BASE_URL=https://<api domain>`, which call links use.
- **Secrets:** generate fresh values for `RECRUITER_TOKEN`, `SESSION_SECRET`,
  `SCREEN_LINK_SECRET`, `VAPI_SERVER_SECRET` and `INBOX_TOKEN_KEY`. Run `make local-env`
  on a scratch copy and paste the values; never reuse local ones.
- **Demo mode:** `DEMO_MODE=true`, `DEMO_DAILY_USD` (the daily model budget for strangers),
  `DEMO_RETENTION_HOURS=24`.
- **Email:** `EMAIL_PROVIDER=resend` and `EMAIL_SENDING_ENABLED=true` only when a sending
  domain has SPF, DKIM and DMARC. Demo candidates are never emailed either way.
- **Phone:** keep `PHONE_CALLS_ENABLED=false` for the public demo. Strangers use web calls.
  Phone needs OTP verified numbers, which are not built.
- **Vapi:** set `VAPI_SERVER_URL` to the API URL and run `make vapi-setup` once against it.
  No tunnel is needed in production.

## Then
1. `make demo-tenant` against the production database (creates the three demo jobs).
2. Open `https://<api domain>/try` and run one demo end to end.
3. kie.ai spend cap on the account (a second guard behind `DEMO_DAILY_USD`).
4. Rotate any key that was ever pasted in chat (Anthropic, Langfuse).

## Before real recruiters (not the demo)
- Legal review by an Australian employment lawyer: the collection notice, AI
  disclosure and recording consent wording, rejection email rules, retention.
- Data location: keep Postgres, the CV bucket and Langfuse in Australia or Japan as
  decided.
- Google app verification for Gmail (restricted scope) and the Calendar API.
- Twilio Australian number (the regulatory bundle) if phone screening is wanted.
