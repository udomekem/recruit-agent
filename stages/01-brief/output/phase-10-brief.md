# Phase 10 Brief: Public demo mode

Approved by default 2026-11-21 (Mani's 2026-11-19 rule). Source: master-plan section 8
(phase 10 row), section 6 (legal review), section 10 (hosting).

## Goal
A stranger can try the whole agent safely from a LinkedIn link: pick a demo job and a
sample CV, play the recruiter, and play the candidate on the screening and booking calls.

## In scope (built)
- **A sandbox:** demo jobs (`jobs.demo`, `make demo-tenant`) and demo candidates
  (`candidates.demo`). Only synthetic sample CVs; no upload, no personal details typed.
- **`/try`:** choose a job and a sample. **`/try/{token}`:** follow the application,
  decide as the recruiter (shortlist or reject, then advance or reject), open the call
  and booking links, read the report, and see the rejection email draft. The page is
  signed and bound to one demo candidate.
- **Safety:**
  - no emails (the outbox cancels them for demo candidates) and no phone calls;
  - a daily model spend cap (`DEMO_DAILY_USD`);
  - rate limits (phase 9);
  - demo data erased after 24 hours (hourly retention).
- **Hosting plan and checklist** (`docs/deploy.md`): Railway API and worker, Postgres,
  Redis, an S3 compatible bucket, Vercel dashboard.

## Out of scope / for Mani
- **Deploying it:** accounts, domains and secrets (real-world).
- **OTP verified phone numbers** for strangers. The demo uses web and typed calls only.
- **Legal review** by an employment lawyer.

## Done criteria
- [x] Demo routes exist only when `DEMO_MODE` is on (test).
- [x] A visitor runs a sample through scoring, shortlist and the call invite. Nothing is
      emailed (test).
- [x] Tampered links and non demo jobs are refused (test).
- [x] The daily cap pauses new demos (test).
- [x] Demo data is erased after 24 hours (test).
- [ ] Deployed at a public URL (Mani: accounts).

## Open questions (defaults taken)

| # | Question | Default |
|---|----------|---------|
| Q1 | Can visitors upload their own CV? | No: sample CVs only, so no real personal data enters the demo |
| Q2 | Daily budget | $2 of model spend a day (about 400 demo applications) |
| Q3 | Hosting | Railway (backend) and Vercel (dashboard), per the setup answers |
