export type User = { id: number; email: string; name: string; is_admin: boolean };

export type Gap = {
  tag: string; label: string; cls: string; pct: number; match: number;
  closable: boolean; close_hint: string; postings?: number; impact?: number; hard?: boolean;
};

export type Posting = {
  id: number; company: string; title: string; level_band: string; role_cluster: string;
  location: string; remote_flag: string; bay_area: boolean; pay_range: string; auth_text: string;
  no_sponsorship: boolean; scope: string; years_required: number | null; tags: string[]; url: string;
  posted: string; status: string; verification: string; last_seen: string;
};

export type Opportunity = {
  score: number; position: number; delta_vs_base: number; weights: Record<string, number>;
  emphasised: string[]; thresholds: string[];
};

export type Row = {
  posting: Posting; gate_pass: boolean; gate_reasons: string[]; cluster: string;
  weighted_score: number; rank_score: number; has_zero_hard_gap: boolean; not_read?: boolean; requirements_read?: number; hard_gaps: Gap[]; gaps: Gap[];
  opportunity: Opportunity | null;
  market_fit?: { market: string | null; basis: string; effective_months: number | null; parts: { in: number; scope: number; hq: number };
    evidence: string[]; multi_region: boolean; multi_months: number; change: number; reduction_pct?: number; multi_bonus?: number } | null;
};

export type Factor = {
  factor: string; label: string; weight: number; you_value: number | null; you_pct: number | null;
  holder_median_value: number | null; holder_median_pct: number | null; share_above_you: number | null;
  delta: number | null; coverage: number;
  top_value?: number | null; top_pct?: number | null; top_delta?: number | null; top_share_at_or_above_you?: number | null;
};
export type TopTier = {
  n: number; of?: number; basis?: string | null; provisional?: boolean; definition?: string;
  score_range?: [number, number] | null; you_rank_in_top?: number | null; entry_score: number | null; you: number; points_to_entry: number; gated: boolean; gate_note: string | null;
  scores: number[]; tier_mix: Record<string, number>;
  distinct_signals: { tag: string; label: string; top_share: number; rest_share: number; you: number }[];
  path: { factor: string; label: string; points: number; class: string; action: string; months: number | null; by_target: boolean | null }[];
};
export type GapV2 = Factor & { class: string; action: string; months_to_close: number | null; closable_by_target: boolean | null };
export type PlayerCard = {
  ovr: number | null; attrs: { code: string; label: string; value: number | null }[]; scarce: number | null; traits: string[];
  name: string; sub: string; position: string; alt_positions: string[]; index?: number; photo?: string | null;
};
export type Card = {
  cluster: string; n_reference: number; weights: Record<string, number>; base_score: number; position: number;
  position_ci95: [number | null, number | null];
  top_tier?: TopTier;
  holders: { scores: number[]; tier_share: Record<string, number>; median: number; p25: number; p75: number; hist: { edges: number[]; counts: number[] } };
  prevalence: Record<string, number>; tag_labels: Record<string, string>;
  factors: Factor[]; gaps: GapV2[]; differentiators: Factor[];
  pending_factors?: Record<string, { label: string; holders_with_data: number; needed: number; you: number | null }>;
  focus_areas: { tag: string; label: string; holder_share: number; your_weight: number; status: string; note: string }[];
  rare_strengths: { tag: string; label: string; holder_share: number }[];
  cards: { you: PlayerCard; top: PlayerCard[]; nearest: PlayerCard[]; legend: Record<string, string>; note: string };
  benchmark: {
    max: number; p90: number; p75: number; median: number; p25: number; min: number; ceiling_note: string;
    n_above: number; above_tiers: Record<string, number>;
    drivers: { label: string; avg_points: number | null; holders_ahead: number }[];
    whatifs: { change: string; factor: string; score: number; delta: number; position: number; closable: boolean }[];
  };
  peers: { company: string; title: string; score: number; similarity: number; ahead_on: string[]; you_lead_on: string[];
    components: Record<string, number>; values: Record<string, number | null> }[];
};
export type RoleRead = {
  title: string; company: string; start: string; end: string; months: number; level: number | null; counted: boolean; tier: number;
  key: string; families: string[]; auto: Record<string, { source: string; phrase: string }>; final: Record<string, number>;
  team_size: number | null; reviewed: boolean; recency_weight: number;
};
export type Scorecard = {
  ready: boolean; reason?: string; card?: Card;
  gap_plan?: { against: string; gap: string; kind: string; you: string | number | null; them: string | number | null;
    evidence: string; action: string; months: number | null; by_target: boolean | null; score_effect: number | null; factor: string | null }[]; reference?: { source: string; as_of: string }; months_left?: number | null;
  reading?: {
    source: string; format: string; years: number; level_max: string | null; level_names: Record<string, string>;
    recent_role: { title: string; company: string; start: string; end: string; months: number; level: number; level_cue: string | null; tier: number } | null;
    roles: RoleRead[]; evidence: { tag: string; weight: number; role: string; phrase: string; source: string; url: string }[];
    team_size_max: { size: number; role: string; source: string } | null;
    degrees: { text: string; level: number; end: string | null; in_progress: boolean; technical: boolean }[];
    education_by_target: number | null;
    journey: { role: string; event: string; date: string | null; status: string; note: string }[];
    ct_basis: string | null; ct_tier_only: number | null;
    ai_work: { role: string; weight: number; phrase: string }[]; ai_degrees: string[];
    tk_parts: Record<string, boolean>;
    achievements: { role: string; line: string; match: string }[]; tags: Record<string, number>;
  };
  notes?: string[];
};

export type TagMatch = { match: number; evidence: string; source: string };

export type Profile = {
  headline: string; cv_text: string; experience_text: string; target_date: string; has_photo: boolean; years_experience: number | null;
  tag_matches: Record<string, TagMatch>; min_level: string; locations: string[];
  remote_ok: boolean; needs_sponsorship: boolean; excluded_title_terms: string[]; updated_at: string | null;
  linkedin_url: string;
  linkedin_import: { status?: "requested" | "ready" | "applied"; source?: "link" | "pdf"; roles?: number; read_at?: string;
    requested_at?: string; experience_text?: string; education_text?: string;
    merge?: { matched: number; added: number; lines_added: number }; tags_added?: number };
  linkedin_chars: number;
  target_roles: string[]; target_industries: string[]; target_companies: string[];
  work_auth: Record<string, "authorized" | "needs_sponsorship">; exclude_country_scope: boolean; relocating: boolean; onboarded: boolean;
  peer_use_consent?: boolean;
};

export type Source = { n: number; title: string; type: string; url: string; similarity: number; excerpt: string };
export type AgentStep = { tool: string; input: Record<string, unknown> };
export type ProposedAction = {
  type: "search_new_postings"; add_locations: string[]; locations_now: string[]; needs_confirmation: boolean;
  endpoint: string; body: { add_locations: string[] };
};
export type Answer = { id?: number; proposed_actions?: ProposedAction[]; question?: string; answer: string; sources: Source[]; mode: string; created_at?: string; steps?: AgentStep[]; model?: string };

const TOKEN_KEY = "ci_token";

export function getToken(): string | null {
  try { return localStorage.getItem(TOKEN_KEY); } catch { return null; }
}
export function setToken(t: string | null) {
  try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY); } catch { /* storage unavailable */ }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

// Empty locally (same origin); set VITE_API_BASE to the public API address when the pages are hosted elsewhere (Netlify).
export const API_BASE = ((import.meta.env.VITE_API_BASE as string | undefined) ?? "").replace(/\/$/, "");

export async function api<T>(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers as Record<string, string>) };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let body = opts.body;
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.json);
  }
  const res = await fetch(API_BASE + path, { ...opts, headers, body });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d: { msg: string }) => d.msg).join("; ") : msg;
    } catch { /* not json */ }
    if (res.status === 401) setToken(null);
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

export function upload<T>(path: string, file: File, params: Record<string, string> = {}): Promise<T> {
  const fd = new FormData();
  fd.append("file", file);
  const qs = new URLSearchParams(params).toString();
  return api<T>(qs ? `${path}?${qs}` : path, { method: "POST", body: fd });
}

export const pct = (x: number) => `${Math.round(x * 100)}`;

// ---- Scorecard page (/api/scorecard/page): top tier first, gap ledger, progress ----
export type DistRow = { label: string; count: number; share: number };
export type TopTierProfile = {
  n: number; of: number; basis: string | null; definition?: string | null; provisional: boolean; source: string; as_of: string;
  consistent: boolean; empty_reason?: string;
  employers?: number; hired_range?: [string, string] | null; hired_known?: number; collected?: [string, string] | null;
  read_at_hire?: number; basis_note?: string;
  before_hire?: { key: string; label: string; n: number; rows: DistRow[]; you: string | null }[];
  numbers?: { key: string; label: string; n: number; median: number | null; p25?: number | null; p75?: number | null; share_any?: number | null; you: number | null }[];
  path?: { n: number; sequences: { steps: string[]; count: number }[];
    years_at_band: { band: string; held_by: number; share: number; median_years: number | null }[];
    years_at_major: { median: number | null; share_any: number } | null;
    last_role_function: { tag: string; label: string; count: number; share: number }[];
    you: { steps: string[]; years_at_major: number | null }; note: string | null };
  signals?: { tag: string; label: string; top_share: number; rest_share: number; you: number }[];
};
export type LedgerItem = {
  kind: "factor" | "signal" | "flag"; factor: string | null; tag?: string; label: string; class: string; points: number | null;
  evidence: { reference: string; n: number | null; value: number | null; share_at_or_above_you: number | null; text: string };
  you: { value: number | null; evidence: string };
  months: number | null; months_basis: "definition" | "judgment"; months_rule: string;
  route: "hire" | "promotion" | "time" | "effort"; route_text: string;
  by_target: boolean | null; by_target_note: string | null; score_effect: number | null;
};
export type Ledger = { reference: string; n: number | null; target_date: string | null; months_left: number | null; items: LedgerItem[]; method: string[] };
export type ProgressFamily = {
  family: string; model_version: string;
  points: { at: string | null; score: number; position: number; model_version: string }[];
  latest: { at: string | null; score: number }; previous: { at: string | null; score: number } | null; change: number | null;
  factors: { factor: string; label: string | null; before: number | null; after: number | null; change: number | null }[];
  note: string | null;
};
export type Progress = { families: ProgressFamily[]; method: string };
export type Page = Scorecard & {
  family: string; relocating: boolean; target_date: string | null; progress: Progress; no_peers?: boolean;
  top_tier?: TopTierProfile | null; ledger?: Ledger; focus?: unknown; score_label?: string;
  score_basis?: { n: number; source: string; as_of: string; model_version: string };
};
