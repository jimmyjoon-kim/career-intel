import type { Ledger, LedgerItem, Progress, TopTierProfile } from "./api";

const pctS = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(100 * x)}%`);
const BASIS = (t: TopTierProfile) => `n = ${t.n} of ${t.of} holders${t.source ? ` · ${t.source}` : ""}${t.as_of ? ` · collected ${t.as_of}` : ""}`;

function Dist({ rows, you }: { rows: { label: string; count: number; share: number }[]; you: string | null }) {
  return (
    <div>
      {rows.map((r) => (
        <div key={r.label} className="fac" style={{ cursor: "inherit" }}>
          <span>{r.label}{you === r.label ? " · you" : ""}</span>
          <span className="track"><span className="fill" style={{ width: `${100 * r.share}%`, background: you === r.label ? "var(--accent-strong)" : "var(--holder)" }} /></span>
          <span className="gapv">{r.count} · {pctS(r.share)}</span>
        </div>
      ))}
      {you && !rows.some((r) => r.label === you) && <div className="small muted">You: {you} (none of the top tier)</div>}
    </div>
  );
}

// Who the top tier is and what they had when they were hired. Leads the Scorecard.
export function TopTierHero({ t, family }: { t: TopTierProfile | null | undefined; family: string }) {
  if (!t) return null;
  if (!t.n) {
    return (
      <section className="tile">
        <span className="kick acc">Top tier of {family} role holders</span>
        <h2 style={{ margin: "4px 0 6px" }}>No top tier yet</h2>
        <p className="small" style={{ margin: "4px 0" }}>{t.empty_reason}</p>
        <p className="small muted" style={{ margin: 0 }}>Peer group: {t.of} holders{t.source ? ` · ${t.source}` : ""}.</p>
      </section>
    );
  }
  const p = t.path;
  return (
    <section className="tile">
      <span className="kick acc">Top tier of {family} role holders{t.provisional ? " · provisional (fewer than 20 holders in the group)" : ""}</span>
      <h2 style={{ margin: "4px 0 4px" }}>Who they are</h2>
      <p className="small" style={{ margin: "2px 0" }}>
        <b>{t.n}</b> {t.basis} · {t.employers} employer{t.employers === 1 ? "" : "s"}
        {t.hired_range ? ` · hired ${t.hired_range[0]} to ${t.hired_range[1]} (hire month known for ${t.hired_known} of ${t.n})` : " · hire months not recorded for these holders"}
      </p>
      <p className="small muted" style={{ margin: "2px 0 10px" }}>{t.definition} {t.basis_note} Source: {BASIS(t)}.</p>
      {!t.consistent && <p className="small bad">The top tier here and in the score differ in size; numbers below describe the holders listed here.</p>}

      <h3 style={{ marginBottom: 4 }}>What they had when they were hired</h3>
      <div className="grid2">
        {(t.before_hire ?? []).map((b) => (
          <div key={b.key}>
            <b className="small">{b.label}</b> <span className="small muted">(n = {b.n})</span>
            <Dist rows={b.rows} you={b.you} />
          </div>
        ))}
      </div>
      <div className="grid2" style={{ marginTop: 8 }}>
        {(t.numbers ?? []).map((x) => (
          <div key={x.key} className="small">
            <b>{x.label}</b> <span className="muted">(n = {x.n})</span><br />
            Median {x.median ?? "—"}{x.p25 != null ? ` (middle half ${x.p25}–${x.p75})` : ""}{x.share_any != null ? ` · ${pctS(x.share_any)} have at least one` : ""}
            {" "}· you {x.you ?? "not read"}
          </div>
        ))}
      </div>

      {p && (
        <>
          <h3 style={{ marginBottom: 4 }}>Path before the hire</h3>
          {p.n === 0 ? <p className="small muted">Role sequences are not recorded for these holders yet (kept for holders collected from 2026-11-02).</p> : (
            <div className="grid2">
              <div className="small">
                <b>Most common sequences of title bands</b> <span className="muted">(roles of 12+ months, oldest first; n = {p.n})</span>
                <ol style={{ margin: "4px 0", paddingLeft: 18 }}>
                  {p.sequences.map((s, i) => <li key={i}>{s.steps.join(" → ")} <span className="muted">· {s.count} of {p.n}</span></li>)}
                </ol>
                <div className="muted">Yours: {p.you.steps.length ? p.you.steps.join(" → ") : "no role of 12+ months with a level read"}</div>
              </div>
              <div className="small">
                <b>Years at each band</b> <span className="muted">(median among holders who held it; n = {p.n})</span>
                <ul style={{ margin: "4px 0", paddingLeft: 18 }}>
                  {p.years_at_band.map((b) => <li key={b.band}>{b.band}: {b.median_years ?? "—"} yrs · held by {b.held_by} of {p.n}</li>)}
                </ul>
                {p.years_at_major && <div>Years at Tier 1 / 2 employers: median {p.years_at_major.median ?? "—"} · {pctS(p.years_at_major.share_any)} have any · you {p.you.years_at_major ?? "—"}</div>}
                {p.last_role_function.length > 0 && <div style={{ marginTop: 4 }}>Function of the last role before the hire: {p.last_role_function.map((f) => `${f.label} ${f.count} of ${p.n}`).join(" · ")}</div>}
              </div>
            </div>
          )}
          {p.note && <p className="small muted" style={{ margin: "4px 0 0" }}>{p.note}</p>}
        </>
      )}

      {(t.signals ?? []).length > 0 && (
        <>
          <h3 style={{ marginBottom: 4 }}>Distinguishing signals</h3>
          <p className="small muted" style={{ margin: "0 0 4px" }}>Shown by 60%+ of the top tier and 20+ points more often than the other holders (n = {t.n} vs {t.of - t.n}). A description, not a cause.</p>
          <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
            {(t.signals ?? []).map((s) => <li key={s.tag}>{s.label}: {pctS(s.top_share)} of the top tier vs {pctS(s.rest_share)} of the rest · you: {s.you >= 1 ? "yes" : s.you > 0 ? "yes, over 8 years ago (counts half)" : "not shown"}</li>)}
          </ul>
        </>
      )}
    </section>
  );
}

const ROUTE_TONE: Record<string, string> = { effort: "good", hire: "warn", promotion: "warn", time: "" };
const fmtV = (v: number | null) => (v == null ? "not read" : Number.isInteger(v) ? String(v) : v.toFixed(2));

function LedgerRow({ it, hasTarget }: { it: LedgerItem; hasTarget: boolean }) {
  return (
    <div className="plan-row">
      <div>
        <b>{it.label}</b> <span className={`chip-d ${it.kind === "factor" ? (it.class === "structural" ? "warn" : "acc") : ""}`}>{it.kind === "factor" ? it.class : it.kind}</span>
        {it.points != null && <span className="small muted"> · {it.points} score points</span>}
        <div className="small" style={{ color: "var(--ink-2)", marginTop: 4 }}>{it.evidence.text}{it.evidence.value != null ? ` · ${it.evidence.reference} median ${fmtV(it.evidence.value)}` : ""}</div>
        <div className="small muted">You: {it.kind === "factor" ? `${fmtV(it.you.value)} · ` : ""}{it.you.evidence}</div>
      </div>
      <div className="small">
        <span className={`chip-d ${ROUTE_TONE[it.route] ?? ""}`}>{it.route_text}</span>
        <div className="muted" style={{ marginTop: 4 }}>Rule ({it.months_basis}): {it.months_rule}.</div>
      </div>
      <div className="small" style={{ textAlign: "right" }}>
        <div>{it.months == null ? "No time rule" : it.months <= 1 ? "Under a month if the work exists" : `${it.months} months`}{it.months_basis === "judgment" && it.months != null ? " (judgment)" : ""}</div>
        {hasTarget && <div style={{ fontWeight: 600, color: it.by_target === true ? "var(--good)" : it.by_target === false ? "var(--bad)" : undefined }}>
          {it.by_target === true ? "Fits your target date" : it.by_target === false ? "Not by your target date" : "No time rule to check"}</div>}
        {it.by_target_note && <div className="muted">{it.by_target_note}</div>}
        {it.score_effect != null && <div style={{ color: "var(--accent)" }}>Score +{it.score_effect} if closed</div>}
      </div>
    </div>
  );
}

// Each gap against the top tier: evidence, your value, months by rule, who can close it, and your target date.
export function GapLedger({ l }: { l: Ledger | undefined }) {
  if (!l) return null;
  const hasTarget = l.months_left != null;
  const groups: [string, LedgerItem[]][] = [
    ["Closable by your own effort", l.items.filter((i) => i.route === "effort")],
    ["Depends on being hired, promoted, or time", l.items.filter((i) => i.route !== "effort")],
  ];
  return (
    <section className="tile">
      <div className="tile-head">
        <span className="tile-title">Your gaps to the {l.reference} · {l.items.length}</span>
        <span className="small muted">{hasTarget ? `${l.months_left} months to your target date (${l.target_date})` : "Set a target date on Profile to see what fits it"}</span>
      </div>
      {l.items.length === 0 ? <p className="small muted">No gap: you are level with or ahead of the {l.reference} on every factor that counts.</p> :
        groups.filter(([, xs]) => xs.length).map(([h, xs]) => (
          <div key={h} style={{ marginBottom: 12 }}>
            <h3 style={{ color: "var(--muted)" }}>{h} · {xs.length}</h3>
            <div className="plan-list">{xs.map((it) => <LedgerRow key={`${it.kind}-${it.factor ?? it.tag}`} it={it} hasTarget={hasTarget} />)}</div>
          </div>
        ))}
      <details><summary className="small muted">How the ledger is built</summary><ul className="small muted">{l.method.map((m) => <li key={m}>{m}</li>)}</ul></details>
    </section>
  );
}

const day = (s: string | null) => (s ? s.slice(0, 10) : "—");

// Score history per role family; only snapshots of the same model version are compared.
export function ProgressPanel({ p, family }: { p: Progress | undefined; family: string }) {
  if (!p) return null;
  const fams = [...p.families].sort((a, b) => (a.family === family ? -1 : b.family === family ? 1 : 0));
  return (
    <section className="tile">
      <span className="tile-title">Progress over time</span>
      {fams.length === 0 ? <p className="small muted">No snapshots yet. One is stored each time you rescore (Profile → Refresh) and on the weekly run.</p> : (
        <div className="grid2" style={{ marginTop: 6 }}>
          {fams.map((f) => (
            <div key={f.family} className="prop">
              <b>{f.family}</b> <span className="small muted">· model {f.model_version} · {f.points.length} snapshot{f.points.length === 1 ? "" : "s"}</span>
              <div className="small">Latest {f.latest.score} ({day(f.latest.at)}){f.previous ? ` · previous ${f.previous.score} (${day(f.previous.at)}) · change ${f.change! >= 0 ? "+" : ""}${f.change}` : ""}</div>
              {f.factors.filter((x) => x.change).length > 0 && (
                <ul className="small" style={{ margin: "4px 0", paddingLeft: 18 }}>
                  {f.factors.filter((x) => x.change).map((x) => <li key={x.factor}>{x.label ?? x.factor}: percentile {x.before} → {x.after} ({x.change! > 0 ? "+" : ""}{x.change})</li>)}
                </ul>
              )}
              {f.note && <div className="small muted">{f.note}</div>}
            </div>
          ))}
        </div>
      )}
      <p className="small muted" style={{ marginBottom: 0 }}>{p.method}</p>
    </section>
  );
}
