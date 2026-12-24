export type Status = "FLAG" | "OK" | "WARN" | "N/A";

export interface HistoryEntry {
  month: string;
  units: number;
  is_average: boolean;
}

/** Bill as extracted (nullable) or as being edited by the user. */
export interface BillDraft {
  reference_no: string | null;
  consumer_name: string | null;
  address: string | null;
  tariff_category: string | null;
  billing_month: string | null;
  prev_reading_date: string | null;
  reading_date: string | null;
  prev_reading: number | null;
  present_reading: number | null;
  units_billed: number | null;
  amount_billed: number | null;
  snapshot_present: boolean | null;
  snapshot_reading: number | null;
  history: HistoryEntry[] | null;
  user_meter_reading?: number | null;
  field_confidence: Record<string, number>;
}

export type ExtractResponse =
  | {
      ok: true;
      demo_mode: boolean;
      bill: BillDraft;
      complete: boolean;
      missing_fields: string[];
      needs_confirmation: string[];
    }
  | { ok: false; demo_mode?: boolean; error: string };

export interface RuleResult {
  rule_id: string;
  title: string;
  status: Status;
  evidence: string;
  basis: string;
}

export interface Overcharge {
  estimated_overcharge: number | null;
  billed_energy_cost: number | null;
  fair_energy_cost: number | null;
  currency: string;
  is_illustrative: boolean;
  assumptions: string[];
}

export interface AuditResponse {
  bill: BillDraft;
  needs_confirmation: string[];
  results: RuleResult[];
  overcharge: Overcharge;
}

export interface ComplaintResponse {
  has_flags: boolean;
  flag_count: number;
  english: string | null;
  urdu: string | null;
  message?: string;
}
