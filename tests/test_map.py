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
    from whatif.i18n import w
    from whatif.reasons import why

    base = {2: 2.0, 3: -2.0}  # the model's scores of the two ways on
    gold = SimpleNamespace(label="Gold", kind="gold", key=None, n=0)
    card = SimpleNamespace(label="Bulk Up+", kind="card", key=None, n=0)
    lines = why.screen_reasons(lang, base, [(gold, {2: -2.0, 3: 2.0}), (card, {2: 1.9, 3: -1.9})], FACTS, "map")
    assert lines[2] == [w(lang, "rs_gold", 233)]  # no gold: the other way would be taken
    assert lines[3] == []  # what holds the other way back is the pick's own reason: not said twice
    for line in lines[2]:
        assert "{" not in line and "%" not in line
    lean = why.screen_reasons(lang, base, [(card, {2: 0.5, 3: -0.5})], FACTS, "map")
    assert "Bulk Up+" in lean[2][0]
    tiny = why.screen_reasons(lang, base, [(card, {2: 1.8, 3: -1.8})], FACTS, "map")  # too small to name
    assert tiny[2] == [w(lang, "map_nothing")] and tiny[3] == []
    assert why.screen_reasons(lang, {2: 1.0}, [], FACTS, "map") == {2: []}  # one way on: nothing to explain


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
                assert "{" not in r["reason"]
                if len(shares) >= 2 and r["share"] == max(shares):  # the others: only if something holds them back
                    assert r["reason"]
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


