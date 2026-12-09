"""Map screens: reasons from the model's own pick (not from "standing on" win chances), the route plan, the drawing.

Run: python -B -m pytest -q tests
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from conftest import ROOT  # noqa: F401  (puts the checkout on sys.path)

from whatif.reasons import template  # noqa: E402

FACTS = {"hp": 41, "max_hp": 75, "gold": 233}
GOLD = SimpleNamespace(label="Gold", kind="gold")
CARD = SimpleNamespace(label="Bulk Up+", kind="card")
LABELS = {2: "Go straight · ?", 3: "Go right · Monster"}


# ---------------------------------------------------------------------- sentences (no mod needed)
@pytest.mark.parametrize("lang", ["en", "zh"])
def test_map_lines(lang):
    p = {2: 0.989, 3: 0.011}
    flip = [(GOLD, {2: 0.01, 3: 0.99}), (CARD, {2: 0.98, 3: 0.02})]
    best = template.map_line(lang, 2, 2, p, flip, LABELS, FACTS)
    other = template.map_line(lang, 3, 2, p, flip, LABELS, FACTS)
    for s in (best, other):
        assert s and "{" not in s and "233" in s
    assert "Go right · Monster" in best and "99%" in best
    if lang == "en":
        assert best.startswith("Mainly because of your 233 gold: with no gold, the model would take Go right · Monster instead")
        assert other.startswith("Held back mainly by your 233 gold: with no gold, the model would take this instead")
    lean = [(CARD, {2: 0.85, 3: 0.15})]
    assert "Bulk Up+" in template.map_line(lang, 2, 2, p, lean, LABELS, FACTS)
    tiny = [(CARD, {2: 0.97, 3: 0.03})]  # under 5 points: nothing is named
    from whatif.i18n import w
    assert template.map_line(lang, 2, 2, p, tiny, LABELS, FACTS) == w(lang, "map_nothing")
    assert template.map_line(lang, 3, 2, p, [], LABELS, FACTS) == w(lang, "map_nothing")


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_counterfactual_phrases(lang):
    for kind in ("card", "relic", "potion", "hp", "gold", "hand", "power", "other"):
        s = template.cf_phrase({"label": "X", "kind": kind}, FACTS, lang)
        assert s and "{" not in s
    full = template.cf_phrase({"label": "HP", "kind": "hp"}, FACTS, "en")
    half = template.cf_phrase({"label": "HP", "kind": "hp"}, {"hp": 75, "max_hp": 75}, "en")
    assert full == "at full HP" and half == "at half HP"


def test_reason_names_a_flip_and_stays_quiet_in_noise():
    facts = {"option": "Go straight · ?", "versus": "Go right · Monster", "unit": "score", "gap": 4.5,
             "hp": 41, "max_hp": 75, "gold": 233, "extras": [],
             "factors": [{"label": "Gold", "effect": 9.5, "kind": "gold"},
                         {"label": "Strike ×3", "effect": 0.5, "kind": "card"},
                         {"label": "Lava Rock", "effect": -0.6, "kind": "relic"}]}
    text = template.render(facts, "en")
    assert "with no gold, the model would pick Go right · Monster instead" in text
    assert "Strike" not in text  # far smaller than the main reason
    assert "Lava Rock" not in text  # pulls the other way by under a fifth of the gap
    noisy = dict(facts, unit="win", gap=0.002, factors=[{"label": "Gold", "effect": 0.004, "kind": "gold"}])
    assert "gold" not in template.render(noisy, "en").lower()


def test_row_line_within_noise_names_no_reason():
    from whatif.factors import Factor

    fs = [Factor("Gold", "Gold 233 → 0", "gold", 0.004), Factor("Bulk Up+", "Bulk Up+", "card", -0.003)]
    for lang in ("en", "zh"):
        line = template.row_line(lang, False, "Go right · Monster", -0.002, fs, FACTS)
        assert "233" not in line and "Bulk Up+" not in line


# ---------------------------------------------------------------------- recorded map screens (GPU)
def _maps(link, exchanges):
    S = link.S
    out = []
    for ex in exchanges:
        f = link.parse(ex.frame)
        if int(f.kind) == int(S.Kind.MAP) and (ex.reply or {}).get("model_file"):
            out.append(ex)
    return out


def test_map_compare(link, engine, run_exchanges):
    import math

    maps = _maps(link, run_exchanges)
    if not maps:
        pytest.skip("no map screen recorded")
    for ex in maps[-4:]:
        for lang in ("en", "zh"):
            res = engine.compare(ex, None, lang, cache=False)
            assert res["mode"] == "map" and res["rows"] and res["map"]["nodes"]
            ids = {n["id"] for n in res["map"]["nodes"]}
            assert res["map"]["boss"] in ids
            shares = [r["share"] for r in res["rows"] if r["share"] is not None]
            if shares:
                assert math.isclose(sum(shares), 1.0, abs_tol=1e-6)
            for r in res["rows"]:
                assert r["pwin"] is None and r["vs_best"] is None  # win chances don't rank the next step
                assert r["nodes"] and r["nodes"][-1] == res["map"]["boss"] and len(r["path"]) == len(r["nodes"])
                assert set(r["nodes"]) <= ids
                if len(shares) >= 2:
                    assert r["reason"] and "{" not in r["reason"]
            if res.get("pick_row") is not None:
                pick = next(r for r in res["rows"] if r["row"] == res["pick_row"])
                assert res["summary"] and "{" not in res["summary"]
                assert ("→" in res["summary"]) == (len(pick["path"]) > 1)
            # the model's own scores here match the mod's probabilities when the model reads no history
            if not engine.runner.uses_history and len(shares) >= 2:
                mod = {int(a["row"]): float(a["prob"]) for a in ex.reply["actions"] if not a.get("banned")}
                for r in res["rows"]:
                    if r["row"] in mod:
                        assert abs(r["share"] - mod[r["row"]] / sum(mod[x["row"]] for x in res["rows"])) < 0.05


def test_review_judges_map_choices_by_probabilities(link, engine, run_exchanges):
    from whatif import review

    maps = _maps(link, run_exchanges)
    if not maps:
        pytest.skip("no map screen recorded")
    ds = review.decisions(link, run_exchanges)
    if not any(d.kind == "MAP" for d in ds):
        pytest.skip("no map decision with a following screen")
    res = review.review_exchanges(engine, run_exchanges[-40:], "test", "en")
    assert "map" in res and res["map"]["n"] >= 0
    assert all(f["screen"] != "Map" for f in res["flagged"])
