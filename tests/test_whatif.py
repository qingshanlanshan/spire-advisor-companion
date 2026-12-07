"""Tests on recorded screens (recordings/*.sarec, made with --record). Run: python -B -m pytest -q tests

Frame tests need the installed mod; GPU tests also need CUDA. Missing pieces skip, they don't fail.
"""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = Path.home() / ".spire-whatif" / "app"  # install.py's copy (the bookmark runs that one)
sys.path.insert(0, str(ROOT))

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


# ---------------------------------------------------------------------- recorded frames
@pytest.fixture(scope="session")
def link():
    from companion import paths

    installs = paths.find_mod_installs()
    if not installs:
        pytest.skip("SpireAdvisor mod not installed")
    from whatif.modlink import ModLink

    i = installs[0]
    return ModLink(i.server_dir, i.vocab_dir, i.version)


@pytest.fixture(scope="session")
def exchanges(link):
    from companion.recorder import read_recording

    dirs = {d.resolve() for d in (ROOT / "recordings", INSTALLED / "recordings") if d.is_dir()}
    recs = sorted((p for d in dirs for p in d.glob("*.sarec")), key=lambda p: p.name)
    exs = [e for r in recs for e in read_recording(r) if e.op == "infer" and e.frame]
    if not exs:
        pytest.skip("no recordings (start the companion with --record and play a few screens)")
    return exs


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
@pytest.fixture(scope="session")
def engine(link):
    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("no CUDA")
    from companion import paths
    from whatif.engine import Engine

    return Engine(link, paths.find_mod_installs()[0])


def test_engine_compare_and_why(link, engine, exchanges):
    class Settings:
        def get(self, k):
            return {"language": "en"}.get(k)

    S = link.S
    for ex in exchanges[-6:]:
        f = link.parse(ex.frame)
        if options_support(link, f):
            res = engine.compare(ex, None, "en")
            assert res["rows"]
            est = [r for r in res["rows"] if r["pwin"] is not None]
            if len(est) >= 2:
                assert res["summary"] and all(r["reason"] for r in est)
            for r in res["rows"]:
                if r["vs_best"] is not None:
                    assert r["vs_best"] <= 1e-9
            if int(f.kind) == int(S.Kind.MAP):
                assert all(rt["path"] for rt in res["routes"])
        w = engine.why(ex, None, option=0, settings=Settings())
        assert w["reason"] and w["versus"]["row"] != 0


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

    return options.support(link, int(f.kind), int(f.kind_sub)) is not None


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
def test_launcher_and_shortcut(monkeypatch, capsys):
    import install
    import launch

    monkeypatch.setattr(launch, "_settings", lambda: {"web_port": 1})  # nothing listens on port 1
    assert launch.main(["spirewhatif://open/", "--no-game", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would start:" in out and "-m companion --no-game" in out and "spirewhatif" not in out
    args = install.shortcut_args()
    assert args.startswith("-B ") and args.endswith('launch.py"')


def test_page_status_words():
    page = (ROOT / "companion" / "page.html").read_text(encoding="utf-8")
    for key in ("st_close_game", "st_starting", "st_error", "offline", "quitAsk"):
        assert page.count(key + ":") == 2, key  # English and Chinese


def test_stop_rules():
    from companion.main import GameIdle, PageTabs

    tabs = PageTabs()
    assert not tabs.all_closed(now=100)            # no tab yet: never "closed"
    tabs.seen("a", now=100)
    tabs.seen("b", now=101)
    tabs.bye("a", now=102)
    assert not tabs.all_closed(now=200)            # b is still open
    tabs.bye("b", now=203)
    assert not tabs.all_closed(now=205)            # within the grace (a reload)
    tabs.seen("c", now=206)                        # ... the reloaded page polled
    tabs.bye("c", now=300)
    assert tabs.all_closed(now=311)
    t2 = PageTabs()
    t2.seen("crashed", now=0)
    t2.seen("x", now=900)
    t2.bye("x", now=901)                           # the silent crashed tab no longer counts
    assert t2.all_closed(now=912)
    t3 = PageTabs()
    t3.seen("lost-goodbye", now=0)
    assert not t3.all_closed(now=100)              # a background tab polls about once a minute
    assert t3.all_closed(now=151)                  # silent too long: closed
    t3.seen("lost-goodbye", now=160)
    assert not t3.all_closed(now=161)              # it came back (the page was looked at again)

    idle = GameIdle(now=0)
    assert idle.update(False, now=60) == 60
    assert idle.update(True, now=61) == 0
    assert idle.update(False, now=70) == 0 and idle.update(False, now=370) == 300
