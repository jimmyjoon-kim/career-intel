"""Scoring step (plain code, no model). Computes each user's scorecard and stores it with the model version."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Profile, ScoreSnapshot, User
from ..v2.model import MODEL_VERSION
from ..v2.service import scorecard


def factor_rows(card: dict) -> list[dict]:
    tw = sum(f["weight"] or 0 for f in card["factors"] if f["you_pct"] is not None) or 1
    return [{"factor": f["factor"], "label": f["label"], "percentile": f["you_pct"], "weight": f["weight"],
             "points": round((f["weight"] or 0) * (f["you_pct"] or 0) / tw, 2) if f["you_pct"] is not None else None}
            for f in card["factors"]]


def _take_one(db: Session, user: User, run_id: int | None, family: str) -> ScoreSnapshot | None:
    card, _, _ = scorecard(db, user.profile, n_boot=200, cluster=family)
    if card is None:
        return None
    snap = ScoreSnapshot(user_id=user.id, run_id=run_id, model_version=MODEL_VERSION, score=card["base_score"], family=family,
                         position=card["position"], factors=factor_rows(card))
    db.add(snap)
    return snap


def user_families(db: Session) -> list[str]:
    """Every role family with a peer group (read only). Partnerships first, as before."""
    from ..v2.service import ready_keys

    keys = sorted(ready_keys(db))
    return sorted(keys, key=lambda k: k != "Partnerships")


def take(db: Session, user: User, run_id: int | None, family: str = "Partnerships",
         all_families: bool = True) -> ScoreSnapshot | None:
    """Store a snapshot for `family` and (all_families) for every other family with a peer group, each tagged with the
    model version. Returns the `family` snapshot (None if that family has no peer group), as before."""
    fams = [family] + ([k for k in user_families(db) if k != family] if all_families else [])
    made = {k: _take_one(db, user, run_id, k) for k in fams}
    db.commit()
    return made.get(family)


def run(db: Session, run_id: int | None) -> dict:
    from ..v2 import families

    users = list(db.scalars(select(User).join(Profile)))
    # the scheduled step is where pool requests are reopened (families.status writes); page loads stay read-only
    ready = [f["key"] for f in families.status(db) if f["state"] == "ready"] or ["Partnerships"]
    made = [s for s in (_take_one(db, u, run_id, fam) for u in users for fam in ready) if s]
    db.commit()
    return {"users": len(users), "families": ready, "snapshots": len(made), "model_version": MODEL_VERSION}


def progress(db: Session, user_id: int, limit: int = 12) -> dict:
    """Score and factor history per family. Changes are compared only between snapshots of the same model version;
    when the latest two differ in version, the change is not computed and the reason is given."""
    rows = list(db.scalars(select(ScoreSnapshot).where(ScoreSnapshot.user_id == user_id).order_by(ScoreSnapshot.id)))
    out = []
    for fam in sorted({r.family for r in rows}, key=lambda k: k != "Partnerships"):
        rs = [r for r in rows if r.family == fam][-limit:]
        last = rs[-1]
        same = [r for r in rs[:-1] if r.model_version == last.model_version]
        prev = same[-1] if same else None
        older_versions = sorted({r.model_version for r in rs if r.model_version != last.model_version})
        factors = []
        if prev is not None:
            pf = {f["factor"]: f for f in prev.factors or []}
            for f in last.factors or []:
                p = pf.get(f["factor"]) or {}
                if f.get("percentile") is None and p.get("percentile") is None:
                    continue
                factors.append({"factor": f["factor"], "label": f.get("label"), "before": p.get("percentile"),
                                "after": f.get("percentile"),
                                "change": (round(f["percentile"] - p["percentile"], 1)
                                           if f.get("percentile") is not None and p.get("percentile") is not None else None)})
        out.append({
            "family": fam, "model_version": last.model_version,
            "points": [{"at": r.created_at.isoformat() if r.created_at else None, "score": r.score, "position": r.position,
                        "model_version": r.model_version} for r in rs],
            "latest": {"at": last.created_at.isoformat() if last.created_at else None, "score": last.score},
            "previous": ({"at": prev.created_at.isoformat() if prev.created_at else None, "score": prev.score} if prev else None),
            "change": round(last.score - prev.score, 1) if prev else None,
            "factors": factors,
            "note": ("Only one snapshot on this model version so far; a change appears after the next rescore."
                     if prev is None and not older_versions else
                     f"Earlier snapshots used model {', '.join(older_versions)}; they are not compared with {last.model_version}."
                     if older_versions else None),
        })
    return {"families": out,
            "method": "Snapshots are stored when you rescore and on the weekly run, for every role family with a peer group. "
                      "Only snapshots on the same model version are compared: a model change can move the score without "
                      "any change in your record."}


def previous(db: Session, user_id: int, before_id: int, family: str = "Partnerships") -> ScoreSnapshot | None:
    return db.scalar(select(ScoreSnapshot).where(ScoreSnapshot.user_id == user_id, ScoreSnapshot.id < before_id,
                                                 ScoreSnapshot.family == family)
                     .order_by(ScoreSnapshot.id.desc()))
