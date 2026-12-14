"""Full-text experience reader (v2).

Reads every role's title, company, dates and description lines, then derives the scoring
factors with the SAME deterministic rules for the user and for every reference holder.
Titles alone never decide function or domain: descriptions are read too, and each matched
phrase is kept as evidence.

Input formats
  1. LinkedIn "Experience" text (copy of the experience page): a standalone date line
     ("Jan 2016 - Mar 2025 · 9 yrs 3 mos") anchors each role; title/company are the lines above.
  2. CV-style text: a date range anywhere on a line ("ironSource | GM | Jan 2016 – Mar 2025").

No age or age proxy is read. No probabilities are produced.
"""

from __future__ import annotations

import os
import re
from datetime import date

# ------------------------------------------------------------------ dates
MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_M = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
# Before 2026-12-14 only these two patterns were read (English month names or years). They are kept unchanged: the new
# numeric forms below are tried only where these do not match, so a CV that read before reads exactly the same.
DATE_RE_EN = re.compile(rf"^((?:{_M} )?\d{{4}}) [-–] ((?:{_M} )?\d{{4}}|Present)(?: · .*)?$")
INLINE_DATE_EN = re.compile(rf"((?:{_M}\s+)?(?:19|20)\d{{2}})\s*(?:[-–—]|to)\s*((?:{_M}\s+)?(?:19|20)\d{{2}}|Present|Current|Now)", re.I)
# Numeric and Korean / European forms (finding 5, 2026-12-14): "03/2016", "3.2016", "2016.03", "2016-03", "2016/03",
# "2016년 3월", "2016년"; ranges joined by -, –, —, ~ or "to"; open end "Present", "Current", "Now", "현재", "재직 중".
_MM = r"(?:0?[1-9]|1[0-2])"
_YY = r"(?:19|20)\d{2}"
_NUM = (rf"(?:{_MM}[/.]{_YY}(?!\d)|{_YY}[./-]{_MM}(?!\d)|{_YY}\s*년(?:\s*{_MM}\s*월)?|"
        rf"(?:{_M}\s+)?{_YY})")
_PRESENT = r"(?:Present|Current|Now|Today|현재|재직\s*중)"
_SEP = r"\s*(?:[-–—~]|to)\s*"
DATE_RE_NUM = re.compile(rf"^({_NUM}){_SEP}({_NUM}|{_PRESENT})(?: · .*)?$", re.I)
INLINE_DATE_NUM = re.compile(rf"(?<![\d./-])({_NUM}){_SEP}({_NUM}|{_PRESENT})(?![\d])", re.I)


def legacy_reader() -> bool:
    """READER_LEGACY=1 restores the reader as it was before 2026-12-14 (English dates only, single-word employer
    matching), so a before / after comparison can be run on live data."""
    return os.environ.get("READER_LEGACY", "") == "1"


class _DateLine:
    """DATE_RE: a standalone date line. The English pattern first; numeric forms only where it does not match."""

    def match(self, ln: str):
        m = DATE_RE_EN.match(ln)
        if m or legacy_reader():
            return m
        return DATE_RE_NUM.match(ln)


class _InlineDate:
    """INLINE_DATE: a date range anywhere on a line. The English pattern first; numeric forms only where it does not match."""

    def search(self, ln: str):
        m = INLINE_DATE_EN.search(ln)
        if m or legacy_reader():
            return m
        return INLINE_DATE_NUM.search(ln)

    def fullmatch(self, ln: str):
        m = INLINE_DATE_EN.fullmatch(ln)
        if m or legacy_reader():
            return m
        return INLINE_DATE_NUM.fullmatch(ln.strip())


DATE_RE = _DateLine()
INLINE_DATE = _InlineDate()
TYPES = r"Full-time|Part-time|Contract|Freelance|Self-employed|Internship|Temporary|Apprenticeship|Seasonal"
TYPE_LINE = re.compile(rf"^({TYPES})$")
CO_TYPE_LINE = re.compile(rf"^(.+?) · ({TYPES})$")
GROUP_DUR = re.compile(rf"^(?:(?:{TYPES}) · )?\d+ (?:yrs?|mos?)(?: \d+ mos?)?$")
TITLE_WORDS = re.compile(
    r"\b(?:director|manager|head|vp|svp|evp|avp|vice[- ]president|president|chief|ceo|cro|coo|cfo|cmo|cto|cpo|cso|lead|"
    r"officer|partner|engineer|consultant|executive|analyst|associate|specialist|founder|co-founder|principal|gm|"
    r"general manager|strategist|coordinator|assistant|intern|advisor|member|producer|representative|scientist|"
    r"architect|planner|supervisor)\b", re.I)
SKIP_LINE = re.compile(r"^(Skills: |Education: |Show all \d|Load more$|(?i:experience|work experience|professional experience)$|Hybrid$|Remote$|On-site$|.* · (Hybrid|Remote|On-site)$|\s*$)")
# A keyword or skills list is not evidence of work done: tags are read from sentences, not from lists.
KEYWORD_LINE = re.compile(r"^\s*(?:keywords?|skills?|core competenc\w+|competenc\w+|technolog\w+|tools?|expertise|"
                          r"areas? of expertise|tags?)\s*[:\-–]", re.I)
_VERB = re.compile(r"\b(?:led|built|managed|grew|launched|drove|owned|ran|created|negotiated|closed|developed|delivered|"
                   r"scaled|established|oversaw|headed|responsible|increased|reduced|signed|secured|directed|founded|"
                   r"expanded|generated|achieved|partnered|worked|served|reported|held|was|is|are|were)\b|\w+(?:ed|ing)\b", re.I)


def keyword_list(line: str) -> bool:
    ln = line or ""
    return bool(KEYWORD_LINE.match(ln)) or (ln.count(",") + ln.count("|") + ln.count("·") >= 5 and not _VERB.search(ln))
CV_PREFIX = "<<CV>> "


def _now() -> tuple[int, int]:
    d = date.today()
    return (d.year, d.month)


def _ym(s: str, now: tuple[int, int]) -> tuple[int, int | None]:
    s = s.strip()
    if s.lower() in ("present", "current", "now", "today") or re.fullmatch(r"현재|재직\s*중", s):
        return now
    m = re.fullmatch(r"((?:19|20)\d{2})\s*년(?:\s*(\d{1,2})\s*월)?", s)  # 2016년 3월 / 2016년
    if m:
        return (int(m.group(1)), int(m.group(2)) if m.group(2) else None)
    m = re.fullmatch(r"(\d{1,2})[/.]((?:19|20)\d{2})", s)  # 03/2016, 03.2016
    if m:
        return (int(m.group(2)), int(m.group(1)))
    m = re.fullmatch(r"((?:19|20)\d{2})[./-](\d{1,2})", s)  # 2016.03, 2016-03, 2016/03
    if m:
        return (int(m.group(1)), int(m.group(2)))
    p = s.replace(".", "").split()
    if len(p) == 2:
        return (int(p[1]), MON[p[0][:3].lower()])
    return (int(p[0]), None)


def months_between(a: tuple[int, int], b: tuple[int, int]) -> int:
    return (b[0] - a[0]) * 12 + (b[1] - a[1])


def _finish(role: dict, now: tuple[int, int]) -> dict:
    s, e = _ym(role["start_raw"], now), _ym(role["end_raw"], now)
    if s[1] is None:
        s = (s[0], 1)
    if e[1] is None:
        e = (e[0], 12) if e[0] < now[0] else now
    role["start"], role["end"] = s, e
    role["months"] = max(0, months_between(s, e)) + 1  # LinkedIn counts months inclusively
    return role


def parse_linkedin(text: str, now: tuple[int, int] | None = None) -> list[dict]:
    now = now or _now()
    L = [ln.rstrip() for ln in text.split("\n") if ln.strip()]
    date_idx = [i for i, ln in enumerate(L) if DATE_RE.match(ln)]
    roles, group = [], None
    for n, i in enumerate(date_idx):
        prev_i = date_idx[n - 1] if n else -1
        for j in range(prev_i + 1, i):
            if j + 1 < i and GROUP_DUR.match(L[j + 1]) and not DATE_RE.match(L[j]) and not TYPE_LINE.match(L[j]):
                group = L[j]
        prev = L[i - 1] if i >= 1 else ""
        prev2 = L[i - 2] if i >= 2 else ""
        emp_type = None
        m = CO_TYPE_LINE.match(prev)
        if m:
            company, title, emp_type = m.group(1), prev2, m.group(2)
            group, tstart = None, i - 2
        elif TYPE_LINE.match(prev):
            emp_type, title, company, tstart = prev, prev2, group or "", i - 2
        elif group:
            if (not TITLE_WORDS.search(prev) and len(prev.split()) <= 4 and TITLE_WORDS.search(prev2)
                    and not DATE_RE.match(prev2)):
                title, company, tstart = prev2, prev, i - 2
            else:
                title, company, tstart = prev, group, i - 1
        else:
            title, company, tstart = prev2, prev, i - 2
            if not prev2 or DATE_RE.match(prev2) or SKIP_LINE.match(prev2):
                title, company, tstart = prev, "", i - 1
        dm = DATE_RE.match(L[i])
        roles.append({"title": title.strip(), "company": company.strip(), "emp_type": emp_type,
                      "start_raw": dm.group(1), "end_raw": dm.group(2), "_date_i": i, "_tstart": tstart})
    for n, r in enumerate(roles):
        stop = roles[n + 1]["_tstart"] if n + 1 < len(roles) else len(L)
        desc = []
        for j in range(r["_date_i"] + 1, stop):
            ln = L[j]
            if SKIP_LINE.match(ln) or GROUP_DUR.match(ln) or (j + 1 < stop and GROUP_DUR.match(L[j + 1])):
                continue
            desc.append(ln)
        r["desc"] = desc
        from .geo import regions

        r["location"] = next((ln.split(" · ")[0] for ln in desc[:2] if len(ln) < 80 and (regions(ln) or ln.endswith("Area"))), "")
        r.pop("_date_i"), r.pop("_tstart")
        _finish(r, now)
    return roles


SECTION = re.compile(r"^(EDUCATION|SKILLS|CERTIFICATIONS|LANGUAGES|AWARDS|PUBLICATIONS|INTERESTS)\b", re.M)


def _experience_section(text: str) -> str:
    m = SECTION.search(text)
    return text[: m.start()] if m else text


def parse_inline(text: str, now: tuple[int, int] | None = None) -> list[dict]:
    """CV-style text: each line carrying a date range starts a role."""
    now = now or _now()
    L = [ln.strip() for ln in text.split("\n") if ln.strip()]
    roles: list[dict] = []
    for i, ln in enumerate(L):
        m = INLINE_DATE.search(ln)
        if not m:
            if roles:
                roles[-1]["desc"].append(ln.lstrip("-•* ").strip())
            continue
        head = (ln[: m.start()] + " " + ln[m.end():]).strip(" |,·—–-()\t")
        parts = [p.strip() for p in re.split(r"\s*[|·,—–]\s*|\s{2,}", head) if p.strip()]
        cv_head, cv_loc = None, ""
        if not parts and i >= 1:
            prev = L[i - 1]
            if roles and roles[-1]["desc"] and roles[-1]["desc"][-1] == prev.lstrip("-•* ").strip():
                roles[-1]["desc"].pop()
            hm = CV_HEAD.match(prev)
            if hm:
                left, right = hm.group(1).strip(), hm.group(2).strip()
                # "Title — Company, Location" (the other common order): the title side carries the title words.
                lt, rt = bool(TITLE_WORDS.search(left.split(",")[0])), bool(TITLE_WORDS.search(right.split(",")[0]))
                if lt and rt:  # both sides carry a title word: the title is the side that reads as a level
                    lt, rt = title_level(left) is not None, title_level(right) is not None and title_level(left) is None
                if lt and not rt:
                    cv_head = (right.split(",")[0].strip(), left)
                    cv_loc = right.split(",", 1)[1].strip() if "," in right else ""
                else:
                    cv_head = (left.split(",")[0].strip(), right)
                    cv_loc = left.split(",", 1)[1].strip() if "," in left else ""
            parts = [p.strip() for p in re.split(r"\s*[|·,—–]\s*", prev) if p.strip()]
        if cv_head:
            company, title = cv_head
        else:
            titled = [p for p in parts if TITLE_WORDS.search(p)]
            title = titled[0] if titled else (parts[0] if parts else "")
            rest = [p for p in parts if p != title]
            # "Director, Partnerships | Salesforce": a function word after the title belongs to the title
            if len(rest) > 1 and FUNCTION_WORD.fullmatch(rest[0]):
                title, rest = f"{title}, {rest[0]}", rest[1:]
            company = rest[0] if rest else ""
        roles.append(_finish({"title": title, "company": company, "emp_type": None, "location": cv_loc,
                              "start_raw": m.group(1), "end_raw": m.group(2), "desc": []}, now))
    return roles


FUNCTION_WORD = re.compile(r"(?:strategic |global |channel |business )?(?:partnerships?|sales|business development|"
                           r"alliances|marketing|growth|operations|product|engineering|strategy|ad sales|monetization)", re.I)


# CV role heading: "Company, Location — Title" (em or en dash with spaces), with the dates on the next line.
CV_HEAD = re.compile(r"^(?![-•*])(.+?)\s+[—–]\s+(.+)$")


def _is_cv(text: str) -> bool:
    """CV format: at least two date-range lines whose previous line is a 'Company — Title' heading."""
    L = [ln.strip() for ln in text.split("\n") if ln.strip()]
    hits = sum(1 for i in range(1, len(L)) if INLINE_DATE.fullmatch(L[i]) and CV_HEAD.match(L[i - 1]))
    return hits >= 1


def _parse_roles(text: str, now: tuple[int, int] | None = None) -> tuple[list[dict], str]:
    if not text or not text.strip():
        return [], "empty"
    if _is_cv(text):
        return parse_inline(_experience_section(text), now), "cv"
    li = parse_linkedin(text, now)
    if li:
        return li, "linkedin"
    return parse_inline(text, now), "inline"


def parse_roles(text: str, now: tuple[int, int] | None = None) -> tuple[list[dict], str]:
    """Roles from CV or LinkedIn text. Keyword and skills lists are dropped from role descriptions: nothing downstream
    (requirement tags, AI / technical signals, ad tech sides, quantified lines) reads evidence from a list."""
    roles, fmt = _parse_roles(text, now)
    for r in roles:
        keep = [k for k, d in enumerate(r.get("desc") or []) if not keyword_list(d)]
        if len(keep) != len(r.get("desc") or []):
            r["desc"] = [r["desc"][k] for k in keep]
            if isinstance(r.get("desc_src"), list) and len(r["desc_src"]) >= (max(keep) + 1 if keep else 0):
                r["desc_src"] = [r["desc_src"][k] for k in keep]
    return roles, fmt


# ------------------------------------------------------------------ rules
EXCL_EVIDENCE = re.compile(r"\bintern\b|internship|\bstudent\b", re.I)  # never counts
EXCL_COUNT = re.compile(r"advis|board member|guest speaker|volunteer|fellow|co organizer|^member\b|career break|^travel$", re.I)
EXCL_TYPES = {"Part-time", "Freelance", "Internship"}
OPERATING = re.compile(r"\b(chief|cro|ceo|coo|cso|cmo|vp|vice president|director|head of|general manager|gm|manager|president)\b", re.I)

# Level bands: 0 IC/Manager, 1 Director, 2 Head / Sr Director / GM, 3 VP, 4 SVP/EVP/MD, 5 C-level
LEVEL = [
    (r"\b(chief|cro|ceo|coo|cso|cmo|cpo|(?<!vice )(?<!vice-)president)\b", 5),
    (r"\b(svp|evp|senior vice president|executive vice president|managing director)\b", 4),
    # A general manager runs a business unit (P&L, multiple functions): VP-equivalent in most companies.
    # Assistant / associate VP is a mid-level title (banking and some enterprises), not a VP.
    (r"\b(avp|assistant vice[- ]president|associate vice[- ]president)\b", 1),
    # Country manager / country head runs a country business: GM band (the single-country rule then reads it one lower).
    (r"\b(vp|vice[- ]president|rvp|general manager|gm|country manager|country head|country lead|country director)\b", 3),
    (r"\b(senior director|sr\.? director|global head|head of|group director)", 2),
    (r"\bdirector\b", 1),
    (r"\b(senior manager|sr\.? manager|lead|principal|consultant|specialist|account executive|manager|associate|analyst|"
     r"engineer|scientist|representative|planner|coordinator|assistant|strategist|producer|officer)\b", 0),
]
LEVEL_NAMES = {0: "Manager / IC", 1: "Director", 2: "Head / Sr Director", 3: "VP / GM", 4: "SVP / MD", 5: "C-level"}
LEVEL_CUES = re.compile(r"\bp&l\b|\bpnl\b|p&l responsib|managed p&l|owned (?:full )?p&l|led [^.]{0,40}(organization|org\b)|"
                        r"\bhead of\b|general manager|business unit|led the [^.]{0,30}business\b", re.I)
STAFF_PHRASES = re.compile(r"office of the (?:ceo|coo|cro|chairman)|chief of staff|business lead to the \w+|aide to|"
                           r"to the (?:ceo|coo|cro|svp|vp)\b", re.I)

TAG_VERSION = 2  # 2: func_demand_side added (holders read earlier have no SG)
TAGPAT = {
    "func_partnerships": r"partnerships?\b|\bpartner (?:program|ecosystem|manage|develop|success|sales|network|strategy)|"
                         r"(?:strategic|channel|technology|platform|business|global|key) partners?\b|alliances?\b",
    "func_bd": r"business development|\bbd\b",
    "func_channel": r"\bchannel (?:sales|partners?|program|strategy|business|team|management|development)|\bchannels? and|"
                    r"reseller|partner sales|\bvar\b|distributor|distribution channel|\bgsi\b|system integrator",
    "func_ad_sales": r"ad sales|advertising sales|media sales|sales\b[^.]{0,30}advertis|advertis[^.]{0,30}\bsales|agency (?:sales|partnerships|relationships)|"
                     r"demand sales|supply sales|publisher sales|revenue (?:from )?advertis|\bupfront|\bquota\b",
    "func_enterprise_sales": r"account executive|enterprise sales|strategic accounts?|named accounts?|\bquota\b|\barr\b|"
                             r"head of sales|vp(?:,)? sales|vice president(?:,)? sales|sales director|regional sales|field sales",
    "func_brand_agency_sales": r"\bagency\b|agencies|brand (?:advertis|partnerships|sales|clients)|holding compan|upfronts?|"
                               r"media buyers?|cpg|client partner",
    "func_supply_side": r"supply[- ]side|\bsupply (?:partners?|partnerships?|sales|team|business)|publishers?\b|mediation|monetiz|"
                        r"monetis|offerwall|\bssp\b|ad inventory|inventory (?:partners?|sales|monetiz)|yield (?:optimi|manage)",
    "func_demand_side": r"demand[- ]side|\bdemand (?:partners?|partnerships?|sales|team|business)|advertisers?\b|user acquisition|"
                        r"\bua\b|\bdsp\b|performance advertis|media buy|(?:ad|advertising|media|creative) agenc(?:y|ies)|"
                        r"agenc(?:y|ies) (?:sales|partnerships?|partners|relationships|holding)|brand (?:advertis|clients|partners)|"
                        r"app marketers?",
    "rev_scale": r"\$\s?\d+(?:\.\d+)?\s?(?:m|mm|b|bn|million|billion)\b|\b\d+(?:\.\d+)?\s?(?:million|billion)\b|"
                 r"(?:seven|eight|nine)[- ]figure|quota attainment|\d{2,3}%\s+(?:of|to)\s+(?:quota|target|plan)",
    "func_growth": r"\bgrowth (?:marketing|team|strategy|product|function|org)|user acquisition|\bua\b|performance marketing|retention|"
                   r"lifecycle|activation|conversion rate|experimentation|a/b test|\bltv\b|\bcac\b|funnel",
    "domain_adtech": r"ad tech|adtech|\bads?\b|advertis|monetiz|monetis|programmatic|\bdsp\b|\bssp\b|mediation|"
                     r"taboola|openx|pubmatic|trade desk|moloco|liftoff|inmobi|stackadapt|liveramp|offerwall|retail media|\bctv\b|media buying",
    "domain_ai": r"\bai\b|\ba\.i\.\b|openai|anthropic|genai|gen ai|generative|\bllm|character\.ai|xai|copilot|gemini|bedrock|"
                 r"machine learning|\bml\b|agentic|ai[- ]powered",
    "domain_saas": r"saas|okta|salesforce|jfrog|datadog|crowdstrike|pandadoc|wiz\b|\bisv|cloud|enterprise software|slack|dropbox|"
                   r"zendesk|asana|hubspot",
    "domain_mobile": r"mobile|\bapp\b|\bapps\b|gaming|games?\b|roblox|epic games|xbox|app store|\bios\b|android|playstation|nintendo|publisher",
    "skill_hyperscaler": r"\baws\b|amazon web services|google cloud|\bgcp\b|azure|hyperscaler|bedrock",
    "skill_govtech": r"government|federal|public sector|\bnavy\b|defense|anduril|national security|\bdod\b|military",
    "skill_0to1_build": r"founder|co-founder|fractional|(?<!to the )(?<!the )\bceo\b|incubat|from scratch|from inception|from the ground up|from zero|"
                        r"first (?:commercial|business development|bd) hire|founding (?:team|member)|launched (?:the )?(?:korea|business|a new|new) |"
                        r"stood up|built (?:and led |and scaled )?(?:the |a )?[^.]{0,30}(?:function|team|program|business|operation)",
}
# Consulting background = worked AT a consulting firm (employer field) or described management/strategy consulting work.
# A "Consultant" job title elsewhere, or a consulting firm named as a client or partner, does not count.
CONSULTING_FIRMS = re.compile(
    r"\b(mckinsey|bain(?! capital)|bcg|boston consulting|deloitte|accenture|pwc|pricewaterhouse|kpmg|ernst & young|\bey\b|ey-parthenon|"
    r"alvarez|oliver wyman|kearney|slalom|booz|l\.e\.k|capgemini|roland berger|strategy&)", re.I)
CONSULTING_WORK = re.compile(r"\b(?:as an?|worked in|career in|years (?:of|in))\s+(?:management|strategy) consult\w*|"
                             r"^(?:management|strategy) consult\w*", re.I)
CONSULTING = "skill_consulting_firm_background"

FUNC_TAGS = ["func_partnerships", "func_bd", "func_channel"]
DOMAIN_TAGS = ["domain_ai", "domain_adtech", "domain_mobile", "domain_saas"]
SCARCE_TAGS = ["skill_hyperscaler", "skill_govtech", CONSULTING, "skill_0to1_build"]  # mobile is not scarce for value
# Role templates: the qualifications a title family carries by default. Applied to every person
# (marked "implied by title"); users review and adjust their own roles.
ROLE_TEMPLATES = [
    ("General manager / business-unit head",
     r"general manager|\bgm\b|managing director|country manager|head of (?:the )?(?:business|country|region|operations)",
     ["team_mgmt", "pnl_ownership", "func_sales_leadership"]),
    ("Chief executive / president", r"\bceo\b|chief executive|(?<!vice )(?<!vice-)president",
     ["team_mgmt", "pnl_ownership", "func_sales_leadership"]),
    ("Chief revenue / commercial officer", r"\bcro\b|chief revenue|chief commercial|chief business|\bcco\b",
     ["team_mgmt", "func_sales_leadership"]),
    ("Vice president", r"vice president|\bvp\b|\bsvp\b|\bevp\b", ["team_mgmt"]),
    ("Sales leader", r"vp,? (?:of )?sales|head of sales|sales director|director,? (?:of )?sales", ["func_sales_leadership"]),
    ("Channel management", r"channel|reseller|distribution", ["func_channel", "func_partnerships"]),
    ("Partner / alliance management", r"partner|alliance", ["func_partnerships"]),
    ("Business development", r"business development|\bbd\b|bizdev", ["func_bd"]),
    ("Founder", r"\bfounder|co-founder|cofounder", ["skill_0to1_build", "team_mgmt"]),
]
ROLE_TEMPLATES = [(n, re.compile(p, re.I), t) for n, p, t in ROLE_TEMPLATES]
# Responsibilities read from description lines.
SCOPE_PAT = {
    "team_mgmt": r"\b(?:led|managed|manage|managing|oversaw|overseeing|built and led|built and managed|leading)\b[^.;]{0,60}"
                 r"\b(?:team|teams|organi[sz]ation|org|department|staff|people|engineers|managers|sales force)\b|direct reports|"
                 r"overseeing (?:business development|account management|operations|sales)|cross-functional team",
    "pnl_ownership": r"p&l|profit and loss|net profit|revenue budget",
    "func_sales_leadership": r"head of sales|sales leadership|led (?:the )?[^.;]{0,30}sales (?:team|organi[sz]ation)|"
                             r"full (?:b2b and b2c )?sales ownership|revenue ownership",
}
TEAM_NUM = re.compile(r"(\d{1,4})\s*\+?\s*(?:business |sales |commercial |engineering |product |operations |account )?"
                      r"(?:people|persons|staff|employees|engineers|product managers|pms?|reports|direct reports|headcount|"
                      r"members|sellers|account managers|managers|business people|fte)\b", re.I)
LARGE_TEAM = 20  # same threshold as the posting taxonomy's "large team" tag

# Employer context from public sources: what the business did, applied to every role at that employer (all people).
# Each entry: (pattern on distinctive names, whole-name aliases, tags, note, url). A distinctive name ("ironsource")
# matches anywhere in the employer field, as before. A name that is also a common word ("unity", "adjust", "mistral")
# matches only as the whole employer name (see employer_is): "Unity Technologies" is Unity, "Unity Health Toronto" is not.
COMPANY_CONTEXT_V2 = [
    (None, ["unity"], ["domain_adtech", "domain_mobile"],
     "Unity Grow Solutions: ads and monetisation for games and apps (Q2 2023 revenue $340M)", "https://wnhub.io/news/engines/item-41442"),
    (r"ironsource", [], ["domain_adtech", "domain_mobile"],
     "ironSource: app monetisation and ad network; NYSE listing June 2021 at $11.1B", "https://en.globes.co.il/en/article-ironsource-to-list-on-nyse-next-week-at-111b-valuation-1001375578"),
    (r"fiksu|bidmind", [], ["domain_adtech", "domain_mobile"],
     "Fiksu: Boston mobile app marketing technology with a programmatic DSP", "https://www.globenewswire.com/news-release/2013/10/30/1033585/0/en/Fiksu-Extends-App-Marketing-Leadership-With-New-Product-Lineup.html"),
    (r"tapjoy|applovin|liftoff|vungle|chartboost|digital turbine|appsflyer|inmobi|moloco|unity ads", ["adjust"],
     ["domain_adtech", "domain_mobile"], "Mobile ad tech company", ""),
    (r"blackberry|research in motion", [], ["domain_mobile"], "BlackBerry: smartphones and mobile software", ""),
    (r"openai|anthropic|hugging ?face|scale ai|character\.ai|\bxai\b", ["cohere", "mistral", "mistral ai", "perplexity", "perplexity ai"],
     ["domain_ai"], "AI model company", ""),
]
# The single-word patterns used before 2026-12-14 (READER_LEGACY=1, and the before / after comparison).
COMPANY_CONTEXT = [
    (r"\bunity\b", ["domain_adtech", "domain_mobile"], COMPANY_CONTEXT_V2[0][3], COMPANY_CONTEXT_V2[0][4]),
    (r"ironsource", ["domain_adtech", "domain_mobile"], COMPANY_CONTEXT_V2[1][3], COMPANY_CONTEXT_V2[1][4]),
    (r"fiksu|bidmind", ["domain_adtech", "domain_mobile"], COMPANY_CONTEXT_V2[2][3], COMPANY_CONTEXT_V2[2][4]),
    (r"tapjoy|applovin|liftoff|vungle|chartboost|digital turbine|appsflyer|\badjust\b|inmobi|moloco|unity ads", ["domain_adtech", "domain_mobile"],
     "Mobile ad tech company", ""),
    (r"blackberry|research in motion", ["domain_mobile"], "BlackBerry: smartphones and mobile software", ""),
    (r"openai|anthropic|cohere|mistral|hugging ?face|scale ai|perplexity|character\.ai|\bxai\b", ["domain_ai"], "AI model company", ""),
]


def company_context(company: str) -> list[tuple[list[str], str, str]]:
    """(tags, note, url) for each context entry this employer matches."""
    n = (company or "").lower()
    if legacy_reader() or n.strip() in LEGACY_NAMES:
        return [(tg, note, url) for pat, tg, note, url in COMPANY_CONTEXT if re.search(pat, n)]
    return [(tg, note, url) for pat, whole, tg, note, url in COMPANY_CONTEXT_V2
            if (pat and re.search(pat, n)) or (whole and employer_is(company, whole))]


SOURCE_ORDER = {"you confirmed": -1, "title": 0, "employer name": 0, "description": 1, "CV": 2, "stated": 3, "implied by title": 4, "employer context": 5}

ALL_TAGS = list(TAGPAT) + [CONSULTING, "team_mgmt", "team_large", "pnl_ownership", "func_sales_leadership"]

ACH_PAT = re.compile(
    r"\$\s?\d|\d+(?:\.\d+)?\s?%|\b(?:[5-9]|six|seven|eight|nine)[- ]figure|"
    r"\b\d{1,4}\+?\s?(?:people|person|direct reports|reports|partners|headcount|employees|members|clients|customers|accounts|"
    r"studios|sellers|team members|professionals|engineers)\b|\b\d+(?:\.\d+)?x\b|\d{2,3}%? of (?:quota|plan|target)|"
    r"quota in excess|\bmulti-billion|\b\d+\s?(?:M|MM|B|bn|k)\b|\b(?:\d{1,3},)+\d{3}\b", re.I)

# ------------------------------------------------------------------ company tier at time of employment
# T1 = top-10 tech by market cap; T2 = >= $10B public or a dated unicorn / Cloud 100; T3 = other.
# Rule-based list; entries are not checked against a dated market-cap table (stated in the UI).
TIER1 = ["meta", "facebook", "oculus", "microsoft", "google", "youtube", "alphabet", "amazon", "aws", "apple", "nvidia",
         "tiktok", "bytedance"]
TIER2 = ["snap", "reddit", "okta", "salesforce", "adobe", "crowdstrike", "palo alto", "uber", "roblox", "discord", "the trade desk",
         "pinterest", "epic games", "moloco", "character.ai", "xai", "writer", "pandadoc", "anduril", "tech mahindra", "nbcuniversal",
         "comcast", "wiz", "jfrog", "sprout", "paramount", "life360", "taboola", "pubmatic", "stackadapt", "openx", "treasure data",
         "initiative", "ipg", "jiostar", "playfly", "captivate", "oracle", "ibm", "electronic arts", "verizon", "shell", "chase",
         "jpmorgan", "directv", "warnermedia", "own company", "lacework", "mediahub", "nike", "disney", "visa", "american express",
         "wells fargo", "slack", "dropbox", "zendesk", "asana", "linkedin", "tata consultancy", "wolters kluwer", "blackberry",
         "unity", "ironsource", "magic leap", "peloton", "netapp", "orange", "deutsche bank", "blackrock", "cbs", "viacom", "omd",
         "emc", "vmware", "pure storage", "openai", "anthropic", "databricks", "stripe", "autodesk", "intel", "cisco", "samsung"]
STRICT_KEEP_T2 = ["salesforce", "adobe", "crowdstrike", "palo alto", "uber", "roblox", "the trade desk", "pinterest", "nbcuniversal",
                  "comcast", "oracle", "ibm", "electronic arts", "verizon", "shell", "chase", "jpmorgan", "nike", "disney", "visa",
                  "american express", "wells fargo", "linkedin", "tata consultancy", "deutsche bank", "blackrock", "orange",
                  "openai", "anthropic", "databricks", "stripe", "autodesk", "intel", "cisco", "samsung", "vmware"]
T3_FORCE = ["self-employed", "various startups", "freelance", "independent", "fractional"]


def _has_word(name: str, keys: list[str]) -> bool:
    """Before 2026-12-14: a key anywhere in the name as a word ("Unity Health Toronto" read as Unity)."""
    return any(re.search(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])", name) for k in keys)


# ---- whole-name employer matching (finding 4, 2026-12-14) ----
# Keys that are also common words or other organizations' names match only as the whole employer name: the name
# starts with the key and the rest is a legal form, a generic corporate word, a place, or one of the key's own unit
# names (e.g. "Amazon Web Services", "Meta Platforms, Inc.", "Unity Technologies", "Google Korea"). All other keys are
# distinctive brand names and keep matching anywhere in the employer field, exactly as before.
AMBIGUOUS = {"meta", "apple", "amazon", "unity", "snap", "shell", "orange", "visa", "chase", "writer", "initiative",
             "captivate", "sprout", "slack", "discord", "wiz", "own company", "ipg", "omd", "cbs", "emc", "paramount",
             "nike", "adjust", "cohere", "mistral", "mistral ai", "perplexity", "perplexity ai", "oracle", "intel"}
GENERIC_WORDS = {
    "inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co", "company", "plc", "gmbh", "ag", "sa",
    "s.a", "bv", "nv", "kk", "k.k", "pte", "pty", "lp", "llp", "srl", "ab", "oy", "se", "spa", "holdings", "holding",
    "group", "technologies", "technology", "tech", "software", "labs", "platforms", "systems", "international",
    "global", "worldwide", "&", "and", "the", "of",
    # places (a country, region or city office of the same company)
    "korea", "south", "japan", "china", "taiwan", "india", "singapore", "vietnam", "thailand", "indonesia",
    "philippines", "malaysia", "australia", "new", "zealand", "germany", "france", "uk", "united", "kingdom", "states",
    "ireland", "spain", "italy", "netherlands", "israel", "brazil", "mexico", "canada", "us", "usa", "america",
    "americas", "north", "latin", "latam", "europe", "emea", "apac", "asia", "pacific", "hong", "kong", "seoul",
    "tokyo", "london", "dublin", "sydney", "beijing", "shanghai", "shenzhen", "bangalore", "york", "san", "francisco",
    "seattle", "mountain", "view", "cupertino", "redwood", "city", "region", "office", "branch",
}
UNIT_WORDS = {
    "amazon": {"web", "services", "aws", "ads", "advertising", "music", "prime", "video", "games", "game", "studios",
               "devices", "business", "lab126", "agi", "kuiper", "pay", "fresh", "alexa", "marketplace", "retail", ".com", "com"},
    "meta": {"platforms", "reality", "labs", "ads", "ai", "superintelligence", "fair"},
    "apple": {"music", "tv", "pay", "retail", "services", "ads", "search"},
    "unity": {"ads", "grow", "solutions", "gaming", "services", "korea"},
    "snap": {"snapchat"},
    "shell": {"oil", "energy", "trading", "chemicals", "upstream", "downstream"},
    "orange": {"business", "services", "s.a"},
    "chase": {"bank"},
    "initiative": {"media"},
    "sprout": {"social"},
    "ipg": {"mediabrands"},
    "cbs": {"interactive", "news", "sports", "television", "studios"},
    "paramount": {"pictures", "plus", "streaming", "advertising", "games", "studio", "studios", "media", "networks"},
    "oracle": {"cloud", "infrastructure", "netsuite", "health", "advertising", "financial", "services", "america"},
    "intel": {"capital", "labs"},
    "nike": set(),
    "mistral": {"ai"},
    "perplexity": {"ai"},
    "cohere": {"ai"},
}
_SEG_SPLIT = re.compile(r"\s+[-–—|·]\s+|,|;|\s/\s|:")


def _name_segments(name: str) -> list[list[str]]:
    """The employer name and each alias in parentheses ("Xumo (Comcast/Charter)" -> xumo, comcast, charter), each cut at
    the first separator ("Unity Technologies, Seoul" -> unity technologies), as word lists."""
    n = (name or "").lower().replace("’", "'")
    alts = re.findall(r"\(([^)]*)\)", n)
    main = re.sub(r"\([^)]*\)", " ", n)
    out = []
    for part in [main] + [a for x in alts for a in re.split(r"[/,]", x)]:
        seg = _SEG_SPLIT.split(part)[0] if part.strip() else ""
        seg = re.sub(r"\.com\b", " .com", seg)
        words = [w for w in re.split(r"[^a-z0-9.&+'-]+", seg) if w and w not in ("-", ".")]
        words = [w.strip(".") if w not in (".com", "s.a", "k.k") else w for w in words]
        if words and words[0] == "the":
            words = words[1:]
        if words:
            out.append(words)
    return out


def employer_is(name: str, keys: list[str]) -> bool:
    """True when the employer name is one of these companies as a whole name (with its own units and offices)."""
    for words in _name_segments(name):
        for k in keys:
            kw = [w for w in k.lower().split() if w != "the"]
            if words[: len(kw)] != kw:
                continue
            allowed = GENERIC_WORDS | UNIT_WORDS.get(k, set())
            if all(w in allowed or w.isdigit() for w in words[len(kw):]):
                return True
    return False


def _has(name: str, keys: list[str]) -> bool:
    """Distinctive keys: anywhere in the name as a word (as before). Ambiguous keys: only as the whole employer name."""
    if legacy_reader() or name.strip() in LEGACY_NAMES:
        return _has_word(name, keys)
    plain = [k for k in keys if k not in AMBIGUOUS]
    whole = [k for k in keys if k in AMBIGUOUS]
    return _has_word(name, plain) or (bool(whole) and employer_is(name, whole))


# Employer strings found in the fixtures whose reading would change under whole-name matching but are kept on the old
# reading (none so far; see tests/test_career_reader.py). Lower case.
LEGACY_NAMES: set[str] = set()


def company_tier(name: str, strict: bool = False) -> int:
    n = (name or "").lower().strip()
    if not n or _has(n, T3_FORCE):
        return 3
    if _has(n, TIER1):
        return 1
    if _has(n, TIER2):
        if strict and not _has(n, STRICT_KEEP_T2):
            return 3
        return 2
    return 3


def company_tier_legacy(name: str, strict: bool = False) -> int:
    """The tier as read before 2026-12-14 (single-word matching), for before / after comparisons."""
    n = (name or "").lower().strip()
    if not n or _has_word(n, T3_FORCE):
        return 3
    if _has_word(n, TIER1):
        return 1
    if _has_word(n, TIER2):
        if strict and not _has_word(n, STRICT_KEEP_T2):
            return 3
        return 2
    return 3


def company_context_legacy(company: str) -> list[str]:
    n = (company or "").lower()
    return sorted({t for pat, tg, _, _ in COMPANY_CONTEXT if re.search(pat, n) for t in tg})


def reading_changes(names: list[str]) -> list[dict]:
    """Employer strings whose tier or context differs between the old single-word and the whole-name matching."""
    out = []
    for nm in sorted(set(names)):
        old_t, new_t = company_tier_legacy(nm), company_tier(nm)
        old_c = company_context_legacy(nm)
        new_c = sorted({t for tg, _, _ in company_context(nm) for t in tg})
        if old_t != new_t or old_c != new_c:
            out.append({"name": nm, "tier_before": old_t, "tier_after": new_t, "context_before": old_c, "context_after": new_c})
    return out


def title_level(t: str) -> int | None:
    t = STAFF_PHRASES.sub("", (t or "").lower())  # staff-to-executive phrases do not confer the executive's band
    for pat, lv in LEVEL:
        if re.search(pat, t):
            return lv
    return None


COUNTRY_SCOPE = re.compile(r"\b(korea|japan|china|taiwan|india|singapore|vietnam|thailand|indonesia|philippines|malaysia|"
                           r"australia|germany|france|uk|united kingdom|spain|italy|brazil|mexico|canada|country)\b", re.I)
INTERIM = re.compile(r"\b(interim|acting|fractional)\b", re.I)


def role_level(r: dict) -> tuple[int | None, str | None]:
    """Title band, raised to Head by stated leadership cues; one band lower for interim/acting/fractional titles and for
    VP-and-above titles scoped to a single country (same rule for everyone)."""
    lv = title_level(r["title"])
    cue = LEVEL_CUES.search(" ".join(r["desc"]))
    note = None
    if cue and (lv is None or lv < 2):
        lv, note = 2, cue.group(0)
    if lv is not None and INTERIM.search(r["title"]):
        lv, note = max(0, lv - 1), "interim title read one band lower"
    if lv is not None and lv >= 3 and COUNTRY_SCOPE.search(r["title"]) and not re.search(r"apac|asia|emea|global|region", r["title"], re.I):
        lv, note = lv - 1, "single-country scope read one band lower"
    return lv, note


def _label(r: dict) -> str:
    return f'{r["title"]} @ {r["company"]} ({r["start_raw"]}–{r["end_raw"]})'


def _line_src(line: str) -> tuple[str, str]:
    if line.startswith(CV_PREFIX):
        return line[len(CV_PREFIX):], "CV"
    if line.lower().startswith("scope:"):
        return line[6:].strip(), "stated"
    return line, "description"


def team_size(lines: list[str]) -> tuple[int, str]:
    """Largest team stated on one line (numbers on the same line are added: '15 business people and 20+ engineers')."""
    best, best_line = 0, ""
    for ln in lines:
        n = sum(int(m.group(1)) for m in TEAM_NUM.finditer(ln))
        if n > best:
            best, best_line = n, ln
    return best, best_line


def find_review(overrides: dict | None, r: dict) -> dict:
    """Your review for this role. Falls back to a review saved under an older reading of the same role
    (same start date, same company at the start of the saved name), so a reader fix never drops your confirmations."""
    if not overrides:
        return {}
    ov = overrides.get(role_key(r))
    if ov is not None:
        return ov
    co, start = r["company"].strip().lower(), r["start_raw"]
    cands = [v for k, v in overrides.items()
             if k.rsplit("|", 1)[-1] == start and co and k.split("|", 1)[0].startswith(co)]
    return cands[0] if len(cands) == 1 else {}


def role_key(r: dict) -> str:
    return f'{r["company"].strip().lower()}|{r["title"].strip().lower()}|{r["start_raw"]}'


def extract_features(roles: list[dict], *, destination_company: str | None = None, use_cv_lines: bool = True,
                     min_months: int = 12, strict_tier: bool = False, now: tuple[int, int] | None = None,
                     overrides: dict | None = None) -> dict:
    """Factor values from parsed roles. Same rules for everyone."""
    now = now or _now()
    evidence, counted, ev_roles = [], [], []
    for r in roles:
        pairs = [_line_src(d) for d in r["desc"] if use_cv_lines or not d.startswith(CV_PREFIX)]
        r = dict(r, desc=[t for t, _ in pairs], desc_src=[src for _, src in pairs])
        if EXCL_EVIDENCE.search(r["title"]):
            continue
        if destination_company and r["start"] >= (now[0], 1) and \
                destination_company.lower().split()[0].strip("(),") in (r["company"] + " " + r["title"]).lower():
            continue  # the seat a holder was hired into does not count toward their own record
        ev_roles.append(r)
        if r["emp_type"] in EXCL_TYPES or (EXCL_COUNT.search(r["title"]) and not OPERATING.search(r["title"])):
            continue  # advisory / board / part-time roles: evidence only
        counted.append(r)

    spans = sorted((r["start"], r["end"]) for r in counted)
    total, cur = 0, None
    for s, e in spans:
        if cur is None or s > cur[1]:
            if cur:
                total += months_between(cur[0], cur[1])
            cur = [s, e]
        else:
            cur[1] = max(cur[1], e)
    if cur:
        total += months_between(cur[0], cur[1])
    yoe = round(total / 12, 1)

    for r in counted:
        r["level"], r["level_cue"] = role_level(r)
    long = [r for r in counted if r["months"] >= min_months and r["level"] is not None]
    recent = max(long, key=lambda r: (r["end"], r["start"])) if long else None
    level_max = max((r["level"] for r in long), default=None)
    tier = company_tier(recent["company"], strict_tier) if recent else None

    tags = {t: 0.0 for t in ALL_TAGS}
    best_team = (0, "", "")
    for r in ev_roles:
        w = 1.0 if months_between(r["end"], now) <= 96 else 0.5  # evidence older than 8 years counts half
        ctx = company_context(r["company"])
        segs = [("title", r["title"]), ("employer name", r["company"])] + \
            [(s_, d_) for s_, d_ in zip(r["desc_src"], r["desc"]) if not keyword_list(d_)]
        found: dict[str, tuple[str, str]] = {}

        def hit(tag, src, phrase):
            if tag not in found or SOURCE_ORDER[src] < SOURCE_ORDER[found[tag][0]]:
                found[tag] = (src, phrase)

        for t, pat in {**TAGPAT, **SCOPE_PAT}.items():
            for src, text in segs:
                m = re.search(pat, text.lower())
                if m:
                    hit(t, src, m.group(0))
                    break
        cm = CONSULTING_FIRMS.search(r["company"])
        if cm:
            hit(CONSULTING, "employer name", r["company"])
        else:
            for src, text in segs[2:]:
                m = CONSULTING_WORK.search(text)
                if m:
                    hit(CONSULTING, src, m.group(0))
                    break
        families = []
        clean_title = STAFF_PHRASES.sub("", r["title"].lower())
        for name, rx, implied in ROLE_TEMPLATES:
            m = rx.search(clean_title)
            if m:
                families.append(name)
                for t in implied:
                    hit(t, "implied by title", f"{name} template")
        for tg, note, url in ctx:
            for t in tg:
                hit(t, "employer context", note)
        size, size_line = team_size(r["desc"])
        size_src = r["desc_src"][r["desc"].index(size_line)] if size else ""
        auto_size = size
        if size >= 2:
            hit("team_mgmt", size_src, size_line[:120])
            if size >= LARGE_TEAM:
                hit("team_large", size_src, size_line[:120])
        auto = {t: {"source": src, "phrase": phrase} for t, (src, phrase) in found.items()}
        # Your review of this role: confirmed values replace the automatic reading.
        ov = find_review(overrides, r)
        values = {t: 1.0 for t in found}
        if ov.get("team_size") is not None:
            size, size_src = int(ov["team_size"]), "you confirmed"
            for t, ok in (("team_mgmt", size >= 2), ("team_large", size >= LARGE_TEAM)):
                if ok:
                    found[t], values[t] = ("you confirmed", f"team of {size}"), 1.0
        for t, v in (ov.get("tags") or {}).items():
            if t not in ALL_TAGS or v is None:
                continue
            if float(v) <= 0:
                found.pop(t, None)
                values.pop(t, None)
            else:
                found[t], values[t] = ("you confirmed", "confirmed in role review"), min(1.0, float(v))
        if size >= 2 and size > best_team[0]:
            best_team = (size, _label(r), size_src)
        for t, (src, phrase) in found.items():
            evidence.append({"tag": t, "weight": w * values[t], "role": _label(r), "source": src, "phrase": phrase,
                             "url": next((u for tg, n, u in ctx if n == phrase), "")})
            tags[t] = max(tags[t], w * values[t])
        r["review"] = {"key": role_key(r), "families": families, "auto": auto, "auto_team_size": auto_size or None,
                       "final": {t: values[t] for t in found}, "team_size": size or None,
                       "reviewed": bool(ov.get("confirmed")), "recency_weight": w}

    from .signals import role_signals

    signals = []
    for r in ev_roles:
        sg = role_signals(r, now)
        sg.update(_end=r["end"], _tier=company_tier(r["company"], strict_tier), _label=_label(r))
        signals.append(sg)

    ach = []
    for r in ev_roles:
        for d in r["desc"]:
            m = ACH_PAT.search(d)
            if m:
                ach.append({"role": f'{r["title"]} @ {r["company"]}', "line": d[:200], "match": m.group(0)})

    return {
        "YOE": min(yoe, 30.0), "YOE_raw": yoe,
        "CT": {1: 3, 2: 2, 3: 1}[tier] if tier else None, "tier": tier,
        "LV": recent["level"] if recent else None, "LV_max": level_max,
        "FN": sum(tags[t] for t in FUNC_TAGS) / len(FUNC_TAGS),
        "DM": sum(tags[t] for t in DOMAIN_TAGS) / len(DOMAIN_TAGS),
        "AC": len(ach), "tags": tags, "evidence": evidence, "achievements": ach, "_signals": signals,
        "team_size_max": {"size": best_team[0], "role": best_team[1], "source": best_team[2]} if best_team[0] else None,
        "recent_role": ({"title": recent["title"], "company": recent["company"], "start": recent["start_raw"],
                         "end": recent["end_raw"], "months": recent["months"], "level": recent["level"],
                         "level_cue": recent["level_cue"], "tier": tier} if recent else None),
        "roles": [{"title": r["title"], "company": r["company"], "start": r["start_raw"], "end": r["end_raw"],
                   "months": r["months"], "level": r.get("level"), "counted": r in counted,
                   "tier": company_tier(r["company"], strict_tier), "sources": r.get("sources", ["cv"]), **r["review"]} for r in ev_roles],
    }


# ------------------------------------------------------------------ education
# Degree level: 1 bachelor, 2 master / MBA / JD, 3 doctorate. Certificates, executive education and
# coursework without a degree do not count. Only the degree level is scored (no school, no graduation year).
DEG3 = re.compile(r"\bph\.?d\b|doctor of philosophy|\bdphil\b|doctorate", re.I)
DEG2 = re.compile(r"\bmaster|\bm\.?sc?\b|\bm\.?s\.|\bmba\b|\bemba\b|executive mba|\bm\.?a\.?\b|\bmeng\b|\bj\.?d\.?\b|juris doctor|\bllm\b", re.I)
DEG1 = re.compile(r"\bbachelor|\bb\.?sc?\b|\bb\.?s\.|\bb\.?a\.?\b|\bbba\b|\bb\.?e\.?\b|\bbeng\b|\bbse\b|undergraduate", re.I)
TECH_DEG = re.compile(r"engineer|computer|information systems|information technolog|\bai\b|artificial intelligence|machine learning|data science|physics|mathemat", re.I)
_DATE = re.compile(rf"(?:({_M})\s+)?((?:19|20)\d{{2}})")


def parse_education(text: str, now: tuple[int, int] | None = None) -> dict:
    """Reads 'Education:' lines (entries separated by ';'). Entries ending after today are in progress."""
    now = now or _now()
    degrees = []
    for line in (text or "").splitlines():
        if not line.strip().lower().startswith("education:"):
            continue
        for part in line.split(":", 1)[1].split(";"):
            part = part.strip()
            if not part:
                continue
            lvl = 3 if DEG3.search(part) else 2 if DEG2.search(part) else 1 if DEG1.search(part) else None
            if lvl is None:
                continue
            dates = list(_DATE.finditer(part))
            end = None
            if dates:
                m = dates[-1]
                end = (int(m.group(2)), MON[m.group(1)[:3].lower()] if m.group(1) else 12)
            in_progress = bool(re.search(r"in progress|expected|candidate", part, re.I)) or (end is not None and end > now)
            degrees.append({"text": part[:160], "level": lvl, "end": f"{end[0]}-{end[1]:02d}" if end else None,
                            "in_progress": in_progress, "technical": bool(TECH_DEG.search(part)),
                            "mba": bool(re.search(r"\bmba\b|\bemba\b|business administration", part, re.I)) and lvl == 2})
    if not degrees:
        degrees = _cv_education(text, now)
    done = [d["level"] for d in degrees if not d["in_progress"]]
    return {"degrees": degrees, "ED": max(done) if done else None,
            "technical": any(d["technical"] and not d["in_progress"] for d in degrees)}


def _cv_education(text: str, now: tuple[int, int]) -> list[dict]:
    """CV 'EDUCATION' section: 'School — Degree' lines, each followed by a year or 'Expected Month Year' line."""
    m = re.search(r"^EDUCATION\b.*$", text or "", re.M)
    if not m:
        return []
    body = text[m.end():]
    nxt = re.search(r"^(SKILLS|CERTIFICATIONS|LANGUAGES|AWARDS|PUBLICATIONS|INTERESTS|EXPERIENCE)\b", body, re.M)
    L = [ln.strip() for ln in (body[: nxt.start()] if nxt else body).splitlines() if ln.strip()]
    out = []
    for i, ln in enumerate(L):
        hm = CV_HEAD.match(ln)
        deg = hm.group(2) if hm else ln  # the degree is after the dash; "Boston, MA" must not read as a master's
        lvl = 3 if DEG3.search(deg) else 2 if DEG2.search(deg) else 1 if DEG1.search(deg) else None
        if lvl is None:
            continue
        nxt_ln = L[i + 1] if i + 1 < len(L) else ""
        dates = list(_DATE.finditer(nxt_ln if _DATE.search(nxt_ln) and not DEG1.search(nxt_ln) else ln))
        end = None
        if dates:
            d = dates[-1]
            end = (int(d.group(2)), MON[d.group(1)[:3].lower()] if d.group(1) else 12)
        in_progress = bool(re.search(r"in progress|expected|candidate", nxt_ln + " " + ln, re.I)) or (end is not None and end > now)
        out.append({"text": ln[:160], "level": lvl, "end": f"{end[0]}-{end[1]:02d}" if end else None, "in_progress": in_progress,
                    "technical": bool(TECH_DEG.search(deg)),
                    "mba": bool(re.search(r"\bmba\b|\bemba\b|business administration", deg, re.I)) and lvl == 2})
    return out


def education_by(degrees: list[dict], ym: str) -> int | None:
    """Highest level completed by a YYYY-MM date (in-progress degrees count once their end date has passed)."""
    lv = [d["level"] for d in degrees if not d["in_progress"] or (d["end"] and d["end"] <= ym)]
    return max(lv) if lv else None


# ------------------------------------------------------------------ CV + LinkedIn
def _co(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower().split("(")[0])


def _same_company(a: str, b: str) -> bool:
    x, y = _co(a), _co(b)
    return bool(x and y) and (x.startswith(y) or y.startswith(x))


def _norm_line(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def merge_roles(primary: list[dict], extra: list[dict]) -> tuple[list[dict], dict]:
    """Your CV / experience text stays the base (its titles, dates and your role reviews are kept). Each LinkedIn role is
    matched to a base role at the same company starting within 3 months, or lying inside a base role's dates at that
    company; its description lines are added where new. Unmatched LinkedIn roles (not covered by the base) are added."""
    out = [dict(r, desc=list(r.get("desc") or []), sources=["cv"]) for r in primary]
    stats = {"matched": 0, "added": 0, "lines_added": 0}
    for e in extra:
        host = next((r for r in out if "cv" in r["sources"] and _same_company(r["company"], e["company"])
                     and abs(months_between(r["start"], e["start"])) <= 3), None)
        if host is None:
            host = next((r for r in out if "cv" in r["sources"] and _same_company(r["company"], e["company"])
                         and r["start"] <= e["start"] and e["end"] <= r["end"]), None)
        if host is None:
            out.append(dict(e, desc=list(e.get("desc") or []), sources=["linkedin"]))
            stats["added"] += 1
            continue
        seen = {_norm_line(x) for x in host["desc"]}
        new = [x for x in e.get("desc") or [] if _norm_line(x) and _norm_line(x) not in seen]
        if e["title"].strip().lower() != host["title"].strip().lower() and new:
            new = [f"({e['title']}, {e['start_raw']} - {e['end_raw']})"] + new
        host["desc"] += new
        if "linkedin" not in host["sources"]:
            host["sources"].append("linkedin")
        stats["matched"] += 1
        stats["lines_added"] += len(new)
    out.sort(key=lambda r: r["start"], reverse=True)
    return out, stats


def merge_education(a: dict, b: dict) -> dict:
    degrees = list(a["degrees"])
    for d in b["degrees"]:
        if not any(x["level"] == d["level"] and (x["end"] or "")[:4] == (d["end"] or "")[:4] for x in degrees):
            degrees.append(d)
    done = [d["level"] for d in degrees if not d["in_progress"]]
    return {"degrees": degrees, "ED": max(done) if done else None,
            "technical": any(d["technical"] and not d["in_progress"] for d in degrees)}
