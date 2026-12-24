# BillSahi

**Check your LESCO electricity bill against NEPRA rules, and get a ready-to-send complaint in English and Urdu.**

> ⚠️ **Tariff rates are illustrative.** Every rate and slab in `backend/config/tariff_2026.json` is a placeholder
> (`"source": "ILLUSTRATIVE - replace with NEPRA notification"`). Replace them from the current NEPRA tariff
> notification before showing real overcharge figures to anyone.

## The problem

Many LESCO consumers receive bills that break the distribution company's own rules. Common examples are a
billing period stretched past 30 days, which pushes usage into a higher slab and can cost protected status; months
of "average" bills instead of real readings; and bills with no meter photo. Most people can't spot these, don't
know which rule applies, and don't know how to write a complaint that gets taken seriously.

## How it works

1. **Upload** a photo or PDF of the bill. Alternatively, enter the six key readings by hand.
2. **AI reads the bill, and does nothing else.** Claude (`claude-haiku-5-5`) transcribes the fields into a strict
   schema, with a confidence score for each field.
3. **Confirm.** Low-confidence or missing fields are highlighted for the user to check or correct.
4. **Deterministic rule engine.** Plain Python rules (`backend/app/rules.py`) compare the bill with the
   NEPRA rules and estimate the overcharge. No AI is involved in any decision.
5. **Complaint.** A fixed template (no AI) produces a letter to LESCO customer services in English and Urdu,
   listing each possible violation with its evidence and rule, and noting that it can be escalated to NEPRA.

```
photo/PDF ─▶ /extract (AI reads) ─▶ user confirms ─▶ /audit (Python rules) ─▶ /complaint (template)
```

## Rules

| ID | Check | Result | Basis |
|----|-------|--------|-------|
| V1 | Present − previous reading = units billed | WARN if not | Arithmetic check (often an extraction or multiplier issue) |
| V2 | Reading dates are in order, plausible, not in the future | WARN if not | Date sanity check |
| R1 | Billing period longer than 30 days | FLAG if the extra days change the slab or category, otherwise WARN | Tariff terms: a billing month is 30 days or less |
| R2 | Units per 30 days are below a slab threshold, but units billed are above it | FLAG | Slab thresholds apply to a 30-day month |
| R3 | Protected or lifeline status lost because of the long period | FLAG | Residential tariff: lifeline ≤ 50 units, protected ≤ 200 units |
| R4 | Meter photo missing, or its reading differs from the bill | FLAG (WARN if detection confidence < 0.7) | CSM 6.1.3 |
| R5 | More than 2 consecutive average bills in the history | FLAG | CSM: a defective meter must be replaced |
| R6 | User's own meter reading is lower than the billed present reading (advance reading) | FLAG | CSM 6.1 |
| R7 | Units more than 1.5× the same month last year | WARN only | Heuristic, not a NEPRA rule |

`N/A` means a check could not run, for example R6 when the user gave no meter reading, or R2/R3 on a non-residential tariff.
All thresholds and rates are read from `backend/config/tariff_2026.json`; none are hardcoded.

The **estimated overcharge** compares the energy charge on the bill with a fair one: advance-read units removed,
and a long period priced at the 30-day rate and scaled to the actual number of days. Taxes, fuel adjustment and
fixed charges are excluded.

## Safeguards

- **Privacy.** Bills are processed in memory and never written to disk, a database or logs. Name, address and
  reference number are masked in every API response; the reference number keeps only its last 4 digits. Validation
  errors return field names, never the submitted values. The full reference number is typed by the user only for the
  complaint, used only in that letter, and sent with `Cache-Control: no-store`.
- **No accusations.** Findings are always worded as "possible violation of <rule>" with the evidence. The word
  "fraud" never appears, and tests enforce this in English and Urdu.
- **Bill validation.** The AI first decides whether the upload is clearly a LESCO electricity bill. If not,
  `/extract` rejects it and returns no extracted fields.
- **Low-confidence handling.** Fields with confidence below 0.7 are flagged for the user to confirm. A missed meter
  photo with low confidence becomes a WARN, never a false FLAG.
- **Manual fallback.** If extraction fails twice, or the user prefers, the bill can be entered by hand.
- **Demo mode.** With `DEMO_MODE=true`, no AI call is made and uploads are switched off. Three fake sample bills from
  `samples/demo/` are offered instead, so the demo works offline and without an API key.

## Setup (Windows)

You need **Python 3.11** and **Node.js 20+**. The commands below are for PowerShell.

### Backend

```powershell
cd backend
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload --port 8000
```

`.env` starts with `DEMO_MODE=true`, which needs no API key. For live bill reading, set `DEMO_MODE=false` and add
`ANTHROPIC_API_KEY=...`, or sign in with `ant auth login` instead. Check that it is running at http://localhost:8000/health.

If PowerShell blocks `Activate.ps1`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

### Frontend

In a second terminal:

```powershell
cd frontend
npm install
copy .env.example .env.local
npm run dev
```

Open http://localhost:3000. `NEXT_PUBLIC_API_URL` in `.env.local` points to the backend (default `http://localhost:8000`).

**Demo from a phone on the same Wi-Fi:** set `NEXT_PUBLIC_API_URL=http://<laptop-ip>:8000` in `frontend/.env.local`,
add `http://<laptop-ip>:3000` to `CORS_ORIGINS` in `backend/.env`, start the backend with
`uvicorn app.main:app --host 0.0.0.0 --port 8000` and the frontend with `npm run dev -- -H 0.0.0.0`.

## Tests

From the repo root, with the backend virtual environment active:

```powershell
pytest
```

The tests cover every rule (passing and failing cases), the overcharge estimate, masking, extraction with a mocked
API (including the retry, manual fallback and non-LESCO rejection), the demo bills end to end, and the complaint
text in both languages.

To check the frontend: `cd frontend; npm run lint; npm run build`.

## Project layout

```
backend/app/       main.py (API) · extract.py (AI reading) · rules.py · complaint.py · privacy.py · models.py
backend/config/    tariff_2026.json (illustrative rates and thresholds)
frontend/src/      Next.js app: Upload → Confirm → Result
samples/demo/      fake demo bills (real bills go in samples/real/, which is git-ignored)
tests/             pytest suite
```
