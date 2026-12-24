import os

from dotenv import load_dotenv
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

load_dotenv()

from pydantic import BaseModel, Field, field_validator  # noqa: E402

from app.complaint import build_complaint  # noqa: E402
from app.extract import extract_bill, is_demo_mode  # noqa: E402  (after load_dotenv)
from app.models import BillData  # noqa: E402
from app.privacy import mask_pii  # noqa: E402
from app.rules import estimate_overcharge, load_config, run_all_checks  # noqa: E402

MAX_UPLOAD_BYTES = 10 * 1024 * 1024

app = FastAPI(title="BillSahi API")

app.add_middleware(
    CORSMiddleware,
    # Comma-separated, e.g. add http://192.168.1.5:3000 to demo from a phone on the same Wi-Fi.
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    # FastAPI's default echoes the submitted values (name, address...). Return field names only.
    errors = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


def needs_confirmation(field_confidence: dict, missing: list[str] | None = None) -> list[str]:
    threshold = load_config()["extraction"]["min_field_confidence"]
    low = {f for f, c in (field_confidence or {}).items() if c is not None and c < threshold}
    return sorted(low | set(missing or []))


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "demo_mode": is_demo_mode()}


@app.post("/extract")
async def extract(file: UploadFile = File(...)):
    file_bytes = await file.read()  # in memory only, never written to disk
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        return JSONResponse(status_code=413, content={"ok": False, "error": "File too large (max 10 MB)."})

    result = extract_bill(file_bytes, file.content_type or "", file.filename)
    del file_bytes
    if not result.ok:
        return {"ok": False, "demo_mode": result.demo_mode, "error": result.error}

    return {
        "ok": True,
        "demo_mode": result.demo_mode,
        "bill": mask_pii(result.bill),
        "complete": result.complete,
        "missing_fields": result.missing_fields,
        "needs_confirmation": needs_confirmation(result.bill.get("field_confidence"), result.missing_fields),
    }


class ComplaintRequest(BaseModel):
    bill: BillData  # as returned by /extract or /audit (masked is fine)
    # Typed by the user; used only to build the letter text. Never stored or logged.
    reference_no: str = Field(max_length=40, pattern=r"^[0-9A-Za-z \-]+$")

    @field_validator("reference_no")
    @classmethod
    def enough_digits(cls, v: str) -> str:
        if sum(c.isdigit() for c in v) < 10:
            raise ValueError("Enter the full reference number from your bill")
        return v


@app.post("/complaint")
def complaint(req: ComplaintRequest):
    body = build_complaint(req.bill, req.reference_no)
    # Contains the unmasked reference number: tell browsers and proxies not to keep it.
    return JSONResponse(content=body, headers={"Cache-Control": "no-store"},
                        media_type="application/json; charset=utf-8")


@app.post("/audit")
def audit(bill: BillData):
    return {
        "bill": mask_pii(bill),
        "needs_confirmation": needs_confirmation(bill.field_confidence),
        "results": run_all_checks(bill),
        "overcharge": estimate_overcharge(bill),
    }
