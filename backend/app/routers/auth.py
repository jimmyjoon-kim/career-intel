import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import Profile, User
from ..schemas import LoginIn, SignupIn, TokenOut
from ..security import create_token, current_user, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

WINDOW = 15 * 60
_fails: dict[str, deque] = {}


def _recent(key: str) -> deque:
    q = _fails.setdefault(key, deque())
    while q and q[0] < time.time() - WINDOW:
        q.popleft()
    return q


def client_ip(request: Request) -> str:
    """The caller's address. Behind the reverse proxy the last X-Forwarded-For entry is the one the proxy added."""
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[-1].strip() or "unknown"
    return request.client.host if request.client else "unknown"


def _locked(email: str, ip: str) -> bool:
    """Locks are per email and per address only; one person's failures never lock anyone else out."""
    n = get_settings().login_max_failures
    return len(_recent(email)) >= n or len(_recent("ip:" + ip)) >= n * 10


def _fail(email: str, ip: str) -> None:
    now = time.time()
    _recent(email).append(now)
    _recent("ip:" + ip).append(now)


def _codes() -> set[str]:
    return {c.strip() for c in get_settings().invite_codes.split(",") if c.strip()}


def signup_open(db: Session) -> bool:
    return get_settings().allow_signup or bool(_codes()) or db.scalar(select(func.count(User.id))) == 0


def invite_required(db: Session) -> bool:
    return not get_settings().allow_signup and bool(_codes()) and db.scalar(select(func.count(User.id))) > 0


@router.get("/config")
def auth_config(db: Session = Depends(get_db)):
    return {"signup_open": signup_open(db), "invite_required": invite_required(db)}


def user_dict(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "is_admin": u.is_admin}


@router.post("/signup", response_model=TokenOut)
def signup(body: SignupIn, request: Request, db: Session = Depends(get_db)):
    email = body.email.lower()
    ip = client_ip(request)
    if not signup_open(db):
        raise HTTPException(403, "Sign-up is closed. Ask the administrator for an account.")
    if invite_required(db) and body.invite_code.strip() not in _codes():
        _fail("signup:" + email, ip)
        if _locked("signup:" + email, ip):
            raise HTTPException(429, "Too many attempts. Try again in 15 minutes.")
        raise HTTPException(403, "Invalid invite code")
    if db.scalar(select(User).where(func.lower(User.email) == email)):
        raise HTTPException(409, "An account with this email already exists")
    is_first = db.scalar(select(func.count(User.id))) == 0
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        name=body.name.strip(),
        is_admin=is_first or email in get_settings().admin_email_set,
    )
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id))
    db.commit()
    return {"token": create_token(user.id), "user": user_dict(user)}


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    email = body.email.lower()
    ip = client_ip(request)
    if _locked(email, ip):
        raise HTTPException(429, "Too many failed sign-in attempts. Try again in 15 minutes.")
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if not user or not verify_password(body.password, user.password_hash):
        _fail(email, ip)
        raise HTTPException(401, "Incorrect email or password")
    _recent(email).clear()
    return {"token": create_token(user.id), "user": user_dict(user)}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_dict(user)


@router.delete("/me")
def delete_account(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Deletes your account and everything stored for it (profile, CV, LinkedIn import, scores, questions)."""
    if user.is_admin and db.scalar(select(func.count(User.id)).where(User.is_admin.is_(True))) <= 1:
        raise HTTPException(409, "The only administrator account cannot be deleted here.")
    from ..models import PoolRequest, Proposal, UserAction
    from ..v2.families import FAMILIES

    built_in = {f["key"].lower() for f in FAMILIES}
    for r in list(db.scalars(select(PoolRequest))):
        shared = [i for i in (r.shared_with or []) if i != user.id]
        if r.user_id == user.id:
            if r.family.lower() in built_in:
                r.user_id = None  # a built-in group stays; only the link to the person goes
            elif shared:  # someone else typed the same role: it stays for them
                r.user_id, r.shared_with = shared[0], shared[1:]
            else:
                db.delete(r)  # a custom role only this person created
        elif user.id in (r.shared_with or []):
            r.shared_with = shared
    db.flush()
    for p in list(db.scalars(select(Proposal).where(Proposal.kind == "role_family", Proposal.status == "pending"))):
        fam = (p.payload or {}).get("family", "")
        req = db.scalar(select(PoolRequest).where(func.lower(PoolRequest.family) == fam.lower()))
        if req is None:
            db.delete(p)  # the role went with its only creator
        elif (p.payload or {}).get("user_id") == user.id:
            p.payload = {**p.payload, "user_id": req.user_id}
    for a in list(db.scalars(select(UserAction).where(UserAction.user_id == user.id))):
        db.delete(a)
    db.delete(user)
    db.commit()
    # The request files the research task reads must not keep this person's link or role.
    from ..agents.inbox import write_profile_requests
    from ..v2.families import write_requests_file

    write_profile_requests(db)
    write_requests_file(db)
    return {"deleted": True}
