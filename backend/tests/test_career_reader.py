"""Reader: numeric date formats (finding 5) and whole-name employer matching (finding 4), 2026-12-14.
Synthetic text only; no real person's data."""
import glob
import json
import pathlib
import re

import pytest

from app.v2 import reader
from app.v2.reader import company_context, company_tier, extract_features, parse_roles, reading_changes

NOW = (2026, 12)


@pytest.mark.parametrize("line,start,end", [
    ("03/2016 - 05/2023", (2016, 3), (2023, 5)),
    ("3/2016 – 5/2023", (2016, 3), (2023, 5)),
    ("2016.03 - 2023.05", (2016, 3), (2023, 5)),
    ("2016/03 - 2023/05", (2016, 3), (2023, 5)),
    ("2016-03 – Present", (2016, 3), NOW),
    ("Mar. 2016 - May 2019", (2016, 3), (2019, 5)),
    ("March 2016 to May 2019", (2016, 3), (2019, 5)),
    ("2014 - 2016", (2014, 1), (2016, 12)),
    ("2016년 3월 ~ 2023년 5월", (2016, 3), (2023, 5)),
    ("2019년 ~ 현재", (2019, 1), NOW),
    ("2018년 7월 - 재직 중", (2018, 7), NOW),
    ("03.2016 – 05.2023", (2016, 3), (2023, 5)),
    ("01.2020 - Present", (2020, 1), NOW),
])
def test_date_formats_inline(line, start, end):
    roles, fmt = parse_roles(f"Acme Corp | Director, Partnerships | {line}\n- Led the partner program.\n", NOW)
    assert len(roles) == 1, (line, roles)
    r = roles[0]
    assert (r["start"], r["end"]) == (start, end) and r["company"] == "Acme Corp" and r["title"].startswith("Director")


@pytest.mark.parametrize("line", ["03/2016 - 05/2023", "2016.03 - 2023.05", "2016-03 – Present", "03.2016 – 05.2023",
                                  "2016년 3월 ~ 2023년 5월"])
def test_date_formats_standalone_line(line):
    """A CV laid out like LinkedIn (title, company, then the date line) reads title and company from the lines above."""
    text = f"Director, Partnerships\nAcme Corp\n{line}\n- Led the partner program.\nManager\nBeta Inc\n01/2010 - 02/2016\n"
    roles, _ = parse_roles(text, NOW)
    assert [(r["title"], r["company"]) for r in roles] == [("Director, Partnerships", "Acme Corp"), ("Manager", "Beta Inc")]
    assert roles[0]["start"] == (2016, 3) and roles[1]["months"] == 74


def test_numeric_cv_no_longer_reads_zero_roles():
    cv = "EXPERIENCE\nHead of Sales — Gamma Ltd, Berlin\n04.2017 – 09.2022\n• Led a team of 12 sellers.\n"
    roles, fmt = parse_roles(cv, NOW)
    assert fmt == "cv" and roles[0]["company"] == "Gamma Ltd" and roles[0]["months"] == 66
    assert extract_features(roles, now=NOW)["YOE"] == 5.4


# ---- the English readings must not change ----
def _texts():
    out = [(g["id"], g["text"], tuple(g.get("now", [2026, 10]))) for g in json.loads(pathlib.Path("seed/golden_reader.json").read_text())]
    for f in sorted(glob.glob("tests/test_*.py")):
        if f.endswith("test_career_reader.py"):
            continue
        for i, m in enumerate(re.finditer(r'"""(.*?)"""', pathlib.Path(f).read_text(), re.S)):
            out.append((f"{f}:{i}", m.group(1), (2026, 11)))
    return out


def test_english_reads_unchanged(monkeypatch):
    """Every fixture CV / LinkedIn text reads the same roles, dates, tiers and tags as the reader before 2026-12-14."""
    for name, text, now in _texts():
        new_roles, new_fmt = parse_roles(text, now)
        new = extract_features([dict(r) for r in new_roles], now=now) if new_roles else None
        monkeypatch.setenv("READER_LEGACY", "1")
        old_roles, old_fmt = parse_roles(text, now)
        old = extract_features([dict(r) for r in old_roles], now=now) if old_roles else None
        monkeypatch.delenv("READER_LEGACY")
        assert new_fmt == old_fmt and new_roles == old_roles, name
        if new:
            for k in ("YOE", "LV", "tier", "CT", "FN", "DM", "AC", "tags"):
                assert new[k] == old[k], (name, k)


# ---- employer names ----
def test_whole_name_matching_fixes_false_matches():
    assert company_tier("Unity Health Toronto") == 3 and company_context("Unity Health Toronto") == []
    assert company_tier("Meta Financial Group") == 3
    assert company_tier("Orange County Public Schools") == 3
    assert company_tier("Shell Lake Clinic") == 3
    assert company_tier("Clinton Health Access Initiative") == 3
    # the companies themselves, with legal forms, units and offices
    assert company_tier("Unity Technologies, Seoul") == 2 and company_context("Unity Technologies")
    assert company_tier("Meta Platforms, Inc.") == 1 and company_tier("Meta (Reality Labs)") == 1
    assert company_tier("Amazon Web Services") == 1 and company_tier("Google Korea") == 1
    assert company_tier("Orange Business Services") == 2 and company_tier("Shell") == 2


def _fixture_employers() -> set[str]:
    names: set[str] = set()
    for f in glob.glob("seed/reference_*.json"):
        names |= {r["company"] for r in json.loads(pathlib.Path(f).read_text())["rows"]}
    for c in json.loads(pathlib.Path("seed/industry_cases.json").read_text())["cases"]:
        names |= {c["from"].split(",")[0], c["to"].split(",")[0]}

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("name", "company") and isinstance(v, str):
                    names.add(v)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    for f in ("seed/sector_adtech.json", "seed/sector_ai.json", "seed/ats_boards.json"):
        walk(json.loads(pathlib.Path(f).read_text()))
    for name, text, now in _texts():
        names |= {r["company"] for r in parse_roles(text, now)[0]}
    for f in glob.glob("tests/test_*.py"):
        t = pathlib.Path(f).read_text()
        names |= set(re.findall(r'company_tier\("([^"]+)"', t)) | set(re.findall(r'"company": "([^"]+)"', t))
    import csv
    names |= {r.get("company", "") for r in csv.DictReader(open("seed/postings_2026-10-12.csv", encoding="utf-8"))}
    names -= {"", "Unity Health Toronto", "Meta Financial Group", "Orange County Public Schools", "Shell Lake Clinic",
              "Clinton Health Access Initiative"}
    return names


def test_every_fixture_employer_reads_the_same():
    """Every employer string in the regression fixtures and seed holder files reads the same tier and context as before
    (reader.LEGACY_NAMES lists any string kept on the old reading; it is empty)."""
    names = _fixture_employers()
    assert len(names) > 150
    assert reading_changes(sorted(names)) == []
    assert reader.LEGACY_NAMES == set()


def test_peer_score_unchanged_by_reader_update(monkeypatch):
    """The same profile scores identically under the old and the new reader (seed peer group)."""
    from app.models import Profile
    from app.v2.model import Reference
    from app.v2.service import user_features
    from tests.test_api import EXPERIENCE
    from tests.test_regressions import CV

    data = json.loads(pathlib.Path("seed/reference_partnerships_2026-10-27.json").read_text())
    ref = Reference("Partnerships", [dict(r) for r in data["rows"]])
    from app.v2.model import base_scorecard

    for prof in (Profile(experience_text=EXPERIENCE, tag_matches={}), Profile(cv_text=CV, tag_matches={})):
        new = base_scorecard(user_features(prof), ref, n_boot=0)
        monkeypatch.setenv("READER_LEGACY", "1")
        old = base_scorecard(user_features(prof), ref, n_boot=0)
        monkeypatch.delenv("READER_LEGACY")
        assert new["base_score"] == old["base_score"] and new["position"] == old["position"]
        assert [f["you_value"] for f in new["factors"]] == [f["you_value"] for f in old["factors"]]
