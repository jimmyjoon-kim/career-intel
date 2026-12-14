"""B05: three synthetic golden profiles scored against a fixed synthetic comparison group, plus monotonicity probes.
The golden file holds the expected base score of each profile. A score that moves more than 3 points from it fails
CI; to accept an intended move, update tests/golden_scores.json in the same commit as the change and add a row to
ops/model-changelog.md. Synthetic data only: no real person."""
import copy
import json
from pathlib import Path

import pytest

from app.v2.model import Reference, base_scorecard
from app.v2.reader import extract_features, parse_roles

NOW = (2026, 10)
GOLDEN = Path(__file__).with_name("golden_scores.json")
TOLERANCE = 3.0
CVS = {
    "junior": "Partner Manager | Smallco | Jan 2021 – Dec 2025\nManaged partner accounts and channel partners.\n",
    "mid": "Director of Partnerships | Acme | Jan 2018 – Dec 2025\nLed partnerships with publishers and channel partners; business development.\n"
           "Partner Manager | Bigco | Jan 2012 – Dec 2017\nManaged partners.\n",
    "senior": "General Manager | Unity | Jan 2012 – Dec 2025\nManaged the P&L for the advertising and monetization business; "
              "led business development, channel partners; 30 people.\nDirector | Google | Jan 2004 – Dec 2011\nLed partnerships with hyperscaler platforms.\n",
}


def _ref():
    rows = []
    for i in range(20):
        rows.append({"company": f"C{i}", "title": "Head of Partnerships", "YOE": 10 + i % 8, "YOE_raw": 10 + i % 8,
                     "CT": 1 + i % 3, "LV": i % 4, "LV_max": i % 4, "FN": (i % 4) / 3, "DM": (i % 5) / 4, "AC": i % 3,
                     "tags": {"skill_hyperscaler": 1.0 if i % 5 == 0 else 0.0, "func_channel": 1.0 if i % 2 else 0.0}})
    return Reference("Partnerships", rows)


def _features(name):
    roles, _ = parse_roles(CVS[name], NOW)
    return extract_features(roles, now=NOW)


def _score(f):
    return base_scorecard(f, _ref(), months_left=8, n_boot=50)["base_score"]


@pytest.mark.parametrize("name", sorted(CVS))
def test_golden_score_within_tolerance(name):
    expected = json.loads(GOLDEN.read_text())[name]
    got = _score(_features(name))
    assert abs(got - expected) <= TOLERANCE, (
        f"golden profile '{name}' moved {got - expected:+.1f} points ({expected} -> {got}). If intended, update "
        f"tests/golden_scores.json and add a row to ops/model-changelog.md in the same commit.")


def test_golden_order_is_stable():
    s = {n: _score(_features(n)) for n in CVS}
    assert s["junior"] < s["mid"] < s["senior"]


def _probes(f):
    a = copy.deepcopy(f); a["YOE"] += 3
    b = copy.deepcopy(f); b["tags"]["skill_hyperscaler"] = 1.0
    c = copy.deepcopy(f); c["tags"]["func_channel"] = 1.0
    d = copy.deepcopy(f); d["LV"] = f["LV"] + 1; d["LV_max"] = max(d.get("LV_max", 0), d["LV"])
    e = copy.deepcopy(f); e["AC"] = f["AC"] + 1
    return {"more years": a, "hyperscaler tag": b, "channel tag": c, "higher level": d, "more accounts": e}


@pytest.mark.parametrize("name", sorted(CVS))
def test_adding_a_qualifying_factor_never_lowers_the_score(name):
    f = _features(name)
    base = _score(f)
    for label, g in _probes(f).items():
        assert _score(g) >= base - 1e-9, f"{name}: '{label}' lowered the score"
