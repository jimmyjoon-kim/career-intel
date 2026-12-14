import { Fragment, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import type { Card, Factor, Page, RoleRead, Row, Scorecard } from "../api";
import { Empty, ErrorBox, useFetch } from "../components";
import { CardCompare, CardSection } from "../PlayerCards";
import type { PlayerCard } from "../api";
import FocusPanel, { type Focus } from "../FocusPanel";
import { GapLedger, ProgressPanel, TopTierHero } from "../TopTier";
import RelocationPanel from "../RelocationPanel";
import IndustryPanel from "../IndustryPanel";
import { FamilyBar, ProvisionalView, useFamily } from "../RoleFamilies";

type Reading = NonNullable<Scorecard["reading"]>;
type Peer = Card["peers"][number];
type Detail =
  | { kind: "score" }
  | { kind: "position" }
  | { kind: "factor"; f: Factor }
  | { kind: "focus" }
  | { kind: "rare" }
  | { kind: "cell"; role: RoleRead; tag: string }
  | { kind: "role"; role: RoleRead }
  | { kind: "posting"; row: Row }
  | { kind: "holder"; peer: Peer }
  | { kind: "limits" }
  | { kind: "card"; card: PlayerCard };

const MATRIX_TAGS: [string, string][] = [
  ["func_partnerships", "Partner"], ["func_channel", "Channel"], ["func_bd", "BD"], ["func_sales_leadership", "Sales lead"],
  ["team_mgmt", "People"], ["team_large", "Team 20+"], ["pnl_ownership", "P&L"], ["domain_adtech", "Ad tech"],
  ["domain_mobile", "Mobile"], ["domain_ai", "AI"], ["domain_saas", "SaaS"],
];
const RADAR_ORDER = ["LV", "FN", "DM", "AI", "TK", "YOE", "UQ", "AC", "ED", "CT"];
const SHORT: Record<string, string> = { LV: "Level", FN: "Function", DM: "Domain", YOE: "Years", UQ: "Scarce exp.", AC: "Outcomes", ED: "Education", AI: "AI (current)", TK: "Technical", CT: "Tier & journey", PD: "Major-co hires", SCH: "School tier", FLD: "Degree field", US: "US experience", FT: "Function at major co" };
const FACTOR_TAGS: Record<string, string[]> = {
  FN: ["func_partnerships", "func_bd", "func_channel"],
  DM: ["domain_ai", "domain_adtech", "domain_mobile", "domain_saas"],
  UQ: ["skill_hyperscaler", "skill_govtech", "skill_consulting_firm_background", "skill_0to1_build", "domain_mobile"],
};
const BANDS = ["Manager / IC", "Director", "Head / Sr Director / GM", "VP", "SVP / MD", "C-level"];
const ord = (n: number) => { const r = Math.round(n); const s = r % 100 >= 11 && r % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][r % 10] ?? "th"; return `${r}${s}`; };

function fmtVal(k: string, v: number | null | undefined) {
  if (v == null) return "—";
  if (k === "LV") return BANDS[Math.round(v)] ?? String(v);
  if (k === "CT") return ["—", "Tier 3", "Tier 2", "Tier 1", "Tier 1 + journey"][Math.round(v)] ?? String(v);
  if (k === "YOE") return `${v} yrs`;
  if (k === "AC") return `${v} lines`;
  if (k === "ED") return ["—", "Bachelor's", "Master's / MBA", "Doctorate"][Math.round(v)] ?? String(v);
  if (k === "FN" || k === "DM" || k === "AI" || k === "TK") return `${Math.round(v * 100)}%`;
  return v.toFixed(2);
}


export default function ScorecardPage() {
  const [family, setFamily] = useFamily();
  // One request for the whole page: the server evaluates once (top tier, ledger, score, focus plan, progress).
  const { data, error, loading } = useFetch<Page>(`/api/scorecard/page?family=${encodeURIComponent(family)}`);
  const { data: rows } = useFetch<Row[]>("/api/postings");
  const [detail, setDetail] = useState<Detail | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setDetail(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const ranked = useMemo(() => (rows ?? []).filter((r) => r.gate_pass && r.opportunity)
    .sort((a, b) => (b.opportunity!.score - a.opportunity!.score)).slice(0, 5), [rows]);

  if (loading && !data) return <div className="muted">Loading…</div>;
  if (!data) return <ErrorBox msg={error} />;
  if (!data.ready || !data.card || !data.reading) {
    const noPeers = (data.reason ?? "").startsWith("No group of");
    return (
      <div className="sc">
        <h1 style={{ margin: "4px 0 8px" }}>Where you stand as {family}</h1>
        <FamilyBar value={family} onChange={setFamily} />
        {noPeers ? <>
          <section className="tile">
            <span className="kick acc">No peer group yet</span>
            <p className="small" style={{ margin: "4px 0" }}>There are not yet enough people who hold {family} roles to describe a top tier or measure your gaps against it. Peers are collected for every role you add; the top tier, your gap ledger and the score appear once 10 holders are in. Until then, the postings for this role show what employers ask for.</p>
          </section>
          <ProvisionalView key={family} fam={family} onRequest={() => undefined} /><IndustryPanel family={family} />
          {data.relocating && <RelocationPanel family={family} />}</>
          : <Empty>{data.reason} <Link to="/profile">Go to Profile</Link></Empty>}
        <ProgressPanel p={data.progress} family={family} />
      </div>
    );
  }
  const c = data.card, r = data.reading;
  const fac = (k: string) => c.factors.find((f) => f.factor === k)!;
  const gap = c.gaps[0];

  return (
    <div className="sc">
      <header className="tile-head" style={{ alignItems: "flex-end" }}>
        <div>
          <span className="kick" style={{ color: "var(--muted)" }}>{c.cluster} roles · {c.n_reference} role holders</span>
          <h1 style={{ margin: "4px 0 0" }}>The top tier, and your gaps to it</h1>
        </div>
        <button className="more-link" onClick={() => setDetail({ kind: "limits" })}>How this is measured ›</button>
      </header>

      <FamilyBar value={family} onChange={setFamily} />

      <TopTierHero t={data.top_tier} family={c.cluster} />

      <GapLedger l={data.ledger} />

      <ProgressPanel p={data.progress} family={c.cluster} />

      {c.top_tier && <TopTierPanel t={c.top_tier} c={c} />}

      <FocusPanel data={data.focus as Focus} scoreLabel={data.score_label} basis={data.score_basis} />

      <NotMeasured c={c} />

      <IndustryPanel family={family} />

      {data.relocating && <RelocationPanel family={family} />}

      <CardSection {...c.cards} onPick={(card) => setDetail({ kind: "card", card })} />

      <h2 style={{ margin: "18px 0 0", fontSize: 16 }}>Resemblance score (detail)</h2>
      <p className="small muted" style={{ margin: "2px 0 0" }}>{data.score_label}</p>
      <section className="sc-row3">
        <button className="tile hit" onClick={() => setDetail({ kind: "score" })} aria-label="Base score details">
          <Gauge score={c.base_score} median={c.holders.median} />
          <div className="small" style={{ textAlign: "center", color: "var(--ink-2)" }}>Holder median <b style={{ color: "var(--holder)" }}>{c.holders.median.toFixed(1)}</b> · tap for breakdown</div>
        </button>
        <button className="tile hit span2" onClick={() => setDetail({ kind: "position" })} aria-label="Position among holders details">
          <div className="tile-head">
            <span className="tile-title">You among {c.n_reference} role holders</span>
            <span className="big" style={{ color: "var(--accent)" }}>{ord(c.position)} <span className="small muted" style={{ fontWeight: 500 }}>range {Math.round(c.position_ci95[0] ?? 0)}–{Math.round(c.position_ci95[1] ?? 0)}</span></span>
          </div>
          <DotPlot scores={c.holders.scores} you={c.base_score} median={c.holders.median} />
        </button>
      </section>

      <Benchmark c={c} />

      <GapPlan items={data.gap_plan ?? []} monthsLeft={data.months_left ?? null} />

      <section className="sc-row2">
        <div className="tile">
          <div className="tile-title">{RADAR_ORDER.length} factors, you vs the top tier</div>
          <div className="small muted">Percentile within holders. Select a factor for its evidence.</div>
          <Radar factors={c.factors} />
          <div className="legend-dots" style={{ marginBottom: 8 }}><span><span className="sq" style={{ background: "var(--accent-strong)" }} />You</span><span><span className="sq" style={{ background: "var(--holder)" }} />{c.top_tier?.n ? "Top tier (hired into major employers)" : "Median holder"}</span></div>
          {RADAR_ORDER.map((k) => {
            const f = fac(k); const d = f.top_delta ?? f.delta ?? 0;
            return (
              <button key={k} className="fac" onClick={() => setDetail({ kind: "factor", f })}>
                <span>{SHORT[k]}</span>
                <span className="track"><span className="fill" style={{ width: `${f.you_pct ?? 0}%`, background: d > 0.5 ? "var(--bad)" : undefined }} /><span className="tick" style={{ left: `${f.top_pct ?? f.holder_median_pct ?? 0}%` }} /></span>
                <span className={`gapv ${d > 0.5 ? "bad" : d < -0.5 ? "good" : ""}`}>{d > 0 ? `+${d.toFixed(1)}` : d.toFixed(1).replace("-", "−")}</span>
              </button>
            );
          })}
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          {gap ? (
            <button className="tile hit" style={{ borderColor: "#3a2a2a" }} onClick={() => setDetail({ kind: "factor", f: fac(gap.factor) })}>
              <div className="tile-head" style={{ marginBottom: 12 }}>
                <span><span className="kick bad">Gap · {gap.class}</span><span style={{ fontSize: 18, fontWeight: 700 }}>{gap.label}</span></span>
                <span className="big" style={{ color: "var(--bad)" }}>{ord(gap.you_pct ?? 0)}</span>
              </div>
              {gap.factor === "CT" && Object.entries(c.holders.tier_share).map(([t, s]) => {
                const mine = r.recent_role && `Tier ${r.recent_role.tier}` === t;
                return (
                  <div key={t} className="fac" style={{ cursor: "inherit" }}>
                    <span>{t}{mine ? " · you" : ""}</span>
                    <span className="track"><span className="fill" style={{ width: `${100 * s}%`, background: mine ? "var(--bad)" : undefined }} /></span>
                    <span className="gapv">{Math.round(100 * s)}%</span>
                  </div>
                );
              })}
              <div className="small" style={{ color: "var(--ink-2)", marginTop: 8 }}>{gap.action} {gap.months_to_close != null ? `About ${gap.months_to_close} months.` : ""} {gap.closable_by_target === false ? "Not closable before your target date." : gap.closable_by_target ? "Closable before your target date." : ""}</div>
            </button>
          ) : (
            <div className="tile"><span className="kick good">No factor gap</span>You meet or exceed the top tier on every factor.</div>
          )}
          <button className="tile hit" onClick={() => setDetail({ kind: "focus" })}>
            <span className="kick warn">Focus areas · {c.focus_areas.length}</span>
            <span style={{ fontSize: 17, fontWeight: 700 }}>{c.focus_areas.map((f) => f.label).join(", ") || "None"}</span>
          </button>
          <button className="tile hit" onClick={() => setDetail({ kind: "rare" })}>
            <span className="kick good">Rare strengths · {c.rare_strengths.length}</span>
            {c.rare_strengths.map((x) => (
              <div key={x.tag} className="fac" style={{ cursor: "inherit", padding: "4px 0" }}>
                <span>{x.tag === "team_large" && r.team_size_max ? `Team of ${r.team_size_max.size}` : x.label}</span>
                <span className="track"><span className="fill" style={{ width: `${Math.max(2, 100 * x.holder_share)}%`, background: "var(--holder)" }} /></span>
                <span className="gapv muted">{Math.round(100 * x.holder_share)}% have</span>
              </div>
            ))}
          </button>
        </div>
      </section>

      <section className="tile" style={{ overflowX: "auto" }}>
        <div className="tile-head">
          <span className="tile-title">Qualifications by role</span>
          <span className="legend-dots">
            <span><span className="sq" style={{ background: "var(--accent-strong)" }} />recent</span>
            <span><span className="sq" style={{ background: "var(--dim)" }} />partial or over 8 years ago</span>
            <span><span className="sq" style={{ background: "var(--line)" }} />none</span>
          </span>
        </div>
        <div className="matrix" style={{ gridTemplateColumns: `200px repeat(${MATRIX_TAGS.length}, minmax(44px, 1fr))` }}>
          <div />
          {MATRIX_TAGS.map(([, l]) => <div key={l} className="colh">{l}</div>)}
          {r.roles.map((role) => (
            <MatrixRow key={role.key} role={role} onRole={() => setDetail({ kind: "role", role })} onCell={(tag) => setDetail({ kind: "cell", role, tag })} />
          ))}
          <div className="small muted" style={{ paddingRight: 8 }}>Holders who have it</div>
          {MATRIX_TAGS.map(([t]) => <div key={t} className="prev">{Math.round(100 * (c.prevalence[t] ?? 0))}%</div>)}
        </div>
        <Link className="more-link" to="/roles">Review and confirm roles →</Link>
      </section>

      <section className="sc-row2">
        <div className="tile">
          <div className="tile-title" style={{ marginBottom: 10 }}>Open roles ranked for you</div>
          {ranked.length === 0 ? <div className="muted small">No gate-passing postings yet.</div> : ranked.map((row) => (
            <button key={row.posting.id} className="hit rank-row" onClick={() => setDetail({ kind: "posting", row })}>
              <span><b>{row.posting.company}</b><br /><span className="small muted">{row.posting.title}</span></span>
              <span className="track"><span className="fill" style={{ width: `${row.opportunity!.score}%` }} /></span>
              <b>{row.opportunity!.score.toFixed(1)}</b>
            </button>
          ))}
          <Link className="more-link" to="/postings">All postings →</Link>
        </div>
        <div className="tile">
          <div className="tile-title" style={{ marginBottom: 10 }}>Closest role holders</div>
          {c.peers.slice(0, 5).map((p, i) => (
            <button key={i} className="hit rank-row" onClick={() => setDetail({ kind: "holder", peer: p })}>
              <span><b>{p.company}</b><br /><span className="small muted">{p.title}</span></span>
              <span className="track"><span className="fill" style={{ width: `${p.score}%`, background: "var(--dot)" }} /></span>
              <b>{p.score.toFixed(1)}</b>
            </button>
          ))}
        </div>
      </section>

      {detail && <DetailPanel d={detail} c={c} r={r} notes={data.notes ?? []} reference={data.reference} onClose={() => setDetail(null)} onOpen={setDetail} />}
    </div>
  );
}

type PlanItem = NonNullable<Scorecard["gap_plan"]>[number];

function GapPlan({ items, monthsLeft }: { items: PlanItem[]; monthsLeft: number | null }) {
  const groups = items.reduce<Record<string, PlanItem[]>>((acc, it) => { (acc[it.against] ||= []).push(it); return acc; }, {});
  const fmt = (v: string | number | null, f: string | null) => (v == null ? "—" : typeof v === "number" ? fmtVal(f ?? "", v) : v);
  return (
    <section className="tile">
      <div className="tile-head">
        <span className="tile-title">Other comparisons: median holder, holders above you, open postings</span>
        <span className="small muted">{monthsLeft != null ? `${monthsLeft} months to your target date` : "Set a target date on Profile to see what closes in time"}</span>
      </div>
      {items.length === 0 ? <div className="muted small">No gaps against the reference holders, the holders above you, or open postings.</div> :
        Object.entries(groups).map(([against, list]) => (
          <div key={against} style={{ marginBottom: 14 }}>
            <h3 style={{ color: "var(--muted)" }}>Compared with: {against}</h3>
            <div className="plan-list">
              {list.map((it) => (
                <div key={against + it.gap} className="plan-row">
                  <div>
                    <b>{it.gap}</b> <span className={`chip-d ${it.kind === "structural" || it.kind === "hard minimum" ? "warn" : "acc"}`}>{it.kind}</span>
                    <div className="small" style={{ color: "var(--ink-2)", marginTop: 4 }}>{it.evidence}</div>
                    {(it.you != null || it.them != null) && <div className="small muted">You: {fmt(it.you, it.factor)}{it.them != null ? ` · them: ${fmt(it.them, it.factor)}` : ""}</div>}
                  </div>
                  <div className="small">{it.action}</div>
                  <div className="small" style={{ textAlign: "right" }}>
                    <div>{it.months == null ? "Not closable by current work" : it.months <= 1 ? "Under a month (if the work exists)" : `About ${it.months} months`}</div>
                    <div className={it.by_target === true ? "good" : it.by_target === false ? "bad" : "muted"} style={{ color: it.by_target === true ? "var(--good)" : it.by_target === false ? "var(--bad)" : undefined, fontWeight: 600 }}>
                      {it.by_target === true ? "Closable by target" : it.by_target === false ? "Not by target" : ""}
                    </div>
                    {it.score_effect != null && <div style={{ color: "var(--accent)" }}>Score +{it.score_effect} if closed</div>}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
    </section>
  );
}

function Benchmark({ c }: { c: Card }) {
  const b = c.benchmark;
  const marks: [string, number, string][] = [["lowest", b.min, "var(--dot)"], ["25th", b.p25, "var(--dot)"], ["median", b.median, "var(--holder)"],
    ["75th", b.p75, "var(--dot)"], ["90th", b.p90, "var(--dot)"], ["highest", b.max, "var(--dot)"]];
  const maxDrv = Math.max(1, ...b.drivers.map((d) => Math.abs(d.avg_points ?? 0)));
  return (
    <section className="sc-row2">
      <div className="tile">
        <div className="tile-title">Resemblance score against the holders' range</div>
        <div className="small muted" style={{ marginBottom: 8 }}>Not validated as a measure of competitiveness (99-hire check, Nov 2026). n = {c.n_reference} holders.</div>
        <svg width="100%" height="110" viewBox="0 0 520 110" role="img" aria-label={`Benchmark: lowest ${b.min}, median ${b.median}, 90th percentile ${b.p90}, highest ${b.max}, you ${c.base_score}`}>
          <rect x="10" y="50" width="500" height="10" rx="5" fill="var(--line)" />
          <rect x={10 + b.p25 * 5} y="50" width={(b.p75 - b.p25) * 5} height="10" fill="var(--dim)" />
          {marks.map(([l, v, col], i) => (
            <g key={l}>
              <line x1={10 + v * 5} x2={10 + v * 5} y1="44" y2="66" stroke={col} strokeWidth="2" />
              <text x={10 + v * 5} y={i % 2 ? 84 : 98} textAnchor="middle" className="svg-text" fontSize="11">{l} {v}</text>
            </g>
          ))}
          <circle cx={10 + c.base_score * 5} cy="55" r="9" fill="var(--accent-strong)" stroke="var(--bg)" strokeWidth="2" />
          <text x={10 + c.base_score * 5} y="30" textAnchor="middle" fontSize="13" fontWeight="700" className="svg-ink">you {c.base_score}</text>
        </svg>
        <p className="small" style={{ color: "var(--ink-2)", margin: "6px 0 0" }}>{b.ceiling_note} Read the score against these holders, not against 100: you are above {c.n_reference - b.n_above} of {c.n_reference}.</p>
      </div>
      <div className="tile">
        <div className="tile-title">Why {b.n_above} holders score above you</div>
        <div className="small muted" style={{ marginBottom: 8 }}>
          Average weighted points they gain (+) or lose (−) against you, by factor. Their recent employer: {Object.entries(b.above_tiers).filter(([, n]) => n).map(([t, n]) => `${n} ${t}`).join(", ")}.
        </div>
        {b.drivers.map((d) => {
          const v = d.avg_points ?? 0;
          return (
            <div key={d.label} className="fac" style={{ cursor: "inherit", gridTemplateColumns: "150px minmax(0,1fr) 64px" }}>
              <span>{d.label.replace(" (recent employer)", "")}</span>
              <span className="track">
                <span style={{ position: "absolute", left: "50%", top: -3, width: 1, height: 16, background: "var(--muted)" }} />
                <span style={{ position: "absolute", height: 10, borderRadius: 5, background: v > 0 ? "var(--bad)" : "var(--good)",
                  left: v > 0 ? "50%" : `${50 - (50 * Math.abs(v)) / maxDrv}%`, width: `${(50 * Math.abs(v)) / maxDrv}%` }} />
              </span>
              <span className={`gapv ${v > 0.5 ? "bad" : v < -0.5 ? "good" : ""}`}>{v > 0 ? "+" : ""}{v.toFixed(1)}</span>
            </div>
          );
        })}
        <div className="small" style={{ color: "var(--ink-2)", marginTop: 8 }}>Red = where they lead you; green = where you lead them.</div>
      </div>
      <div className="tile" style={{ gridColumn: "1 / -1" }}>
        <div className="tile-title">What would move your score</div>
        <div className="small muted" style={{ marginBottom: 10 }}>One change at a time, everything else as read today. Recomputed with the same model.</div>
        {b.whatifs.map((w) => (
          <div key={w.change} className="rank-row" style={{ gridTemplateColumns: "minmax(0,3fr) minmax(0,2fr) 140px" }}>
            <span>{w.change}<br /><span className={`chip-d ${w.closable ? "good" : "warn"}`}>{(w as { scheduled?: boolean }).scheduled ? "Scheduled · counts when the degrees are completed" : w.closable ? "Capability · closable if the work exists" : "Structural · needs time at a new employer"}</span></span>
            <span className="track"><span className="fill" style={{ width: `${w.score}%` }} /><span className="tick" style={{ left: `${c.base_score}%`, background: "var(--muted)" }} /></span>
            <span style={{ textAlign: "right" }}><b>{w.score}</b> <span className="good" style={{ color: "var(--good)" }}>+{w.delta}</span><br /><span className="small muted">{ord(w.position)} percentile</span></span>
          </div>
        ))}
      </div>
    </section>
  );
}

function MatrixRow({ role, onRole, onCell }: { role: RoleRead; onRole: () => void; onCell: (t: string) => void }) {
  return (
    <>
      <button className="rowh" onClick={onRole} title={`${role.company} · ${role.title}`}>{role.company} · {role.title}</button>
      {MATRIX_TAGS.map(([t, l]) => {
        const v = (role.final[t] ?? 0) * role.recency_weight;
        const cls = v >= 1 ? "v2" : v > 0 ? "v1" : "v0";
        return <button key={t} className={`cell ${cls}`} onClick={() => onCell(t)} aria-label={`${role.company}, ${l}: ${v >= 1 ? "has, recent" : v > 0 ? "partial or older" : "none"}`} />;
      })}
    </>
  );
}

function Gauge({ score, median }: { score: number; median: number }) {
  const pt = (v: number, rad: number) => { const t = Math.PI * (1 - v / 100); return [130 + rad * Math.cos(t), 130 - rad * Math.sin(t)]; };
  const [ex, ey] = pt(score, 110); const [m1x, m1y] = pt(median, 96); const [m2x, m2y] = pt(median, 124);
  return (
    <svg width="100%" height="150" viewBox="0 0 260 150" role="img" aria-label={`Base score ${score} of 100; holder median ${median}`}>
      <path d="M20,130 A110,110 0 0 1 240,130" fill="none" stroke="var(--line)" strokeWidth="18" strokeLinecap="round" />
      <path d={`M20,130 A110,110 0 0 1 ${ex.toFixed(1)},${ey.toFixed(1)}`} fill="none" stroke="var(--accent-strong)" strokeWidth="18" strokeLinecap="round" />
      <line x1={m1x} y1={m1y} x2={m2x} y2={m2y} stroke="var(--holder)" strokeWidth="3" />
      <text x="130" y="112" textAnchor="middle" fontSize="44" fontWeight="800" className="svg-ink">{score.toFixed(1)}</text>
      <text x="130" y="138" textAnchor="middle" className="svg-text">base score of 100</text>
    </svg>
  );
}

function DotPlot({ scores, you, median }: { scores: number[]; you: number; median: number }) {
  const x = (v: number) => 20 + v * 8.6;
  const placed: [number, number][] = [];
  const dots = scores.map((v) => {
    const cx = x(v); let k = 0;
    while (placed.some(([px, py]) => Math.abs(px - cx) < 11 && py === k)) k++;
    placed.push([cx, k]);
    return { cx, cy: 96 - k * 12, v };
  });
  return (
    <svg width="100%" height="140" viewBox="0 0 900 140" role="img" aria-label={`Dot plot of ${scores.length} holder scores; you ${you}, median ${median}`}>
      <line x1="20" y1="104" x2="880" y2="104" stroke="var(--line)" />
      {dots.map((d, i) => <circle key={i} cx={d.cx} cy={d.cy} r="5" fill="var(--dot)"><title>{`Holder score ${d.v}`}</title></circle>)}
      <line x1={x(median)} y1="30" x2={x(median)} y2="104" stroke="var(--holder)" strokeDasharray="4 4" />
      <text x={x(median) - 6} y="24" textAnchor="end" fontSize="12" fill="var(--holder)">median {median.toFixed(1)}</text>
      <line x1={x(you)} y1="30" x2={x(you)} y2="104" stroke="var(--accent-strong)" strokeWidth="2" />
      <circle cx={x(you)} cy="60" r="9" fill="var(--accent-strong)" stroke="var(--bg)" strokeWidth="2" />
      <text x={x(you) + 8} y="24" fontSize="13" fontWeight="700" className="svg-ink">you {you.toFixed(1)}</text>
      <text x="20" y="128" className="svg-text">0</text>
      <text x="450" y="128" textAnchor="middle" className="svg-text">50</text>
      <text x="880" y="128" textAnchor="end" className="svg-text">100</text>
    </svg>
  );
}

function TopTierPanel({ t, c }: { t: NonNullable<Card["top_tier"]>; c: Card }) {
  return (
    <section className="tile" style={{ marginBottom: 14 }}>
      <div className="tile-head">
        <span className="tile-title">Largest score gaps · {t.n ? `top tier n = ${t.n} of ${t.of ?? c.n_reference}` : "median holder (no top tier yet)"}{t.provisional ? " · provisional (fewer than 20 holders)" : ""}</span>
        {t.n > 0 && <span className="small" style={{ color: t.points_to_entry > 0 ? "var(--warn)" : "var(--good)" }}>
          resemblance score {t.points_to_entry > 0 ? `${t.points_to_entry} pts below their median` : "at or above their median"}
        </span>}
      </div>
      {t.n > 0
        ? <p className="small" style={{ margin: "4px 0" }}>{t.definition} Their median score {t.entry_score} (range {t.score_range?.[0]}–{t.score_range?.[1]}, n = {t.n}) · you {t.you}. This compares records; it does not predict a hiring decision.</p>
        : <p className="small" style={{ margin: "4px 0" }}>Fewer than 5 of these holders were hired into major (Tier 1 or 2) employers, so a top tier is not shown; gaps below are measured against the median holder.</p>}
      {t.gate_note && <p className="small bad" style={{ margin: "4px 0" }}>{t.gate_note}</p>}
      {t.path.length > 0 && <>
        <b className="small">Largest gaps to {t.n > 0 ? "the top tier" : "the median holder"} (capabilities first, then structural)</b>
        <ol className="small" style={{ margin: "4px 0 8px 18px", padding: 0 }}>
          {t.path.map((p) => <li key={p.factor}><b>{p.label}</b> +{p.points} pts · {p.class}{p.months != null ? ` · at least ${p.months} months once the role or work is held (a judgment, not a measurement)` : ""}{p.by_target === false ? " · not before your target date" : p.by_target ? " · before your target date" : ""}<br /><span className="muted">{p.action}</span></li>)}
        </ol>
      </>}
      {t.distinct_signals.length > 0 && <>
        <b className="small">More common in the top tier than in the rest (n = {t.n}; a description, not a cause)</b>
        <ul className="small" style={{ margin: "4px 0 0 18px", padding: 0 }}>
          {t.distinct_signals.map((s) => <li key={s.tag}>{s.label}: {Math.round(100 * s.top_share)}% of the top tier vs {Math.round(100 * s.rest_share)}% of the rest · you: {s.you >= 1 ? "yes" : s.you > 0 ? "yes, over 8 years ago (counts half)" : "not shown"}</li>)}
        </ul>
      </>}
    </section>
  );
}


function Radar({ factors }: { factors: Factor[] }) {
  const get = (k: string) => factors.find((f) => f.factor === k)!;
  const pt = (i: number, v: number, R = 130) => { const a = -Math.PI / 2 + (i * 2 * Math.PI) / RADAR_ORDER.length; return [170 + (R * v / 100) * Math.cos(a), 170 + (R * v / 100) * Math.sin(a)]; };
  const poly = (vals: number[]) => vals.map((v, i) => pt(i, v).map((n) => n.toFixed(1)).join(",")).join(" ");
  const you = RADAR_ORDER.map((k) => get(k).you_pct ?? 0), med = RADAR_ORDER.map((k) => get(k).top_pct ?? get(k).holder_median_pct ?? 0);
  return (
    <svg width="100%" height="300" viewBox="0 0 340 340" role="img" aria-label="Radar chart of factor percentiles, you against the top tier">
      <polygon points={poly(Array(RADAR_ORDER.length).fill(100))} fill="none" stroke="var(--line)" />
      <polygon points={poly(Array(RADAR_ORDER.length).fill(50))} fill="none" stroke="var(--line)" />
      <polygon points={poly(med)} fill="var(--holder)" fillOpacity="0.14" stroke="var(--holder)" strokeWidth="2" />
      <polygon points={poly(you)} fill="var(--accent-strong)" fillOpacity="0.22" stroke="var(--accent-strong)" strokeWidth="2.5" />
      {RADAR_ORDER.map((k, i) => {
        const [lx, ly] = pt(i, 100, 150);
        const anchor = Math.abs(lx - 170) < 10 ? "middle" : lx > 170 ? "start" : "end";
        const d = get(k).delta ?? 0;
        return <text key={k} x={lx} y={ly + 4} textAnchor={anchor} fontSize="12" fill={d > 0.5 ? "var(--bad)" : "var(--ink)"}>{SHORT[k]}</text>;
      })}
    </svg>
  );
}

/* ---------------- detail panel ---------------- */

function DetailPanel({ d, c, r, notes, reference, onClose, onOpen }: {
  d: Detail; c: Card; r: Reading; notes: string[]; reference?: { source: string; as_of: string };
  onClose: () => void; onOpen: (d: Detail) => void;
}) {
  return (
    <div className="panel-wrap" onClick={onClose}>
      <aside className="panel" role="dialog" aria-modal="true" aria-label="Details" onClick={(e) => e.stopPropagation()}>
        <div className="panel-top"><span className="kick" style={{ color: "var(--muted)" }}>Detail</span><button className="x" onClick={onClose} aria-label="Close details">×</button></div>
        <PanelBody d={d} c={c} r={r} notes={notes} reference={reference} onOpen={onOpen} />
      </aside>
    </div>
  );
}

function PanelBody({ d, c, r, notes, reference, onOpen }: {
  d: Detail; c: Card; r: Reading; notes: string[]; reference?: { source: string; as_of: string }; onOpen: (d: Detail) => void;
}) {
  const label = (t: string) => c.tag_labels[t] ?? t;
  switch (d.kind) {
    case "score":
      return (<>
        <h2>Base score {c.base_score.toFixed(1)}</h2>
        <p className="small" style={{ color: "var(--ink-2)" }}>Weighted mean of your percentile on the factors that count (listed below with their weights), within people who hold {c.cluster} roles. Weights blend an expert prior with how strongly each factor separates holders from other hires.</p>
        <h3>Weights and your contribution</h3>
        {c.factors.filter((f) => f.weight > 0).sort((a, b) => b.weight - a.weight).map((f) => (
          <button key={f.factor} className="fac" onClick={() => onOpen({ kind: "factor", f })}>
            <span>{SHORT[f.factor]}</span>
            <span className="track"><span className="fill" style={{ width: `${f.weight * 2.5}%` }} /></span>
            <span className="gapv">{f.weight.toFixed(1)}%</span>
          </button>
        ))}
        <dl className="kv"><dt>Holder median</dt><dd>{c.holders.median}</dd><dt>Middle half</dt><dd>{c.holders.p25}–{c.holders.p75}</dd><dt>Reference set</dt><dd>{c.n_reference} holders{reference ? ` · ${reference.source}` : ""}</dd></dl>
      </>);
    case "position":
      return (<>
        <h2>{ord(c.position)} percentile</h2>
        <p className="small" style={{ color: "var(--ink-2)" }}>Share of the {c.n_reference} role holders whose base score is below yours. The range is a 95% bootstrap interval: resampling the holders 1,000 times.</p>
        <dl className="kv"><dt>Your score</dt><dd>{c.base_score}</dd><dt>95% range</dt><dd>{ord(c.position_ci95[0] ?? 0)} – {ord(c.position_ci95[1] ?? 0)}</dd><dt>Holders above you</dt><dd>{c.holders.scores.filter((s) => s > c.base_score).length} of {c.n_reference}</dd><dt>Highest holder</dt><dd>{Math.max(...c.holders.scores)}</dd></dl>
        <h3>Score bands</h3>
        {c.holders.hist.counts.map((n, i) => n > 0 && (
          <div key={i} className="fac" style={{ cursor: "inherit" }}><span>{i * 10}–{i * 10 + 10}</span><span className="track"><span className="fill" style={{ width: `${(100 * n) / Math.max(...c.holders.hist.counts)}%`, background: c.base_score >= i * 10 && c.base_score < i * 10 + 10 ? undefined : "var(--dot)" }} /></span><span className="gapv">{n}</span></div>
        ))}
      </>);
    case "factor": {
      const f = d.f; const gap = c.gaps.find((g) => g.factor === f.factor); const dd = f.top_delta ?? f.delta ?? 0;
      const tags = FACTOR_TAGS[f.factor] ?? [];
      const ev = r.evidence.filter((e) => tags.includes(e.tag));
      return (<>
        <span className={`kick ${dd > 0.5 ? "bad" : dd < -0.5 ? "good" : "acc"}`}>{dd > 0.5 ? "Gap" : dd < -0.5 ? "Lead" : "Even"} · weight {f.weight}%</span>
        <h2>{f.label}</h2>
        <dl className="kv">
          <dt>You</dt><dd>{fmtVal(f.factor, f.you_value)} · {ord(f.you_pct ?? 0)} percentile</dd>
          <dt>Top tier</dt><dd>{fmtVal(f.factor, f.top_value ?? null)}{f.top_share_at_or_above_you != null ? ` · ${Math.round(100 * f.top_share_at_or_above_you)}% of the top tier at or above you` : ""}</dd>
          <dt>Median holder</dt><dd>{fmtVal(f.factor, f.holder_median_value)}</dd>
          <dt>Holders above you</dt><dd>{Math.round(100 * (f.share_above_you ?? 0))}%</dd>
          <dt>Gap to the top tier</dt><dd>{dd > 0 ? "+" : ""}{dd.toFixed(1)} points</dd>
        </dl>
        {gap && <div className="callout">{gap.class === "structural" ? "Structural · stepping stone. " : "Capability · focus area. "}{gap.action} {gap.months_to_close != null ? `About ${gap.months_to_close} months to close.` : ""}</div>}
        {f.factor === "CT" && (<>
          <h3>Company journey</h3>
          {r.journey.length === 0 ? <p className="small muted">No IPO, acquisition or merger during a role was found.</p> :
            <ul className="ev">{r.journey.map((j, i) => <li key={i}><div className="src">{j.event}{j.date ? ` · ${j.date}` : ""} · {j.status}</div>{j.note}<div className="small muted">{j.role}</div></li>)}</ul>}
          <p className="small muted">Scored on: {r.ct_basis}. Tier of your most recent role alone: {fmtVal("CT", r.ct_tier_only)}.</p>
          <h3>Most recent role (tier only)</h3>
          <p className="small">{r.recent_role ? `${r.recent_role.title} @ ${r.recent_role.company} (${r.recent_role.months} months, Tier ${r.recent_role.tier}). The most recent role held 12 months or more is scored.` : "—"}</p>
          <h3>Holders' recent employer tier</h3>
          {Object.entries(c.holders.tier_share).map(([t, s]) => <div key={t} className="fac" style={{ cursor: "inherit" }}><span>{t}</span><span className="track"><span className="fill" style={{ width: `${100 * s}%` }} /></span><span className="gapv">{Math.round(100 * s)}%</span></div>)}
        </>)}
        {(f.factor === "LV" || f.factor === "YOE") && (<>
          <h3>Roles read</h3>
          <ul className="ev">{r.roles.map((x) => <li key={x.key}><div className="src">{x.start} – {x.end} · {x.months} months{x.counted ? "" : " · not counted"}</div><b>{x.title}</b> · {x.company}{f.factor === "LV" && x.level != null ? ` · ${BANDS[x.level]}` : ""}</li>)}</ul>
        </>)}
        {f.factor === "AI" && (<>
          <h3>AI evidence, weighted by recency</h3>
          <ul className="ev">{r.ai_work.map((a, i) => <li key={i}><div className="src">weight {a.weight} · {a.weight >= 1 ? "last 24 months" : a.weight >= 0.5 ? "24–36 months ago" : "older than 3 years"}</div>“{a.phrase}”<div className="small muted">{a.role}</div></li>)}</ul>
          {r.ai_degrees.length > 0 && <p className="small">AI degree: {r.ai_degrees.join("; ")} (counts half while in progress, fully once completed).</p>}
          <p className="small muted">AI work older than about two years counts very little; recent AI commercial work and current AI credentials carry the weight.</p>
        </>)}
        {f.factor === "TK" && (<>
          <h3>Technical depth</h3>
          <ul className="ev">{Object.entries(r.tk_parts).map(([k, v]) => <li key={k}><div className="src">{v ? "Has" : "Not found"}</div>{k}</li>)}</ul>
        </>)}
        {f.factor === "ED" && (<>
          <h3>Your degrees</h3>
          {r.degrees.length === 0 ? <p className="small muted">None read. Add a line starting "Education:" to your experience text on Profile.</p> :
            <ul className="ev">{r.degrees.map((g, i) => <li key={i}><div className="src">{["", "Bachelor's", "Master's / MBA / JD", "Doctorate"][g.level]}{g.in_progress ? ` · in progress, counts from ${g.end ?? "completion"}` : " · completed"}{g.technical ? " · technical" : ""}</div>{g.text}</li>)}</ul>}
          <p className="small muted">Highest degree completed counts today. By your target date: {fmtVal("ED", r.education_by_target)}.</p>
        </>)}
        {f.factor === "AC" && (<>
          <h3>Quantified outcomes found</h3>
          <ul className="ev">{r.achievements.map((a, i) => <li key={i}><div className="src">{a.role}</div>{a.line}</li>)}</ul>
        </>)}
        {ev.length > 0 && (<>
          <h3>Evidence</h3>
          <ul className="ev">{ev.map((e, i) => <li key={i}><div className="src">{label(e.tag)} · {e.source} · weight {e.weight}</div>“{e.phrase}”<div className="small muted">{e.role}</div></li>)}</ul>
        </>)}
      </>);
    }
    case "focus":
      return (<>
        <span className="kick warn">Focus areas</span><h2>Common among holders, weaker in your record</h2>
        <ul className="ev">{c.focus_areas.map((x) => <li key={x.tag}><div className="src">{Math.round(100 * x.holder_share)}% of holders</div><b>{x.label}</b> — yours {x.status}.{x.note ? ` ${x.note}.` : ""}</li>)}</ul>
        <p className="small muted">Confirm any of these that you have done on the Role review page; confirmed values are scored.</p>
        <Link className="more-link" to="/roles">Open Role review →</Link>
      </>);
    case "rare":
      return (<>
        <span className="kick good">Rare strengths</span><h2>In your record, held by under 30% of holders</h2>
        <ul className="ev">{c.rare_strengths.map((x) => {
          const ev = r.evidence.filter((e) => e.tag === x.tag);
          return <li key={x.tag}><div className="src">{Math.round(100 * x.holder_share)}% of holders</div><b>{x.label}</b>{ev.map((e, i) => <div key={i} className="small muted">{e.role} · {e.source}: “{e.phrase}”</div>)}</li>;
        })}</ul>
        <p className="small muted">Shown for positioning; not part of the base score.</p>
      </>);
    case "cell": {
      const { role, tag } = d; const a = role.auto[tag]; const v = role.final[tag] ?? 0;
      return (<>
        <span className="kick acc">{role.company}</span><h2>{label(tag)}</h2>
        <dl className="kv">
          <dt>Role</dt><dd>{role.title} · {role.start} – {role.end}</dd>
          <dt>Value</dt><dd>{v >= 1 ? "Has" : v > 0 ? "Partial" : "No"}{role.recency_weight < 1 && v > 0 ? " · counts half (ended over 8 years ago)" : ""}</dd>
          <dt>Found by</dt><dd>{a ? `${a.source}: “${a.phrase}”` : "not found automatically"}</dd>
          <dt>Your review</dt><dd>{role.reviewed ? "Confirmed" : "Not reviewed"}</dd>
          <dt>Holders who have it</dt><dd>{Math.round(100 * (c.prevalence[tag] ?? 0))}%</dd>
        </dl>
        <button className="more-link" onClick={() => onOpen({ kind: "role", role })}>Whole role →</button>
        <Link className="more-link" to="/roles">Change on Role review →</Link>
      </>);
    }
    case "role": {
      const role = d.role;
      return (<>
        <span className="kick acc">{role.company} · {role.start} – {role.end}</span><h2>{role.title}</h2>
        <dl className="kv">
          <dt>Months</dt><dd>{role.months}{role.counted ? "" : " · evidence only"}</dd>
          <dt>Band</dt><dd>{role.level != null ? BANDS[role.level] : "—"}</dd>
          <dt>Employer tier</dt><dd>Tier {role.tier}</dd>
          <dt>Template</dt><dd>{role.families.join(" + ") || "—"}</dd>
          <dt>Team size</dt><dd>{role.team_size ?? "—"}</dd>
          <dt>Review</dt><dd>{role.reviewed ? "Confirmed by you" : "Not reviewed"}</dd>
        </dl>
        <h3>Qualifications</h3>
        <ul className="ev">{Object.keys(c.tag_labels).map((t) => {
          const v = role.final[t] ?? 0; const a = role.auto[t];
          return <li key={t} style={{ opacity: v ? 1 : 0.55 }}><div className="src">{v >= 1 ? "Has" : v > 0 ? "Partial" : "No"}{a ? ` · ${a.source}` : ""}</div><b>{label(t)}</b>{a ? <div className="small muted">“{a.phrase}”</div> : null}</li>;
        })}</ul>
        <Link className="more-link" to="/roles">Review this role →</Link>
      </>);
    }
    case "posting": {
      const { row } = d; const o = row.opportunity!; const p = row.posting;
      return (<>
        <span className="kick acc">{p.company}</span><h2>{p.title}</h2>
        <dl className="kv">
          <dt>Opportunity score</dt><dd>{o.score.toFixed(1)} · {ord(o.position)} among holders · {o.delta_vs_base >= 0 ? "+" : ""}{o.delta_vs_base.toFixed(1)} vs base</dd>
          <dt>Location</dt><dd>{p.location}</dd><dt>Level</dt><dd>{p.level_band}</dd><dt>Pay</dt><dd>{p.pay_range || "Not stated"}</dd>
          <dt>Requirement match</dt><dd>{Math.round(row.weighted_score * 100)}% (overall {Math.round(row.rank_score * 100)}%)</dd>
        </dl>
        {o.emphasised.length > 0 && <p className="small">This posting weights more heavily: <b>{o.emphasised.join(", ")}</b>.</p>}
        <h3>Weights for this posting</h3>
        {Object.entries(o.weights).sort((a, b) => b[1] - a[1]).map(([k, w]) => (
          <div key={k} className="fac" style={{ cursor: "inherit" }}><span>{SHORT[k]}</span><span className="track"><span className="fill" style={{ width: `${w * 2.5}%` }} /><span className="tick" style={{ left: `${(c.weights[k] ?? 0) * 2.5}%` }} /></span><span className="gapv">{w.toFixed(1)}%</span></div>
        ))}
        <div className="small muted">Bar = this posting · tick = your base weights.</div>
        {o.thresholds.length > 0 && <div className="callout">{o.thresholds.join(" · ")}</div>}
        {row.hard_gaps.length > 0 && (<><h3>Missing minimums</h3><ul className="ev">{row.hard_gaps.map((g) => <li key={g.tag}>{g.label}</li>)}</ul></>)}
        {row.gaps.length > 0 && (<><h3>Requirements not fully met</h3><ul className="ev">{row.gaps.slice(0, 8).map((g) => <li key={g.tag}><div className="src">{g.cls} · {g.pct}% of postings</div>{g.label}</li>)}</ul></>)}
        <a className="more-link" href={p.url} target="_blank" rel="noreferrer">Open posting ↗</a>
      </>);
    }
    case "holder": {
      const p = d.peer;
      return (<>
        <span className="kick acc">Role holder · score {p.score}</span><h2>{p.company} · {p.title}</h2>
        <p className="small muted">Weighted points by factor: right of centre = this holder ahead of you, left = you ahead.</p>
        {Object.entries(p.components).sort((a, b) => b[1] - a[1]).map(([k, v]) => (
          <div key={k} className="fac" style={{ cursor: "inherit", gridTemplateColumns: "150px minmax(0,1fr) 56px" }}>
            <span>{k.replace(" (recent employer)", "")}</span>
            <span className="track" style={{ background: "var(--line)" }}>
              <span style={{ position: "absolute", left: "50%", top: -3, width: 1, height: 16, background: "var(--muted)" }} />
              <span style={{ position: "absolute", height: 10, borderRadius: 5, background: v > 0 ? "var(--bad)" : "var(--good)", left: v > 0 ? "50%" : `${50 + Math.max(-50, v * 5)}%`, width: `${Math.min(50, Math.abs(v) * 5)}%` }} />
            </span>
            <span className={`gapv ${v > 0.5 ? "bad" : v < -0.5 ? "good" : ""}`}>{v > 0 ? "+" : ""}{v.toFixed(1)}</span>
          </div>
        ))}
        <h3>Their factor values</h3>
        <dl className="kv">{Object.entries(p.values).map(([k, v]) => <Fragment key={k}><dt>{SHORT[k]}</dt><dd>{fmtVal(k, v)}</dd></Fragment>)}</dl>
        <p className="small muted">Shown by current company and title only.</p>
      </>);
    }
    case "card":
      return <CardCompare you={c.cards.you} them={d.card} />;
    case "limits":
      return (<>
        <h2>How this is measured</h2>
        <ul className="ev">{notes.map((n) => <li key={n}>{n}</li>)}</ul>
        {reference && <p className="small muted">Reference set: {reference.source}.</p>}
        <dl className="kv"><dt>Experience read from</dt><dd>{r.source === "experience" ? "your full experience text" : "your CV"} ({r.format})</dd><dt>Counted years</dt><dd>{r.years}</dd><dt>Highest band held 12+ months</dt><dd>{r.level_max ?? "—"}</dd></dl>
      </>);
  }
}


const PENDING_FMT: Record<string, (v: number | null) => string> = {
  PD: (v) => (v == null ? "not read" : `${v} employer${v === 1 ? "" : "s"}`),
  SCH: (v) => (v == null ? "no completed degree read" : v === 2 ? "QS top 30" : v === 1 ? "QS 31-100" : "outside QS top 100 / unranked"),
  FLD: (v) => (v == null ? "no completed degree read" : v >= 1 ? "engineering / CS / science" : v > 0 ? "economics / business" : "other field"),
};

// What the score does not yet weigh, so it is not read as more than it is.
function NotMeasured({ c }: { c: { pending_factors?: Record<string, { label: string; holders_with_data: number; needed: number; you: number | null }> } }) {
  const p = Object.entries(c.pending_factors ?? {});
  return (
    <section className="tile">
      <span className="tile-title">Not in your score yet: read this before trusting the number</span>
      {p.length > 0 && (
        <ul className="small" style={{ margin: "6px 0", paddingLeft: 18 }}>
          {p.map(([k, v]) => (
            <li key={k}><b>{v.label}</b>: you {PENDING_FMT[k]?.(v.you) ?? v.you} · peers with this data {v.holders_with_data} of the {v.needed} needed. It enters the score automatically once they are collected.</li>
          ))}
        </ul>
      )}
      <p className="small" style={{ margin: "4px 0" }}>Also not measured: US market network as a peer factor, the size and scope of each team and region beyond employer tier, references and reputation, interview performance. Profiles strong on these can rank below you here and still be stronger candidates.</p>
      <p className="small muted" style={{ marginBottom: 0 }}>Level held is read one band lower for VP-or-above titles at Tier 3 (smaller or unlisted) employers, for you and for every holder.</p>
    </section>
  );
}
