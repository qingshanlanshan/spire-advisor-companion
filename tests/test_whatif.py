"""Tests on recorded screens (recordings/*.sarec, made with --record). Run: python -B -m pytest -q tests

Frame tests need the installed mod; GPU tests also need CUDA. Missing pieces skip, they don't fail.
"""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np
import pytest

from conftest import ROOT  # noqa: E402  (conftest also puts the checkout on sys.path)

from whatif.reasons import template  # noqa: E402

FACTS = {
    "option": "Take Bulk Up", "versus": "Skip", "unit": "win", "gap": 0.021, "option_value": 0.96,
    "versus_value": 0.939, "hp": 48, "max_hp": 75, "gold": 167,
    "factors": [{"label": "Strike ×3", "effect": 0.012, "kind": "card"},
                {"label": "Lava Rock", "effect": -0.004, "kind": "relic"},
                {"label": "HP", "effect": 0.006, "kind": "hp"}],
    "extras": [],
}


# ---------------------------------------------------------------------- reasons (no mod needed)
@pytest.mark.parametrize("lang", ["en", "zh"])
@pytest.mark.parametrize("gap,unit", [(0.021, "win"), (-0.004, "win"), (2.5, "score"), (0.1, "score")])
def test_template_renders(lang, gap, unit):
    text = template.render(dict(FACTS, gap=gap, unit=unit), lang)
    assert text and "{" not in text
    assert ("Bulk Up" in text) and ("Skip" in text)


def test_row_line_renders():
    from whatif.factors import Factor

    fs = [Factor("Strike ×3", "Strike ×3", "card", 0.004), Factor("Lava Rock", "Lava Rock", "relic", -0.006)]
    facts = {"hp": 48, "max_hp": 75, "gold": 167}
    for lang in ("en", "zh"):
        best = template.row_line(lang, True, "Hologram", 0.004, fs, facts)
        behind = template.row_line(lang, False, "Bulk Up", -0.012, fs, facts)
        assert "Hologram" in best and "Bulk Up" in behind and "{" not in best + behind
    assert "behind Bulk Up (within noise)" in template.row_line("en", False, "Bulk Up", -0.012, fs, facts)


# ---------------------------------------------------------------------- recorded frames (fixtures: conftest.py)
def _frames(link, exchanges):
    return [link.parse(e.frame) for e in exchanges]


def test_roundtrip_and_route_port(link, exchanges):
    from whatif import maproute
    from whatif.frame_edit import EditableFrame

    S = link.S
    for f in _frames(link, exchanges):
        e = EditableFrame.from_frame(link, f)
        g = link.parse(e.pack())
        for t in range(int(S.N_TABLES)):
            assert np.array_equal(f.table(t), g.table(t))
        rt = e.trailer(S.CALC_TABLES[2], S.CALC_N_COLS[2])
        if rt is not None:
            assert np.array_equal(rt.rows, maproute.route_rows(link, e.tab(S.Table.MAP_NODES), e.tab(S.Table.MAP_EDGES)))


def _out_of_combat(link, exchanges):
    S = link.S
    return [f for f in _frames(link, exchanges) if not f.gvals[int(S.G.IN_COMBAT)]]


def test_after_states_are_valid(link, exchanges):
    from whatif import options, states
    from whatif.frame_edit import EditableFrame

    S = link.S
    n = 0
    for f in _out_of_combat(link, exchanges):
        if options.support(link, int(f.kind), int(f.kind_sub)) in (None, "map"):
            continue
        src = EditableFrame.from_frame(link, f)
        base = states.after_room_map(src)
        assert base.problems() == []
        deck0 = states.seat_get(base, "DECK_COUNT")
        for ch in options.choices(link, f, src, base, "en"):
            for _sub, apply in ch.variants:
                try:
                    e = apply(base.copy())
                except states.StateError:
                    continue
                assert e.problems() == [], ch.label
                verb = int(f.actions[ch.row][int(S.ActionCol.VERB)])
                if verb == int(S.Verb.PICK_OFFER_CARD):
                    assert states.seat_get(e, "DECK_COUNT") == deck0 + 1
                n += 1
    if not n:
        pytest.skip("no supported out-of-combat screen recorded")


def test_remove_and_upgrade(link, exchanges):
    from whatif import states
    from whatif.frame_edit import EditableFrame

    S = link.S
    fs = _out_of_combat(link, exchanges)
    if not fs:
        pytest.skip("no out-of-combat screen recorded")
    base = states.after_room_map(EditableFrame.from_frame(link, fs[-1]))
    deck0 = states.seat_get(base, "DECK_COUNT")
    for r in states.deck_rows(base):
        e = base.copy()
        states.remove_card(e, r)
        assert states.seat_get(e, "DECK_COUNT") == deck0 - 1
        assert e.problems() == []
        if states.can_upgrade(base, r):
            e = base.copy()
            c = base.tab(S.Table.CARDS)[r]
            new = states.upgrade_card(e, r)
            assert int(e.tab(S.Table.CARDS)[new, int(S.CardCol.UPGRADE_LEVEL)]) == int(c[int(S.CardCol.UPGRADE_LEVEL)]) + 1
            assert states.seat_get(e, "DECK_COUNT") == deck0
            assert e.problems() == []


def test_shop_gold_arithmetic(link, exchanges):
    from whatif import options, states
    from whatif.frame_edit import EditableFrame

    S = link.S
    shops = [f for f in _out_of_combat(link, exchanges) if int(f.kind) == int(S.Kind.SHOP)]
    if not shops:
        pytest.skip("no shop recorded")
    f = shops[-1]
    src = EditableFrame.from_frame(link, f)
    base = states.after_room_map(src)
    gold = states.seat_get(base, "GOLD")
    for ch in options.choices(link, f, src, base, "en"):
        a = f.actions[ch.row]
        if int(a[int(S.ActionCol.VERB)]) != int(S.Verb.CHOOSE_OPTION):
            continue
        price = int(f.table(S.Table.OPTIONS)[int(a[int(S.ActionCol.SRC_ROW)])][int(S.OptionCol.PRICE)])
        for _sub, apply in ch.variants:
            try:
                e = apply(base.copy())
            except states.StateError:
                continue
            assert states.seat_get(e, "GOLD") == max(0, gold - max(price, 0))


def test_chinese_names_from_the_game(link):
    from whatif import names

    if not names.tables(link, "zh").get("cards"):
        pytest.skip("the game's Chinese text could not be read")
    strike = link.vocab.id("card", "STRIKE_DEFECT")
    assert names.title(link, "card", strike, "en") == "Strike"
    zh = names.title(link, "card", strike, "zh")
    assert zh and zh != "Strike" and all(ord(c) > 127 for c in zh)


def test_made_up_map_screens(link, exchanges):
    from whatif import route, states
    from whatif.frame_edit import EditableFrame

    fs = _out_of_combat(link, exchanges)
    if not fs:
        pytest.skip("no out-of-combat screen recorded")
    base = states.after_room_map(EditableFrame.from_frame(link, fs[-1]))
    ch, boss = route.adjacency(base)
    for node in states.travel_targets(base).values():
        m = route.stand_at(base, [node], ch)
        assert m.problems() == []
        assert m.gget(link.S.G.TOTAL_FLOOR) == base.gget(link.S.G.TOTAL_FLOOR) + 1
        for nxt in states.travel_targets(m).values():
            assert nxt in ch[node]


# ---------------------------------------------------------------------- GPU
def test_engine_compare_map_and_cards(link, engine, exchanges):
    S = link.S
    for ex in exchanges[-12:]:
        f = link.parse(ex.frame)
        if options_support(link, f) in ("map", "card_reward"):
            res = engine.compare(ex, None, "en", cache=False)  # recordings reuse seq numbers
            assert res["rows"]
            est = [r for r in res["rows"] if r["pwin"] is not None]
            if len(est) >= 2:
                assert res["summary"]
            scored = [r for r in res["rows"] if r.get("share") is not None]
            if len(scored) >= 2:  # the pick always says why; the others only when something holds them back
                assert max(scored, key=lambda r: r["share"])["reasons"]
            assert all("%" not in x and "{" not in x for r in res["rows"] for x in r.get("reasons", []))
            for r in res["rows"]:
                if r["vs_best"] is not None:
                    assert r["vs_best"] <= 1e-9
            if int(f.kind) == int(S.Kind.MAP):
                assert all(rt["path"] for rt in res["routes"])
        elif options_support(link, f) is not None:
            with pytest.raises(RuntimeError):
                engine.compare(ex, None, "en", cache=False)  # shop, campfire, rewards: dropped


def test_skip_vs_skip_is_zero(link, engine, exchanges):
    from whatif import factors, states
    from whatif.frame_edit import EditableFrame

    fs = _out_of_combat(link, exchanges)
    if not fs:
        pytest.skip("no out-of-combat screen recorded")
    engine.runner.model_for(exchanges[-1].reply["model_file"])
    base = states.after_room_map(EditableFrame.from_frame(link, fs[-1]))
    gap, _a, _b, facs = factors.after_state(engine.runner, base, base.copy(), factors.shared_ablations([base, base], "en"))
    assert abs(gap) < 1e-6 and all(abs(x.effect) < 1e-6 for x in facs)


def options_support(link, f):
    from whatif import options

    return options.support(link, int(f.kind), int(f.kind_sub))


def test_hot_reload_loads_fresh_modules(link):
    """After the companion drops the what-if modules, the new engine must not reuse old sibling modules."""
    import importlib

    from companion.main import _forget_whatif_modules

    importlib.import_module("whatif.engine")
    old = {n: m for n, m in sys.modules.items() if n.startswith("whatif.") and n != "whatif.modlink"}
    _forget_whatif_modules()
    eng = importlib.import_module("whatif.engine")
    for name in ("factors", "labels", "options", "route", "states", "template"):
        assert getattr(eng, name) is not old.get(getattr(eng, name).__name__), name
    # the running companion's older reload (sys.modules only): the engine itself drops stale attributes
    old = {n: m for n, m in sys.modules.items() if n.startswith("whatif.") and n != "whatif.modlink"}
    for n in old:
        del sys.modules[n]
    eng = importlib.import_module("whatif.engine")
    for name in ("factors", "labels", "options", "route", "states", "template"):
        assert getattr(eng, name) is not old.get(getattr(eng, name).__name__), name


# ---------------------------------------------------------------------- launcher (no windows, no GPU)
def test_launcher(monkeypatch, capsys):
    import launch

    monkeypatch.setattr(launch, "_settings", lambda: {"web_port": 1})  # nothing listens on port 1
    monkeypatch.setattr(launch, "pick_python", lambda wait=False: (Path(sys.executable), []))
    assert launch.main(["spirewhatif://open/", "--no-browser", "--dry-run"]) == 0
    out = capsys.readouterr().out
    # started through runpy: SpireAdvisor's portable Python ignores the script's folder and PYTHONPATH
    assert "would start:" in out and "runpy.run_module('companion'" in out and "--no-browser" in out
    assert "spirewhatif" not in out


def test_page_status_words():
    page = (ROOT / "companion" / "page.html").read_text(encoding="utf-8")
    for key in ("st_takeover", "st_starting", "st_error", "offline", "quitAsk", "sLogs", "sRoute", "sCard",
                "sWants", "sEvent", "sChoice", "sDeck", "bridgeOn", "bridgeOff", "preview", "sReset", "withGame"):
        assert page.count(key + ":") == 2, key  # English and Chinese


def test_stop_rules():
    from companion.main import GameIdle

    idle = GameIdle(now=0)
    assert idle.update(False, now=60) == 60
    assert idle.update(True, now=61) == 0
    assert idle.update(False, now=70) == 0 and idle.update(False, now=370) == 300
