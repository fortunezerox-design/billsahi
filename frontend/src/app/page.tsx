"use client";

import { useEffect, useState } from "react";
import ConfirmStep from "@/components/ConfirmStep";
import { Card, ErrorBox, Spinner } from "@/components/ui";
import { getHealth } from "@/lib/api";
import ResultStep from "@/components/ResultStep";
import UploadStep, { type UploadDone } from "@/components/UploadStep";
import type { AuditResponse, BillDraft } from "@/lib/types";

type Step = "upload" | "confirm" | "result";
const STEPS: { id: Step; label: string }[] = [
  { id: "upload", label: "Upload" },
  { id: "confirm", label: "Confirm" },
  { id: "result", label: "Result" },
];

export default function Home() {
  const [step, setStep] = useState<Step>("upload");
  const [upload, setUpload] = useState<UploadDone | null>(null);
  const [draft, setDraft] = useState<BillDraft | null>(null);
  const [audit, setAudit] = useState<AuditResponse | null>(null);
  const [demoMode, setDemoMode] = useState<boolean | null>(null); // null = still checking
  const [serverError, setServerError] = useState<string | null>(null);

  useEffect(() => {
    getHealth()
      .then((h) => setDemoMode(h.demo_mode))
      .catch((e: Error) => {
        setDemoMode(false);
        setServerError(e.message);
      });
  }, []);

  function restart() {
    if (upload?.meterPhotoUrl) URL.revokeObjectURL(upload.meterPhotoUrl);
    setUpload(null);
    setDraft(null);
    setAudit(null);
    setStep("upload");
  }

  const current = STEPS.findIndex((s) => s.id === step);

  return (
    <div className="min-h-screen bg-[#F5F7FA]">
      <header className="bg-navy text-white">
        <div className="mx-auto max-w-md px-4 py-4">
          <h1 className="text-2xl font-extrabold">
            Bill<span className="text-brand">Sahi</span>
          </h1>
          <p className="text-sm text-white/70">Check your LESCO bill against NEPRA rules</p>
        </div>
      </header>

      <main className="mx-auto max-w-md space-y-4 px-4 py-5">
        <ol className="flex gap-2" aria-label="Progress">
          {STEPS.map((s, i) => (
            <li key={s.id} className="flex-1">
              <div className={`h-1.5 rounded-full ${i <= current ? "bg-brand" : "bg-navy/15"}`} />
              <p className={`mt-1 text-xs ${i === current ? "font-bold text-navy" : "text-navy/50"}`}>
                {i + 1}. {s.label}
              </p>
            </li>
          ))}
        </ol>

        {serverError && step === "upload" && <ErrorBox message={serverError} onClose={() => setServerError(null)} />}

        {step === "upload" && demoMode === null && (
          <Card>
            <p className="flex items-center gap-2 text-sm text-navy/70"><Spinner /> Connecting…</p>
          </Card>
        )}

        {step === "upload" && demoMode !== null && (
          <UploadStep
            demoMode={demoMode}
            onDone={(r) => {
              setUpload(r);
              setDraft(r.draft);
              setStep("confirm");
            }}
          />
        )}

        {step === "confirm" && upload && draft && (
          <ConfirmStep
            initial={draft}
            flagged={upload.extract ? upload.extract.needs_confirmation : []}
            demoMode={!!upload.extract?.demo_mode}
            meterPhotoUrl={upload.meterPhotoUrl}
            onBack={() => setStep("upload")}
            onDone={(d, a) => {
              setDraft(d);
              setAudit(a);
              setStep("result");
            }}
          />
        )}

        {step === "result" && draft && audit && (
          <ResultStep draft={draft} audit={audit} onRestart={restart} />
        )}

        <p className="flex items-center justify-center gap-1.5 pt-2 text-center text-xs text-teal">
          🔒 <span className="font-semibold">Your bill is not stored.</span>
        </p>
        <p className="text-center text-[11px] text-navy/40">
          Findings are possible violations based on the bill&apos;s own figures, not a final ruling.
        </p>
      </main>
    </div>
  );
}
