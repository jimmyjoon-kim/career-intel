from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from .. import quota
from ..security import admin_user, current_user
from ..services import ensure_profile, evaluate
from ..v2.gapplan import build_gap_plan
from ..v2.model import public
from ..v2.reader import LEVEL_NAMES
from ..v2.service import months_left, reference_meta, scorecard

router = APIRouter(prefix="/api/scorecard", tags=["scorecard"])


def _months_to_degree(feats: dict) -> int | None:
    from datetime import date

    ends = [d["end"] for d in feats.get("degrees", []) if d["in_progress"] and d["level"] >= 2 and d["end"]]
    if not ends:
        return None
    y, m = (int(x) for x in min(ends).split("-"))
    t = date.today()
    return max(0, (y - t.year) * 12 + (m - t.month))


VALIDATION_LINE = ("Resemblance to people who hold this role. Not validated as a measure of competitiveness "
                   "(99-hire check, Nov 2026).")


def _notes(card: dict, ref: dict) -> list[str]:
    """How the scorecard is measured, stated for whichever family and peer group is shown."""
    n = card.get("n_reference")
    src = ref.get("source") or "role holders collected from public profiles"
    return [
        f"Reference = {n} people who hold {card.get('cluster')} roles ({src}"
        + (f", collected {ref['as_of']}" if ref.get("as_of") else "") + ").",
        "Top tier = holders hired into Tier 1 employers (Tier 1 or 2 if fewer than 5; not shown under 5). It is defined "
        "by where they were hired, not by this score.",
        "Score: " + VALIDATION_LINE + " In the 99-hire check the composite did not separate Tier 1 hires from other "
        "holders (AUC 0.37, p = 0.08; docs/model.md section 3c).",
        "Education counts by highest degree completed (bachelor's 1, master's/MBA/JD 2, doctorate 3), only when at least "
        "half the holders' education is known; degrees in progress count from their completion date. School and "
        "graduation year are not scored.",
        "Title-implied scope (a GM runs the unit's team and P&L) and employer context apply to holders and to you alike. "
        "Facts you state on a 'Scope:' line and CV lines exist only for you, so team size is shown but not scored.",
        "Company tiers come from a rule-based list, not a dated market-cap table; employer names are matched as whole "
        "names with their units and offices. A role that spanned an IPO or acquisition (joined 6+ months before) adds "
        "one step to company tier & journey; event dates are verified for some employers only.",
        "Current AI relevance: AI work counts fully only within the last 24 months (half at 24-36 months, 0.1 if older); "
        "a completed AI graduate degree adds up to 0.4. Weights are expert-set and not validated against hiring outcomes.",
        "Measured market weights are used for Partnerships only (one run of 90 hires); other families use the expert prior.",
        "No probabilities or hire likelihoods are produced.",
    ]


def _evaluate_once(db: Session, user: User) -> dict:
    """evaluate() once per request: the page endpoint and its helpers share one result."""
    key = ("evaluate", user.id)
    if key not in db.info:
        db.info[key] = evaluate(db, user)
    return db.info[key]


@router.get("")
def get_scorecard(family: str = "Partnerships", user: User = Depends(current_user), db: Session = Depends(get_db)):
    prof = ensure_profile(db, user)
    card, feats, reason = scorecard(db, prof, cluster=family)
    if card is None:
        return {"ready": False, "reason": reason}
    left = months_left(prof.target_date or "")
    from ..services import for_family

    ev = for_family(db, _evaluate_once(db, user), family)
    pub = public(card)
    pub["cards"]["you"]["photo"] = prof.photo or None
    pub["cards"]["you"]["name"] = user.name or "You"
    return {
        "ready": True,
        "card": pub,
        "gap_plan": build_gap_plan(card, ev["gap_summary"], left, _months_to_degree(feats)),
        "reference": reference_meta(db, family),
        "months_left": months_left(prof.target_date or ""),
        "reading": {
            "source": feats["source"], "format": feats["format"], "years": feats["YOE_raw"],
            "recent_role": feats["recent_role"], "level_max": LEVEL_NAMES.get(feats["LV_max"]) if feats["LV_max"] is not None else None,
            "level_names": LEVEL_NAMES, "roles": feats["roles"], "evidence": feats["evidence"],
            "achievements": feats["achievements"], "tags": feats["tags"], "team_size_max": feats["team_size_max"],
            "degrees": feats.get("degrees", []), "education_by_target": feats.get("ED_target"),
            "journey": feats.get("journey", []), "ct_basis": feats.get("CT_basis"), "ct_tier_only": feats.get("CT_tier_only"),
            "ai_work": [{"role": s["_label"], **s["ai"]} for s in feats.get("_signals", []) if s.get("ai")],
            "ai_degrees": feats.get("AI_degrees", []), "tk_parts": feats.get("TK_parts", {}),
        },
        "notes": _notes(card, reference_meta(db, family)),
    }


@router.get("/focus")
def get_focus(family: str = "Partnerships", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Plain-language standing, you vs holders per factor, ranked actions with measured effect, and your edge."""
    from sqlalchemy import select

    from ..models import EvidenceSuggestion
    from ..services import profile_view
    from ..v2.focus import build

    prof = ensure_profile(db, user)
    card, feats, reason = scorecard(db, prof, n_boot=300, cluster=family)
    if card is None:
        return {"ready": False, "reason": reason}
    from ..services import for_family

    ev = for_family(db, _evaluate_once(db, user), family)
    left = months_left(prof.target_date or "")
    plan = build_gap_plan(card, ev["gap_summary"], left, _months_to_degree(feats))
    pending = [{"tag": e.tag, "label": e.label, "quote": e.quote, "postings": e.postings}
               for e in db.scalars(select(EvidenceSuggestion).where(EvidenceSuggestion.user_id == user.id,
                                                                    EvidenceSuggestion.status == "pending"))]
    out = build(card, ev, profile_view(prof, feats), plan, pending, left, prof.target_date or "")
    return {"ready": True, **out}



@router.get("/relocation")
def get_relocation(family: str = "Partnerships", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """APAC → US context: which US postings ask for US-market experience or value multi-region scope, measured effect."""
    from ..v2.geo import relocation_view
    from ..v2.service import user_features

    prof = ensure_profile(db, user)
    from ..services import for_family

    return relocation_view(db, prof, user_features(prof, db), for_family(db, _evaluate_once(db, user), family), family)


@router.get("/industry")
def get_industry(family: str = "Partnerships", target: str | None = None, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """Switching industries: you vs holders in the target industry, who switched in and from where, and the gaps."""
    from ..v2.industry import industry_view
    from ..v2.service import user_features

    prof = ensure_profile(db, user)
    from ..services import for_family

    return industry_view(db, prof, user_features(prof, db), for_family(db, _evaluate_once(db, user), family), family, target)


@router.get("/page")
def get_page(family: str = "Partnerships", user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Everything the Scorecard page shows, from one evaluation: the top tier (who they are, what they had when hired),
    your gaps against it (ledger), the score (smaller, with its validation status), the focus plan and your progress."""
    from sqlalchemy import select

    from ..agents.snapshots import progress
    from ..models import EvidenceSuggestion
    from ..services import for_family, profile_view
    from ..v2.focus import build
    from ..v2.gapplan import build_ledger
    from ..v2.service import load_reference, top_tier_profile

    prof = ensure_profile(db, user)
    base = {"family": family, "relocating": bool(prof.relocating), "target_date": prof.target_date or None,
            "progress": progress(db, user.id)}
    card, feats, reason = scorecard(db, prof, cluster=family)
    if card is None:
        return {"ready": False, "reason": reason, "no_peers": reason.startswith("No group of") or reason.startswith("No reference"),
                **base}
    left = months_left(prof.target_date or "")
    ev = for_family(db, _evaluate_once(db, user), family)
    ed = _months_to_degree(feats)
    plan = build_gap_plan(card, ev["gap_summary"], left, ed)
    pending = [{"tag": e.tag, "label": e.label, "quote": e.quote, "postings": e.postings}
               for e in db.scalars(select(EvidenceSuggestion).where(EvidenceSuggestion.user_id == user.id,
                                                                    EvidenceSuggestion.status == "pending"))]
    focus = build(card, ev, profile_view(prof, feats), plan, pending, left, prof.target_date or "")
    meta = reference_meta(db, family)
    ref = load_reference(db, family)
    pub = public(card)
    pub["cards"]["you"]["photo"] = prof.photo or None
    pub["cards"]["you"]["name"] = user.name or "You"
    return {
        "ready": True, **base, "card": pub, "reference": meta, "months_left": left,
        "top_tier": top_tier_profile(ref, card, feats, meta) if ref else None,
        "ledger": build_ledger(card, feats, left, prof.target_date or "", ed),
        "gap_plan": plan, "focus": focus,
        "score_label": VALIDATION_LINE,
        "score_basis": {"n": card["n_reference"], "source": meta.get("source", ""), "as_of": meta.get("as_of", ""),
                        "model_version": _model_version()},
        "reading": {
            "source": feats["source"], "format": feats["format"], "years": feats["YOE_raw"],
            "recent_role": feats["recent_role"], "level_max": LEVEL_NAMES.get(feats["LV_max"]) if feats["LV_max"] is not None else None,
            "level_names": LEVEL_NAMES, "roles": feats["roles"], "evidence": feats["evidence"],
            "achievements": feats["achievements"], "tags": feats["tags"], "team_size_max": feats["team_size_max"],
            "degrees": feats.get("degrees", []), "education_by_target": feats.get("ED_target"),
            "journey": feats.get("journey", []), "ct_basis": feats.get("CT_basis"), "ct_tier_only": feats.get("CT_tier_only"),
            "ai_work": [{"role": s["_label"], **s["ai"]} for s in feats.get("_signals", []) if s.get("ai")],
            "ai_degrees": feats.get("AI_degrees", []), "tk_parts": feats.get("TK_parts", {}),
        },
        "notes": _notes(card, meta),
    }


def _model_version() -> str:
    from ..v2.model import MODEL_VERSION

    return MODEL_VERSION


@router.get("/progress")
def get_progress(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Your stored score snapshots per role family; changes only between snapshots of the same model version."""
    from ..agents.snapshots import progress

    return progress(db, user.id)


class ApproveIn(BaseModel):
    family: str


@router.post("/families/approve")
def approve_family(body: ApproveIn, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Approve all collected holders waiting for one role family; the scorecard for it is rebuilt."""
    from ..agents.coordinator import enqueue
    from ..v2 import families

    out = families.approve_waiting(db, body.family)
    enqueue(db, "rescore", trigger="event", user_id=user.id)
    return out


@router.get("/families")
def list_families(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from ..v2 import families

    return {"families": families.status(db, user), "ready_at": families.READY_AT, "target": families.TARGET}


@router.get("/provisional")
def provisional(family: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from ..services import profile_view
    from ..v2 import families
    from ..v2.service import user_features

    prof = ensure_profile(db, user)
    fam = families.family(db, family, user)
    out = families.provisional(db, _evaluate_once(db, user), profile_view(prof, user_features(prof, db)), fam, user)
    out["holders"] = families.holders(db, fam["key"])
    return out


class FamilyIn(BaseModel):
    name: str


@router.post("/families")
def add_family(body: FamilyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Name any role or position: it becomes a family with a provisional assessment, and holders are requested."""
    from ..v2 import families

    name = body.name.strip()
    if len(name) < 3:
        raise HTTPException(422, "Name the role, e.g. 'Head of Developer Relations'")
    fam = families.family(db, name)  # system view: finds a role anyone has added
    key = fam["key"] if fam["key"].lower() == name.lower() else name
    is_new = fam["key"].lower() != name.lower()
    if is_new:
        quota.charge(db, user, "role_added")  # 429 when the daily allowance is used; admin is exempt
    # A role typed by a non-admin waits for an administrator before holders are collected on the owner's LinkedIn sign-in.
    held = is_new and not user.is_admin
    r = families.request_pool(db, key, user.id, families._custom_pattern(name) if is_new else "", approved=not held)
    if held:
        families.propose_role(db, user, r.family)
    from ..agents.coordinator import enqueue

    run = enqueue(db, "role_added", trigger="role added", user_id=user.id) if is_new else None
    waits = not r.approved
    return {"family": r.family, "status": r.status, "run_id": run.id if run else None,
            "approval": "pending" if waits else "approved",
            "note": ("Added. Postings for this role are being collected now (a few minutes). Role holders are collected after "
                     "an administrator approves this role; until then the page shows a provisional assessment from postings."
                     if waits else
                     "Added. Postings for this role are being collected now (a few minutes); role holders are collected by "
                     "the hourly hire-research task, and the full scorecard appears from 10 holders.")}
