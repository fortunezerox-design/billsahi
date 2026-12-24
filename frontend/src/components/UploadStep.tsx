"use client";

import { useRef, useState, type DragEvent, type FormEvent } from "react";
import { Button, Card, ErrorBox } from "./ui";
import { extractBill, loadSample } from "@/lib/api";
import type { BillDraft, ExtractResponse } from "@/lib/types";

const ACCEPT = "image/jpeg,image/png,image/webp,application/pdf";

export interface UploadDone {
  extract: Extract<ExtractResponse, { ok: true }> | null; // null = manual entry
  draft: BillDraft;
  meterPhotoUrl: string | null;
}

export function emptyDraft(): BillDraft {
  return {
    reference_no: null, consumer_name: null, address: null, tariff_category: null,
    billing_month: null, prev_reading_date: null, reading_date: null, prev_reading: null,
    present_reading: null, units_billed: null, amount_billed: null, snapshot_present: null,
    snapshot_reading: null, history: null, user_meter_reading: null, field_confidence: {},
  };
}

const SAMPLES = [
  { name: "demo_long_period", label: "Sample: long billing period" },
  { name: "demo_average_billing", label: "Sample: repeated average billing" },
  { name: "demo_clean", label: "Sample: clean bill" },
];

export default function UploadStep({
  demoMode,
  onDone,
}: {
  demoMode: boolean;
  onDone: (r: UploadDone) => void;
}) {
  const [loadingSample, setLoadingSample] = useState<string | null>(null);
  const [bill, setBill] = useState<File | null>(null);
  const [meterPhotoUrl, setMeterPhotoUrl] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [manual, setManual] = useState(false);
  const cameraRef = useRef<HTMLInputElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const meterRef = useRef<HTMLInputElement>(null);

  function pick(f: File | undefined | null) {
    setError(null);
    if (!f) return;
    if (!ACCEPT.split(",").includes(f.type)) {
      setError("Please upload a JPG, PNG or PDF of your bill.");
      return;
    }
    if (f.size > 10 * 1024 * 1024) {
      setError("That file is larger than 10 MB. Try a smaller photo.");
      return;
    }
    setBill(f);
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    pick(e.dataTransfer.files?.[0]);
  }

  function finish(res: ExtractResponse) {
    if (!res.ok) {
      setError(`${res.error} You can also use "Enter manually" below.`);
      return;
    }
    onDone({
      extract: res,
      draft: { ...res.bill, user_meter_reading: res.bill.user_meter_reading ?? null },
      meterPhotoUrl,
    });
  }

  async function submit() {
    if (!bill) return;
    setLoading(true);
    setError(null);
    try {
      finish(await extractBill(bill));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  async function sample(name: string) {
    setLoadingSample(name);
    setError(null);
    try {
      finish(await loadSample(name));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoadingSample(null);
    }
  }

  const manualButton = (
    <Button variant="ghost" className="mt-2 w-full" onClick={() => setManual((m) => !m)}>
      {manual ? "Hide manual entry" : "Enter manually"}
    </Button>
  );

  if (demoMode) {
    return (
      <div className="space-y-4">
        <Card>
          <div className="rounded-xl bg-amber-100 p-3 text-sm text-amber-900">
            <b>Demo mode.</b> Pick a sample bill. Uploads are turned off, so no real bill is read.
          </div>
          <div className="mt-4 space-y-2">
            {SAMPLES.map((s) => (
              <Button
                key={s.name}
                variant="secondary"
                className="w-full"
                loading={loadingSample === s.name}
                disabled={loadingSample !== null}
                onClick={() => sample(s.name)}
              >
                {s.label}
              </Button>
            ))}
          </div>
          {error && <div className="mt-4"><ErrorBox message={error} onClose={() => setError(null)} /></div>}
          {manualButton}
        </Card>
        {manual && <ManualForm onSubmit={(draft) => onDone({ extract: null, draft, meterPhotoUrl: null })} />}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <Card>
        <h2 className="text-lg font-bold text-navy">Upload your LESCO bill</h2>
        <p className="mt-1 text-sm text-navy/70">A clear photo of the full bill, or the PDF.</p>

        <div
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={`mt-4 rounded-xl border-2 border-dashed p-6 text-center transition ${
            dragging ? "border-brand bg-brand/5" : "border-navy/20"
          }`}
        >
          {bill ? (
            <p className="text-sm font-medium text-navy break-all">📄 {bill.name}</p>
          ) : (
            <p className="text-sm text-navy/60">Drag and drop the bill here</p>
          )}
          <div className="mt-4 grid grid-cols-2 gap-2">
            <Button variant="secondary" onClick={() => cameraRef.current?.click()}>📷 Take photo</Button>
            <Button variant="ghost" onClick={() => fileRef.current?.click()}>Choose file</Button>
          </div>
          <input ref={cameraRef} type="file" accept="image/*" capture="environment" hidden
            onChange={(e) => pick(e.target.files?.[0])} />
          <input ref={fileRef} type="file" accept={ACCEPT} hidden onChange={(e) => pick(e.target.files?.[0])} />
        </div>

        <div className="mt-4 rounded-xl bg-navy/5 p-3">
          <p className="text-sm font-semibold text-navy">Optional: photo of your meter now</p>
          <p className="text-xs text-navy/60">
            Helps check for an advance (inflated) reading. This photo stays on your phone; you type the reading on the next screen.
          </p>
          <div className="mt-2 flex items-center gap-3">
            <Button variant="ghost" className="text-xs" onClick={() => meterRef.current?.click()}>
              {meterPhotoUrl ? "Change meter photo" : "Add meter photo"}
            </Button>
            {meterPhotoUrl && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={meterPhotoUrl} alt="Your meter" className="h-12 w-12 rounded-lg object-cover" />
            )}
          </div>
          <input ref={meterRef} type="file" accept="image/*" capture="environment" hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) setMeterPhotoUrl(URL.createObjectURL(f));
            }} />
        </div>

        {error && <div className="mt-4"><ErrorBox message={error} onClose={() => setError(null)} /></div>}

        <Button className="mt-4 w-full" disabled={!bill} loading={loading} onClick={submit}>
          {loading ? "Reading your bill…" : "Check my bill"}
        </Button>
        {manualButton}
      </Card>

      {manual && <ManualForm onSubmit={(draft) => onDone({ extract: null, draft, meterPhotoUrl })} />}
    </div>
  );
}

const MANUAL_FIELDS = [
  { key: "billing_month", label: "Billing month", type: "month" },
  { key: "prev_reading_date", label: "Previous reading date", type: "date" },
  { key: "reading_date", label: "Reading date", type: "date" },
  { key: "prev_reading", label: "Previous reading", type: "number" },
  { key: "present_reading", label: "Present reading", type: "number" },
  { key: "units_billed", label: "Units billed", type: "number" },
] as const;

function ManualForm({ onSubmit }: { onSubmit: (d: BillDraft) => void }) {
  const [values, setValues] = useState<Record<string, string>>({});

  function submit(e: FormEvent) {
    e.preventDefault();
    const d = emptyDraft();
    const conf: Record<string, number> = {};
    for (const f of MANUAL_FIELDS) {
      const v = values[f.key];
      (d as unknown as Record<string, unknown>)[f.key] = f.type === "number" ? Number(v) : v;
      conf[f.key] = 1;
    }
    d.field_confidence = conf;
    onSubmit(d);
  }

  return (
    <Card>
      <form onSubmit={submit} className="space-y-3">
        <h2 className="text-lg font-bold text-navy">Enter bill details</h2>
        {MANUAL_FIELDS.map((f) => (
          <label key={f.key} className="block">
            <span className="text-sm font-medium text-navy">{f.label}</span>
            <input
              required
              type={f.type}
              inputMode={f.type === "number" ? "numeric" : undefined}
              min={f.type === "number" ? 0 : undefined}
              value={values[f.key] ?? ""}
              onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
              className="mt-1 w-full rounded-lg border border-navy/20 px-3 py-2 text-navy focus:border-brand focus:outline-none"
            />
          </label>
        ))}
        <Button type="submit" className="w-full">Continue</Button>
      </form>
    </Card>
  );
}
