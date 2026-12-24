# BillSahi

Hackathon project. **Code freeze: 2026-12-25 14:00.** Keep it simple and working; no gold-plating.

## Brief
BillSahi audits Pakistani LESCO electricity bills against NEPRA rules:
1. User uploads a bill photo/PDF.
2. AI (Claude) extracts the bill fields into a Pydantic model.
3. A deterministic Python rule engine flags violations.
4. The engine calculates the estimated overcharge.
5. A complaint is generated in English and Urdu.

## Hard rules
- **AI reads the bill, nothing else.** Every decision (violation, amount, verdict) comes from plain,
  deterministic Python rules that can be unit-tested. Never ask the model "is this bill wrong?".
- **Never say "fraud".** Phrase findings as `possible violation of <rule>`, always with the evidence
  (the extracted field values and the rule/threshold they were compared against).
- **Privacy:** bills are processed in memory and never written to disk, DB, or cache.
  Mask consumer name, address and reference number in all API outputs and logs.
- **No hardcoded tariffs.** Tariff slabs, rates, taxes and thresholds live in
  `backend/config/tariff_2026.json`. Code reads them from there; tests may use fixtures.

## Layout
- `backend/` — FastAPI + Pydantic, Python 3.11. Entry point: `backend/app/main.py`.
- `backend/config/tariff_2026.json` — tariff and rule parameters (source of truth).
- `frontend/` — Next.js + TypeScript + Tailwind.
- `tests/` — pytest tests for the backend (rule engine tests go here).
- `samples/` — synthetic/redacted sample bills only. Real bills go in `samples/real/` (git-ignored).

## Commands
- Backend: `cd backend && uvicorn app.main:app --reload --port 8000`
- Tests: `pytest` from repo root
- Frontend: `cd frontend && npm run dev`

## Secrets
`ANTHROPIC_API_KEY` goes in `backend/.env` (git-ignored). Copy from `backend/.env.example`.
