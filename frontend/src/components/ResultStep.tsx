"use client";

import { useState } from "react";
import { Badge, Button, Card, ErrorBox } from "./ui";
import { makeComplaint } from "@/lib/api";
import type { AuditResponse, BillDraft, ComplaintResponse } from "@/lib/types";

const rs = (n: number) => `Rs ${n.toLocaleString("en-PK", { maximumFractionDigits: 0 })}`;

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Fallback for non-HTTPS pages (e.g. testing on a phone over LAN).
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
}

function download(c: ComplaintResponse) {
  const text = `${c.english}\n\n----------------------------------------\n\n${c.urdu}`;
  // BOM so Notepad and phones open the Urdu correctly as UTF-8.
  const blob = new Blob(["\uFEFF" + text], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "billsahi-complaint.txt";
  a.click();
  URL.revokeObjectURL(url);
}

export default function ResultStep({
  draft,
  audit,
  onRestart,
}: {
  draft: BillDraft;
  audit: AuditResponse;
  onRestart: () => void;
}) {
  const flags = audit.results.filter((r) => r.status === "FLAG");
  const warns = audit.results.filter((r) => r.status === "WARN");
  const oc = audit.overcharge;

  const [ref, setRef] = useState("");
  const [complaint, setComplaint] = useState<ComplaintResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  async function generate() {
    setLoading(true);
    setError(null);
    try {
      setComplaint(await makeComplaint(draft, ref));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  async function copy(label: string, text: string | null) {
    if (!text) return;
    await copyText(text);
    setCopied(label);
    setTimeout(() => setCopied(null), 2000);
  }

  return (
    <div className="space-y-4">
      <Card className={flags.length ? "border-t-4 border-red-600" : "border-t-4 border-teal"}>
        <h2 className="text-xl font-bold text-navy">
          {flags.length
            ? `${flags.length} possible violation${flags.length > 1 ? "s" : ""} found`
            : "No violations found"}
        </h2>
        {warns.length > 0 && (
          <p className="mt-1 text-sm text-amber-700">{warns.length} item{warns.length > 1 ? "s" : ""} worth a look.</p>
        )}

        {oc.estimated_overcharge != null && oc.estimated_overcharge > 0 && (
          <div className="mt-4 rounded-xl bg-brand/10 p-4">
            <p className="text-sm text-navy/70">Estimated overcharge</p>
            <p className="text-3xl font-extrabold text-brand">{rs(oc.estimated_overcharge)}</p>
            <p className="mt-1 text-xs text-navy/60">
              Energy charge only, excluding taxes.
              {oc.is_illustrative && " Calculated with illustrative rates, so treat it as a rough guide."}
            </p>
          </div>
        )}

        <ul className="mt-4 divide-y divide-navy/10">
          {audit.results.map((r) => (
            <li key={r.rule_id} className="py-3">
              <div className="flex items-start gap-2">
                <Badge status={r.status} />
                <p className="font-semibold text-navy">{r.title}</p>
              </div>
              <p className="mt-1 text-sm text-navy/80">{r.evidence}</p>
              <p className="mt-0.5 text-xs text-navy/50">{r.basis}</p>
            </li>
          ))}
        </ul>
      </Card>

      {flags.length > 0 && (
        <Card>
          <h3 className="text-lg font-bold text-navy">Complaint to LESCO</h3>
          <p className="mt-1 text-sm text-navy/70">
            Type the full reference number from your bill. It is used only to write the letter and is not saved.
          </p>
          <input
            value={ref}
            onChange={(e) => {
              setRef(e.target.value);
              setComplaint(null);
            }}
            placeholder="e.g. 04 11234 5678901 U"
            autoComplete="off"
            className="mt-3 w-full rounded-lg border border-navy/20 px-3 py-2 tracking-wide text-navy focus:border-brand focus:outline-none"
          />
          {error && <div className="mt-3"><ErrorBox message={error} onClose={() => setError(null)} /></div>}

          {!complaint ? (
            <Button className="mt-3 w-full" disabled={ref.replace(/\D/g, "").length < 10} loading={loading} onClick={generate}>
              Create complaint
            </Button>
          ) : (
            <div className="mt-3 space-y-2">
              <div className="grid grid-cols-2 gap-2">
                <Button variant="secondary" onClick={() => copy("en", complaint.english)}>
                  {copied === "en" ? "Copied ✓" : "Copy complaint (English)"}
                </Button>
                <Button variant="secondary" onClick={() => copy("ur", complaint.urdu)}>
                  {copied === "ur" ? "Copied ✓" : "Copy complaint (Urdu)"}
                </Button>
              </div>
              <Button className="w-full" onClick={() => download(complaint)}>Download .txt</Button>
              <details className="rounded-lg bg-navy/5 p-3">
                <summary className="cursor-pointer text-sm font-semibold text-navy">Preview English</summary>
                <pre className="mt-2 whitespace-pre-wrap text-xs text-navy">{complaint.english}</pre>
              </details>
              <details className="rounded-lg bg-navy/5 p-3">
                <summary className="cursor-pointer text-sm font-semibold text-navy">اردو دیکھیں</summary>
                <pre dir="rtl" lang="ur" className="font-urdu mt-2 whitespace-pre-wrap text-sm leading-loose text-navy">
                  {complaint.urdu}
                </pre>
              </details>
            </div>
          )}
        </Card>
      )}

      <Button variant="ghost" className="w-full" onClick={onRestart}>Check another bill</Button>
    </div>
  );
}
