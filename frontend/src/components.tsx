import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, type Gap, type Row } from "./api";

export function useFetch<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const reload = useCallback(() => {
    setLoading(true);
    api<T>(path).then((d) => { setData(d); setError(null); }).catch((e) => setError(e.message)).finally(() => setLoading(false));
  }, [path]);
  useEffect(reload, [reload]);
  return { data, error, loading, reload, setData };
}

export function PageHead({ title, sub, children }: { title: string; sub?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {sub && <p className="muted">{sub}</p>}
      </div>
      {children && <div className="head-actions">{children}</div>}
    </header>
  );
}

export function Bar({ value, tone = "accent" }: { value: number; tone?: "accent" | "warn" | "muted" }) {
  const v = Math.max(0, Math.min(1, value));
  return (
    <span className="bar" aria-label={`${Math.round(v * 100)}%`}>
      <span className={`bar-fill ${tone}`} style={{ width: `${v * 100}%` }} />
    </span>
  );
}

const CLS_SHORT: Record<string, string> = { "COMMON MINIMUM": "Common min", MID: "Mid", DISCRIMINATOR: "Discriminator" };

export function ClsBadge({ cls }: { cls: string }) {
  return <span className={`badge cls-${cls.split(" ")[0].toLowerCase()}`}>{CLS_SHORT[cls] ?? cls}</span>;
}

export function MatchPill({ m }: { m: number }) {
  const label = m >= 1 ? "Has" : m >= 0.5 ? "Partial" : "Missing";
  return <span className={`pill m${m >= 1 ? "1" : m >= 0.5 ? "h" : "0"}`}>{label}</span>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function ErrorBox({ msg }: { msg: string | null }) {
  return msg ? <div className="error">{msg}</div> : null;
}

export function GapLine({ g }: { g: Gap }) {
  return (
    <li className="gap-line">
      <div className="gap-top">
        <span className="gap-label">{g.label}</span>
        <ClsBadge cls={g.cls} />
        <MatchPill m={g.match} />
      </div>
      <div className="muted small">
        In {g.pct}% of the cluster · {g.closable ? "Closable" : "Not readily closable"}
        {g.close_hint ? ` — ${g.close_hint}` : ""}
      </div>
    </li>
  );
}

export function PostingDetail({ row, onClose }: { row: Row; onClose: () => void }) {
  const p = row.posting;
  return (
    <div className="drawer-wrap" onClick={onClose}>
      <aside className="drawer" onClick={(e) => e.stopPropagation()}>
        <button className="close" onClick={onClose} aria-label="Close">×</button>
        <p className="eyebrow">{p.company}</p>
        <h2>{p.title}</h2>
        <p className="muted">{p.location} · {p.remote_flag === "yes" ? "Remote" : p.remote_flag === "hybrid" ? "Hybrid" : p.remote_flag === "no" ? "On-site" : "Remote unstated"}</p>

        <OutcomeButtons postingId={p.id} fit={row.not_read ? null : row.rank_score} />

        <div className={`gate ${row.gate_pass ? "pass" : "fail"}`}>
          {row.gate_pass ? "Passes your gate" : "Fails your gate"}
          {!row.gate_pass && <ul>{row.gate_reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
        </div>

        <dl className="facts">
          <dt>Overall match</dt><dd>{row.not_read ? "Requirements not read yet" : <>{Math.round(row.rank_score * 100)}% <Bar value={row.rank_score} /> <span className="muted small">on {row.requirements_read} requirements read; few requirements pull the fit toward 50%; less 10 points per partly met minimum; a requirement shown only by a keyword counts half</span></>}</dd>
          <dt>Requirement match</dt><dd>{Math.round(row.weighted_score * 100)}%</dd>
          {row.market_fit && <><dt>Market fit</dt><dd>
            {row.market_fit.market ? `${row.market_fit.market} job (${row.market_fit.basis})` : `Market not read (${row.market_fit.basis})`}
            {row.market_fit.effective_months != null && <> · your effective {row.market_fit.market} months {row.market_fit.effective_months} (in {row.market_fit.parts.in}, covering it from elsewhere {row.market_fit.parts.scope}, at an employer headquartered there {row.market_fit.parts.hq})</>}
            {row.market_fit.reduction_pct ? <> · fit reduced {row.market_fit.reduction_pct}% (at most 15%; 7.5% for multi-region roles; gone at 36 effective months)</> : null}
            {row.market_fit.multi_bonus ? <> · +{row.market_fit.multi_bonus} points for multi-region scope</> : null}
            {row.market_fit.evidence.length > 0 && <ul className="small">{row.market_fit.evidence.slice(0, 3).map((e) => <li key={e}>{e}</li>)}</ul>}
          </dd></>}
          <dt>Cluster</dt><dd>{row.cluster}</dd>
          <dt>Level</dt><dd>{p.level_band}</dd>
          <dt>Pay</dt><dd>{p.pay_range || "Not stated"}</dd>
          <dt>Years required</dt><dd>{p.years_required ?? "Unstated"}</dd>
          <dt>Authorisation</dt><dd>{p.auth_text || "None stated"}</dd>
          <dt>Status</dt><dd>{p.status}{p.last_seen ? ` · last checked ${p.last_seen}` : ""}</dd>
        </dl>

        {row.opportunity && (
          <>
            <h3>Opportunity score <span className="muted small">(your base score re-weighted for this posting)</span></h3>
            <p><span className="num">{row.opportunity.score.toFixed(1)}</span> <span className="muted">· {Math.round(row.opportunity.position)}th percentile among role holders · {row.opportunity.delta_vs_base >= 0 ? "+" : ""}{row.opportunity.delta_vs_base.toFixed(1)} vs your base score</span></p>
            {row.opportunity.emphasised.length > 0 && <p className="muted small">This posting weights more heavily: {row.opportunity.emphasised.join(", ")}.</p>}
            {row.opportunity.thresholds.length > 0 && <ul className="gaps">{row.opportunity.thresholds.map((t) => <li key={t} className="gap-line"><span className="badge hard">Threshold</span> {t}</li>)}</ul>}
          </>
        )}

        <h3>Hard gaps <span className="muted small">(common-minimum tags you do not fully meet)</span></h3>
        {row.hard_gaps.length ? <ul className="gaps">{row.hard_gaps.map((g) => <GapLine key={g.tag} g={g} />)}</ul> : <p className="muted">None.</p>}

        <h3>Weighted gaps</h3>
        {row.gaps.length ? <ul className="gaps">{row.gaps.map((g) => <GapLine key={g.tag} g={g} />)}</ul> : <p className="muted">None.</p>}

        <a className="btn" href={p.url} target="_blank" rel="noreferrer">Open posting ↗</a>
        {p.verification && <p className="muted small verif">Verification: {p.verification}</p>}
      </aside>
    </div>
  );
}


const STAGE_LABEL: Record<string, string> = { saved: "Save", dismissed: "Not for me", applied: "Applied", interview: "Interview", offer: "Offer", rejected: "Rejected" };

/** What you did with this posting. Recorded with the fit shown at the time; it is the data that can validate the scoring. */
export function OutcomeButtons({ postingId, fit }: { postingId: number; fit: number | null }) {
  const [stage, setStage] = useState<string | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    api<{ outcomes: { posting_id: number; stage: string }[] }>("/api/matches/outcomes")
      .then((d) => setStage(d.outcomes.find((o) => o.posting_id === postingId)?.stage ?? null)).catch(() => undefined);
  }, [postingId]);
  const set = (s: string) => api("/api/matches/outcomes", { method: "POST", json: { posting_id: postingId, stage: s, fit } })
    .then(() => { setStage(s); setErr(""); }).catch((e) => setErr(String(e)));
  return (
    <div className="chips" style={{ margin: "8px 0" }} aria-label="What you did with this posting">
      {Object.entries(STAGE_LABEL).map(([k, label]) => (
        <button key={k} className={`btn small${stage === k ? " primary" : ""}`} aria-pressed={stage === k} onClick={() => set(k)}>{label}</button>
      ))}
      {err && <span className="error small">{err}</span>}
    </div>
  );
}

/** A schedule fixed in Korea time (UTC+9), shown in the viewer's own time zone (the browser's setting).
 *  weekday: 0 = Sunday … 6 = Saturday; omit for a daily time; hourly: only the minute past the hour is shown. */
export function scheduleTime(hourKst: number, minute: number, opts: { weekday?: number; hourly?: boolean } = {}): string {
  // 2026-01-04 is a Sunday; KST has no daylight saving time.
  const d = new Date(Date.UTC(2026, 0, 4 + (opts.weekday ?? 0), hourKst - 9, minute));
  try {
    if (opts.hourly) return `:${String(d.getMinutes()).padStart(2, "0")} past each hour (your time)`;
    const f = new Intl.DateTimeFormat(undefined, { ...(opts.weekday != null ? { weekday: "long" } : {}), hour: "2-digit", minute: "2-digit", timeZoneName: "short" });
    return f.format(d);
  } catch {
    return opts.hourly ? `:${String(minute).padStart(2, "0")} past each hour (Korea time)` : `${String(hourKst).padStart(2, "0")}:${String(minute).padStart(2, "0")} Korea time`;
  }
}
