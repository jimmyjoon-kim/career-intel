"""Gap plan: every shortfall against (1) the median role holder, (2) the holders who score above you,
(3) the requirements of open postings that pass your gate, with how to close it, time, and score effect."""

from __future__ import annotations

from ..taxonomy import TAGS
from .model import GAP_CLASS

# How to close each kind of gap. Stated as conditions on facts, never as claims about the user.
FACTOR_ACTIONS = {
    "CT": ("Hold a role for 12+ months at a Tier 1 or Tier 2 employer, or take part in a company's IPO or acquisition "
           "(joined 6+ months before it). Lead with the strongest employer record you have.", 24),
    "FN": ("If you ran partnership, business development or channel/reseller work in a role that ended in the last 8 years, "
           "say so in that role's description or confirm it on Role review; work older than 8 years counts half.", 1),
    "LV": ("Hold a higher band for 12+ months.", 18),
    "YOE": ("Time in role; 12 months per year of difference.", None),
    "DM": ("If you did commercial work in the missing domain (AI, SaaS, ad tech, mobile), state it in the role description; "
           "otherwise 6–12 months of such work.", 9),
    "UQ": ("Scarce experience such as hyperscaler co-sell, GSI alliances, government or a 0-to-1 build: state it if done, "
           "otherwise 6–12 months.", 9),
    "AC": ("Write quantified outcomes (revenue, growth %, team size, partner count) into role descriptions.", 1),
    "AI": ("Commercial work on an AI product, at an AI company or with AI partners, active within the last 24 months; "
           "or an AI graduate degree. AI work older than about two years counts very little.", 6),
    "TK": ("Technical product work (SDK/API, platform, ML) written into a recent role, a technical role, or a technical degree.", 6),
    "ED": ("Complete a graduate degree (master's or MBA); it counts from its completion date. "
           "A degree in progress is listed on the Scorecard and counts automatically once its end date passes.", 24),
}
FACTOR_ACTIONS.update({
    "US": ("Market experience accrues from a role based in your target market (counted up to 5 years). State any work "
           "you actually did for that market from elsewhere (partners or clients headquartered there, launches there) on "
           "Profile; it is read as evidence, not as months based there.", 12),
    "FT": ("A role of 12+ months in this function at a Tier 1 or Tier 2 employer.", 24),
    "SG": ("If you have worked both demand side (advertisers, agencies) and supply side (publishers, monetization), state both in role descriptions; otherwise a role covering the missing side.", 1),
    "PD": ("A role of 12+ months at a Tier 1 or Tier 2 employer; each distinct employer counts once.", 24),
    "SCH": ("School tier is fixed for completed degrees; a new degree counts from its completion date.", None),
    "FLD": ("Degree field is fixed for completed degrees.", None),
})
TAG_ACTIONS = {
    "func_channel": ("If channel, reseller or partner-sales work was part of a role since 2018, add it to that role or confirm it on Role review.", 1),
    "domain_saas": ("If you sold or partnered on a SaaS or cloud product, state it in that role; otherwise 6–12 months of such work.", 9),
    "skill_hyperscaler": ("A co-sell, marketplace or partnership programme with AWS, Google Cloud or Azure; 6–12 months.", 9),
    "skill_govtech": ("Public-sector commercial work; 12+ months. Relevant mainly to government-facing roles.", 12),
    "skill_consulting_firm_background": ("Employment at a consulting firm; not closable through current work. "
                                          "Strategy coursework (for example an MBA) is partial evidence only.", None),
    "skill_0to1_build": ("State a business or function you built from zero.", 1),
}


def _closable(months: int | None, left: int | None) -> bool | None:
    if months is None:
        return False
    if left is None:
        return None
    return months <= left


def _action(actions: dict, k: str) -> tuple[str, int | None]:
    """A factor without a written action falls back to its definition rather than failing the page."""
    if k in actions:
        return actions[k]
    from .model import GAP_CLASS, TIME_TO_CLOSE

    return GAP_CLASS.get(k, ("", "No action written for this factor yet."))[1], TIME_TO_CLOSE.get(k)


def build_gap_plan(card: dict, posting_gaps: list[dict], months_left: int | None, ed_months: int | None = None) -> list[dict]:
    """ed_months: months until your next graduate degree in progress completes (None if none)."""
    items: list[dict] = []
    actions = dict(FACTOR_ACTIONS)
    if ed_months is not None:
        actions["ED"] = ("Your graduate degree in progress counts from its completion date; nothing else to do.", ed_months)
    whatif = {w["factor"]: w for w in card.get("benchmark", {}).get("whatifs", [])}
    # 1. Against the median holder
    has_top = bool((card.get("top_tier") or {}).get("n"))
    for g in card["gaps"]:
        action, months = _action(actions, g["factor"])
        wf = whatif.get(g["label"])
        ref_name = "Top tier" if has_top else "Median holder"
        ref_val = g.get("top_value") if has_top else g.get("holder_median_value")
        you_txt = "not read" if g["you_value"] is None else g["you_value"]
        them_txt = "not read" if ref_val is None else ref_val
        items.append({"against": "Top tier of role holders" if has_top else "Median role holder", "gap": g["label"], "kind": g["class"],
                      "you": g["you_value"], "them": ref_val,
                      "evidence": f'{ref_name}: {them_txt} vs your {you_txt}; gap +{g.get("top_delta", g["delta"])} points '
                                  f'({round(100 * (g["share_above_you"] or 0))}% of all holders are above you).',
                      "action": action, "months": months, "by_target": _closable(months, months_left),
                      "score_effect": wf["delta"] if wf else None, "factor": g["factor"]})
    # 2. Against holders who score above you
    seen = {i["gap"] for i in items}
    for d in card.get("benchmark", {}).get("drivers", []):
        if (d["avg_points"] or 0) > 0.5 and d["label"] not in seen:
            k = next(f["factor"] for f in card["factors"] if f["label"] == d["label"])
            action, months = _action(actions, k)
            wf = whatif.get(d["label"])
            items.append({"against": f'{card["benchmark"]["n_above"]} holders who score above you', "gap": d["label"],
                          "kind": GAP_CLASS.get(k, ("capability",))[0],
                          "you": next(f["you_value"] for f in card["factors"] if f["factor"] == k), "them": None,
                          "evidence": f'{d["holders_ahead"]} of them lead you here, by {d["avg_points"]} points on average.',
                          "action": action, "months": months, "by_target": _closable(months, months_left),
                          "score_effect": wf["delta"] if wf else None, "factor": k})
    # 3. Qualifications common among holders that are missing or older in your record
    for f in card.get("focus_areas", []):
        action, months = TAG_ACTIONS.get(f["tag"], ("State it in a role description if done.", 9))
        items.append({"against": "Role holders' qualifications", "gap": f["label"], "kind": "capability" if months else "structural",
                      "you": f["status"], "them": f'{round(100 * f["holder_share"])}% of holders',
                      "evidence": f'{round(100 * f["holder_share"])}% of holders have it; yours is {f["status"]}.',
                      "action": action, "months": months, "by_target": _closable(months, months_left),
                      "score_effect": None, "factor": None})
    # 4. Requirements of open postings that pass your gate
    for g in posting_gaps[:6]:
        t = TAGS.get(g["tag"])
        hint = (t.close_hint if t and t.close_hint else
                ("State it in a role description or set it on Profile if you have it." if (t and t.closable) else
                 "Not readily closable; check whether your record already shows it and set it on Profile."))
        items.append({"against": "Open postings' requirements", "gap": g["label"], "kind": "hard minimum" if g.get("hard") else "requirement",
                      "you": {1.0: "Has", 0.5: "Partial"}.get(g["match"], "Missing"), "them": f'{g["postings"]} postings',
                      "evidence": f'Asked for by {g["postings"]} postings that pass your gate ({g["cls"].lower()}).',
                      "action": hint, "months": 6 if (t and t.closable) else None,
                      "by_target": _closable(6 if (t and t.closable) else None, months_left), "score_effect": None, "factor": None})
    return items


# ------------------------------------------------------------------ gap ledger (against the top tier)
# Months needed: a rule per factor. "definition" = the minimum the factor's own definition requires (a role must be held
# 12 months to count); "judgment" = a stated estimate, not a measurement. Time to be hired is never estimated.
LEDGER_RULES = {
    "CT": ("definition", 12, "a role at a Tier 1 or Tier 2 employer counts once held 12 months; time to be hired there not included"),
    "PD": ("definition", 12, "each Tier 1 or Tier 2 employer counts once a role there is held 12 months; time to be hired not included"),
    "FT": ("definition", 12, "a role in this function at a Tier 1 or Tier 2 employer counts once held 12 months; time to be hired not included"),
    "LV": ("definition", 12, "the higher band counts once held 12 months; time to be promoted or hired not included"),
    "US": ("definition", None, "months based in the target market, one for one, counted up to 60; time to be hired there not included"),
    "YOE": ("definition", None, "12 months per year of difference to the top-tier median"),
    "FN": ("judgment", 1, "if the work was done, stating it takes under a month; otherwise about 9 months of such work"),
    "DM": ("judgment", 9, "about 9 months of commercial work in the missing domain (0 if done and only unstated)"),
    "UQ": ("judgment", 9, "about 9 months of the scarce work (0 if done and only unstated)"),
    "AC": ("judgment", 1, "writing quantified outcomes into role descriptions"),
    "AI": ("judgment", 6, "about 6 months of commercial AI work; work older than 24 months counts less"),
    "TK": ("judgment", 6, "about 6 months of technical product work, or a technical degree"),
    "ED": ("judgment", 24, "a typical graduate degree; a degree in progress counts from its stated end date"),
    "SG": ("judgment", 1, "if both sides were worked, stating it; otherwise a role covering the missing side"),
}
# Who can close it: the user's own effort (a course, a certification, scope added in the current role) or only a new
# employer (employer tier, market experience); level and years also need promotion or time.
ROUTE = {"CT": "hire", "PD": "hire", "FT": "hire", "US": "hire", "LV": "promotion", "YOE": "time",
         "FN": "effort", "DM": "effort", "UQ": "effort", "AC": "effort", "AI": "effort", "TK": "effort", "ED": "effort",
         "SG": "effort"}
ROUTE_TEXT = {"hire": "Depends on being hired somewhere (employer tier or market experience)",
              "promotion": "Depends on a promotion or a new role, then 12 months held",
              "time": "Time only",
              "effort": "Your own effort (course, certification, or scope added in your current role)"}
TAG_RULES = {  # distinguishing signals (tags): months, basis, route
    "team_mgmt": (6, "effort", "managing people in your current role"),
    "team_large": (12, "effort", "a team of 20+ in your current role, or a role that has one"),
    "pnl_ownership": (12, "effort", "P&L responsibility added in your current role, or a role that has it"),
    "func_sales_leadership": (6, "effort", "commercial leadership added in your current role"),
    "skill_hyperscaler": (9, "effort", "a co-sell or marketplace programme with a hyperscaler"),
    "skill_govtech": (12, "effort", "public-sector commercial work"),
    "skill_consulting_firm_background": (None, "hire", "employment at a consulting firm"),
    "skill_0to1_build": (1, "effort", "stating a business or function you built from zero, if done"),
}
FACTOR_TAGS = {"FN": ["func_partnerships", "func_bd", "func_channel"],
               "DM": ["domain_ai", "domain_adtech", "domain_mobile", "domain_saas"],
               "UQ": ["skill_hyperscaler", "skill_govtech", "skill_consulting_firm_background", "skill_0to1_build"]}


def _you_line(k: str, feats: dict) -> str:
    """Your current value's evidence, in one line, from what the reader found."""
    rr = feats.get("recent_role") or {}
    if k in ("LV", "CT") and rr:
        return f'{rr.get("title")} @ {rr.get("company")} ({rr.get("months")} months, Tier {rr.get("tier")})'
    if k == "YOE":
        return f'{feats.get("YOE_raw")} years across {sum(1 for r in feats.get("roles", []) if r.get("counted"))} counted roles'
    if k == "PD":
        names = feats.get("PD_basis") or []
        return ("Tier 1 / 2 employers read: " + ", ".join(names)) if names else "no Tier 1 or Tier 2 employer with a 12+ month role read"
    if k == "US":
        return f'{(feats.get("geo") or {}).get("us_role_months", 0)} months in roles located in the US'
    if k == "ED":
        d = [x["text"] for x in feats.get("degrees", []) if not x.get("in_progress")]
        p = [x["text"] for x in feats.get("degrees", []) if x.get("in_progress")]
        return ("; ".join(d) or "no completed degree read") + (f' (in progress: {"; ".join(p)})' if p else "")
    if k == "AC":
        a = feats.get("achievements") or []
        return f'{len(a)} quantified lines' + (f': "{a[0]["line"][:100]}"' if a else "")
    if k == "AI":
        s = [x for x in feats.get("_signals", []) if x.get("ai")]
        return f'"{s[0]["ai"].get("phrase", "")}" ({s[0]["_label"]})' if s else "no AI work read"
    tags = FACTOR_TAGS.get(k, [])
    ev = sorted((e for e in feats.get("evidence", []) if e["tag"] in tags), key=lambda e: -e["weight"])
    if ev:
        e = ev[0]
        return f'"{e["phrase"][:100]}" ({e["source"]}, {e["role"]})'
    return "nothing read for this factor"


def _by(months: int | None, left: int | None, route: str) -> bool | None:
    if left is None or months is None:
        return None
    return months <= left


def build_ledger(card: dict, feats: dict, months_left: int | None, target_date: str = "",
                 ed_months: int | None = None) -> dict:
    """Every gap against the top tier (or the median holder when no top tier is shown), with its evidence, your value,
    the months a rule says it needs, who can close it, and whether that fits your target date."""
    tt = card.get("top_tier") or {}
    has_top = bool(tt.get("n"))
    n = tt.get("n") if has_top else card.get("n_reference")
    ref = "top tier" if has_top else "median holder"
    whatif = {w["factor"]: w for w in card.get("benchmark", {}).get("whatifs", [])}
    items = []
    for g in card.get("gaps", []):
        k = g["factor"]
        basis, months, rule = LEDGER_RULES.get(k, ("judgment", None, "no rule written for this factor"))
        top_val = g.get("top_value") if has_top else g.get("holder_median_value")
        if k == "YOE" and top_val is not None and g.get("you_value") is not None:
            months = max(0, round(12 * (float(top_val) - float(g["you_value"]))))
        if k == "US" and top_val is not None and g.get("you_value") is not None:
            months = max(0, round(float(top_val) - float(g["you_value"])))
        if k == "ED" and ed_months is not None:
            months, rule = ed_months, "your degree in progress counts from its stated end date"
        route = ROUTE.get(k, "effort")
        share = g.get("top_share_at_or_above_you") if has_top else (1 - (g.get("share_above_you") or 0))
        wf = whatif.get(g["label"])
        items.append({
            "kind": "factor", "factor": k, "label": g["label"], "class": g["class"],
            "points": g.get("top_delta") if g.get("top_delta") is not None else g.get("delta"),
            "evidence": {"reference": ref, "n": n, "value": top_val,
                         "share_at_or_above_you": share,
                         "text": (f"{round(100 * share)}% of the {ref if has_top else 'holders'} (n = {n}) are at or above your value"
                                  if share is not None else f"{ref} value {top_val} (n = {n})")},
            "you": {"value": g.get("you_value"), "evidence": _you_line(k, feats)},
            "months": months, "months_basis": basis, "months_rule": rule,
            "route": route, "route_text": ROUTE_TEXT[route],
            "by_target": _by(months, months_left, route),
            "by_target_note": (None if months_left is None else
                               "plus the time to be hired, which is not estimated" if route in ("hire", "promotion") else None),
            "score_effect": wf["delta"] if wf else None,
        })
    for sgl in tt.get("distinct_signals") or []:
        if (sgl.get("you") or 0) >= 1:
            continue
        months, route, rule = TAG_RULES.get(sgl["tag"], (9, "effort", "about 9 months of such work (0 if done and only unstated)"))
        ev = [e for e in feats.get("evidence", []) if e["tag"] == sgl["tag"]]
        items.append({
            "kind": "signal", "factor": None, "tag": sgl["tag"], "label": sgl["label"], "class": "signal",
            "points": None,
            "evidence": {"reference": "top tier", "n": tt.get("n"), "value": None, "share_at_or_above_you": sgl["top_share"],
                         "text": f'{round(100 * sgl["top_share"])}% of the top tier (n = {tt.get("n")}) vs '
                                 f'{round(100 * sgl["rest_share"])}% of the other holders show it (a description, not a cause)'},
            "you": {"value": sgl.get("you"), "evidence": (f'older than 8 years: "{ev[0]["phrase"][:100]}" ({ev[0]["role"]})'
                                                          if ev else "not found in your text")},
            "months": months, "months_basis": "judgment", "months_rule": rule,
            "route": route, "route_text": ROUTE_TEXT[route], "by_target": _by(months, months_left, route),
            "by_target_note": None if months_left is None or route != "hire" else "plus the time to be hired, which is not estimated",
            "score_effect": None,
        })
    for fl in card.get("flags") or []:
        if not any(i["factor"] == fl["factor"] for i in items):
            basis, months, rule = LEDGER_RULES.get(fl["factor"], ("judgment", None, ""))
            route = ROUTE.get(fl["factor"], "effort")
            items.append({"kind": "flag", "factor": fl["factor"], "label": fl["label"], "class": "flag", "points": None,
                          "evidence": {"reference": "holders", "n": card.get("n_reference"), "value": None,
                                       "share_at_or_above_you": fl["holder_share"],
                                       "text": f'{round(100 * fl["holder_share"])}% of holders (n = {card.get("n_reference")}) show it; your record does not'},
                          "you": {"value": 0, "evidence": _you_line(fl["factor"], feats)},
                          "months": months, "months_basis": basis, "months_rule": rule, "route": route,
                          "route_text": ROUTE_TEXT[route], "by_target": _by(months, months_left, route),
                          "by_target_note": None, "score_effect": None})
    items.sort(key=lambda i: (i["kind"] != "factor", -(i["points"] or 0)))
    return {
        "reference": ref, "n": n, "target_date": target_date or None, "months_left": months_left,
        "items": items,
        "method": ["Gaps are measured against the top tier's median percentile on each factor (the median holder's when "
                   "no top tier is shown), times the factor's weight.",
                   "Months: 'definition' is the minimum the factor's own rule requires (a role counts once held 12 months); "
                   "'judgment' is a stated estimate, not a measurement. Time to be hired or promoted is never estimated.",
                   "Closable by your target date compares those months with the months left; it is shown only when a "
                   "target date is set."],
    }
