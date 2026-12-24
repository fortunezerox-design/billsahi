import type { AuditResponse, BillDraft, ComplaintResponse, ExtractResponse } from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, cache: "no-store" });
  } catch {
    throw new ApiError(`Can't reach the BillSahi server at ${API_URL}. Check your connection and that the backend is running.`);
  }
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON error page */
  }
  if (!res.ok) {
    const detail = (body as { detail?: unknown; error?: string } | null)?.detail;
    if (Array.isArray(detail)) {
      throw new ApiError(detail.map((d: { field?: string; message?: string }) => `${d.field || "input"}: ${d.message}`).join("; "));
    }
    throw new ApiError((body as { error?: string } | null)?.error || (typeof detail === "string" ? detail : `Server error (${res.status}). Please try again.`));
  }
  return body as T;
}

export function getHealth(): Promise<{ status: string; demo_mode: boolean }> {
  return request("/health", { method: "GET" });
}

/** Demo mode: the backend picks the sample whose file name matches. */
export function loadSample(name: string): Promise<ExtractResponse> {
  return extractBill(new File(["sample"], `${name}.jpg`, { type: "image/jpeg" }));
}

export function extractBill(file: File): Promise<ExtractResponse> {
  const form = new FormData();
  form.append("file", file);
  return request<ExtractResponse>("/extract", { method: "POST", body: form });
}

const json = (data: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
});

/** Draft -> BillData payload. Caller must ensure required fields are filled. */
export function toBillData(d: BillDraft) {
  return {
    ...d,
    reference_no: d.reference_no ?? "",
    consumer_name: d.consumer_name ?? "",
    address: d.address ?? "",
    history: d.history ?? [],
    user_meter_reading: d.user_meter_reading ?? null,
  };
}

export function auditBill(d: BillDraft): Promise<AuditResponse> {
  return request<AuditResponse>("/audit", json(toBillData(d)));
}

/** referenceNo is typed by the user and sent only to build the letter. */
export function makeComplaint(d: BillDraft, referenceNo: string): Promise<ComplaintResponse> {
  return request<ComplaintResponse>("/complaint", json({ bill: toBillData(d), reference_no: referenceNo }));
}
