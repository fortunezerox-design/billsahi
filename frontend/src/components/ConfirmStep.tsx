"use client";

import { useMemo, useState } from "react";
import { Button, Card, ErrorBox } from "./ui";
import { auditBill } from "@/lib/api";
import type { AuditResponse, BillDraft } from "@/lib/types";

type FieldType = "text" | "month" | "date" | "number" | "yesno";

const FIELDS: { key: keyof BillDraft; label: string; type: FieldType; required: boolean; hint?: string }[] = [
  { key: "tariff_category", label: "Tariff", type: "text", required: true, hint: "e.g. A-1(a) for homes" },
  { key: "billing_month", label: "Billing month", type: "month", required: true },
  { key: "prev_reading_date", label: "Previous reading date", type: "date", required: true },
  { key: "reading_date", label: "Reading date", type: "date", required: true },
  { key: "prev_reading", label: "Previous reading", type: "number", required: true },
  { key: "present_reading", label: "Present reading", type: "number", required: true },
  { key: "units_billed", label: "Units billed", type: "number", required: true },
  { key: "amount_billed", label: "Amount billed (Rs)", type: "number", required: true },
  { key: "snapshot_present", label: "Meter photo printed on bill?", type: "yesno", required: true },
  { key: "snapshot_reading", label: "Reading shown in that photo", type: "number", required: false },
];

export default function ConfirmStep({
  initial,
  flagged,
  demoMode,
  meterPhotoUrl,
  onBack,
  onDone,
}: {
  initial: BillDraft;
  flagged: string[];
  demoMode: boolean;
  meterPhotoUrl: string | null;
  onBack: () => void;
  onDone: (draft: BillDraft, audit: AuditResponse) => void;
}) {
  const [draft, setDraft] = useState<BillDraft>(initial);
  const [confirmed, setConfirmed] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const needsCheck = useMemo(() => {
    // Only fields shown here (name/address/reference are masked and not editable).
    const s = new Set(flagged.filter((k) => FIELDS.some((f) => f.key === k)));
    for (const f of FIELDS) if (f.required && draft[f.key] == null) s.add(f.key);
    confirmed.forEach((k) => s.delete(k));
    if (draft.snapshot_present === false) s.delete("snapshot_reading"); // no photo, nothing to read
    return s;
  }, [flagged, draft, confirmed]);

  function confirm(key: string) {
    setConfirmed((c) => new Set(c).add(key));
    setDraft((d) => ({ ...d, field_confidence: { ...d.field_confidence, [key]: 1 } }));
  }

  function set(key: keyof BillDraft, raw: string, type: FieldType) {
    let value: unknown = raw;
    if (type === "number") value = raw === "" ? null : Number(raw);
    if (type === "yesno") value = raw === "" ? null : raw === "yes";
    if ((type === "text" || type === "month" || type === "date") && raw === "") value = null;
    setDraft((d) => ({
      ...d,
      [key]: value,
      // No meter photo on the bill means there is no photo reading either.
      ...(key === "snapshot_present" && value === false ? { snapshot_reading: null } : {}),
      field_confidence: { ...d.field_confidence, [key]: 1 },
    }));
    if (value != null) setConfirmed((c) => new Set(c).add(key));
  }

  const missing = FIELDS.filter((f) => f.required && draft[f.key] == null);
  const history = draft.history ?? [];
  const averages = history.filter((h) => h.is_average).length;

  async function submit() {
    if (missing.length) {
      setError(`Please fill in: ${missing.map((f) => f.label).join(", ")}.`);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      onDone(draft, await auditBill(draft));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      {demoMode && (
        <div className="rounded-xl bg-amber-100 p-3 text-sm text-amber-900">
          <b>Demo mode:</b> these are sample bill values, not read from your upload.
        </div>
      )}
      <Card>
        <h2 className="text-lg font-bold text-navy">Check the details</h2>
        <p className="mt-1 text-sm text-navy/70">
          {needsCheck.size
            ? `${needsCheck.size} field${needsCheck.size > 1 ? "s" : ""} highlighted in orange need your check.`
            : "Everything looks complete. Edit anything that is wrong."}
        </p>

        <div className="mt-4 space-y-3">
          {FIELDS.filter((f) => !(f.key === "snapshot_reading" && draft.snapshot_present === false)).map((f) => {
            const highlight = needsCheck.has(f.key);
            const v = draft[f.key];
            const value = f.type === "yesno" ? (v == null ? "" : v ? "yes" : "no") : v == null ? "" : String(v);
            return (
              <div key={f.key} className={`rounded-lg p-2 ${highlight ? "bg-brand/10 ring-2 ring-brand" : ""}`}>
                <label className="block">
                  <span className="flex items-center justify-between text-sm font-medium text-navy">
                    {f.label}
                    {highlight && <span className="text-xs font-semibold text-brand">Please check</span>}
                  </span>
                  {f.type === "yesno" ? (
                    <select
                      value={value}
                      onChange={(e) => set(f.key, e.target.value, f.type)}
                      className="mt-1 w-full rounded-lg border border-navy/20 bg-white px-3 py-2 text-navy focus:border-brand focus:outline-none"
                    >
                      <option value="">Select…</option>
                      <option value="yes">Yes</option>
                      <option value="no">No</option>
                    </select>
                  ) : (
                    <input
                      type={f.type}
                      inputMode={f.type === "number" ? "numeric" : undefined}
                      value={value}
                      onChange={(e) => set(f.key, e.target.value, f.type)}
                      className="mt-1 w-full rounded-lg border border-navy/20 px-3 py-2 text-navy focus:border-brand focus:outline-none"
                    />
                  )}
                </label>
                {f.hint && <p className="mt-1 text-xs text-navy/50">{f.hint}</p>}
                {highlight && v != null && (
                  <button onClick={() => confirm(f.key)} className="mt-1 text-xs font-semibold text-teal">
                    ✓ Looks right
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </Card>

      <Card>
        <h3 className="font-bold text-navy">Your meter reading now (optional)</h3>
        <p className="text-xs text-navy/60">Read it off your meter to check for an advance reading.</p>
        <div className="mt-2 flex items-center gap-3">
          {meterPhotoUrl && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={meterPhotoUrl} alt="Your meter" className="h-20 w-20 rounded-lg object-cover" />
          )}
          <input
            type="number"
            inputMode="numeric"
            placeholder="e.g. 4515"
            value={draft.user_meter_reading ?? ""}
            onChange={(e) =>
              setDraft((d) => ({ ...d, user_meter_reading: e.target.value === "" ? null : Number(e.target.value) }))
            }
            className="w-full rounded-lg border border-navy/20 px-3 py-2 text-navy focus:border-brand focus:outline-none"
          />
        </div>
      </Card>

      {history.length > 0 && (
        <p className="px-1 text-xs text-navy/60">
          Bill history: {history.length} months read{averages ? `, ${averages} marked as average` : ""}.
        </p>
      )}

      {error && <ErrorBox message={error} onClose={() => setError(null)} />}
      <div className="grid grid-cols-3 gap-2">
        <Button variant="ghost" onClick={onBack}>Back</Button>
        <Button className="col-span-2" loading={loading} onClick={submit}>
          {loading ? "Checking…" : "Run the checks"}
        </Button>
      </div>
    </div>
  );
}
