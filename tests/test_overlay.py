"""The overlay: bridge messages, which panel shows when, what each panel draws, the bridge mod build."""
from __future__ import annotations

import json
import math
import shutil
from types import SimpleNamespace

import pytest


# ---------------------------------------------------------------------- bridge messages
def test_bridge_messages_say_which_screens_are_open():
    from companion.bridge import Bridge

    calls = []
    b = Bridge(0, on_change=lambda: calls.append(1))
    assert not b.alive and not b.deck_open
    b.handle(json.dumps({"v": 1, "pid": 42, "open": ["NDeckViewScreen", "NMapScreen"]}).encode())
    assert b.alive and b.deck_open and b.map_open and b.pid == 42 and len(calls) == 1
    b.handle(json.dumps({"v": 1, "pid": 42, "open": ["NDeckViewScreen", "NMapScreen"]}).encode())
    assert len(calls) == 1  # a heartbeat is no change
    b.handle(json.dumps({"v": 1, "pid": 42, "open": []}).encode())
    assert not b.deck_open and len(calls) == 2
    b.handle(b"not json")
    b.handle(b'{"open": 5}')
    assert b.alive and len(calls) == 2
    b.seen -= 10  # the game closed: silence
    assert not b.alive and not b.map_open
    b.handle(json.dumps({"v": 1, "pid": 42, "open": ["NMapScreen"]}).encode())
    assert b.map_open and b.bye_at == 0.0
    b.handle(json.dumps({"v": 1, "pid": 42, "open": [], "bye": True}).encode())  # the game is closing
    assert not b.alive and not b.map_open and b.bye_at > 0


def test_bridge_listens_on_udp():
    import socket
    import time

    from companion.bridge import Bridge

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    b = Bridge(port)
    b.start()
    try:
        out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        out.sendto(b'{"v":1,"pid":7,"open":["NMapScreen"]}', ("127.0.0.1", port))
        deadline = time.time() + 3
        while not b.map_open and time.time() < deadline:
            time.sleep(0.05)
        assert b.map_open and b.pid == 7
        out.close()
    finally:
        b.stop()


# ---------------------------------------------------------------------- settings
def test_settings_from_the_page_are_checked(tmp_path):
    from companion.settings import Settings

    s = Settings(tmp_path / "s.json")
    pub = s.update({"show_route": 0, "overlay_scale": "9", "overlay_opacity": 0.1, "logs_keep": 500,
                    "language": "fr", "listen_port": 1})
    assert pub["show_route"] is False and pub["overlay_scale"] == 2.0 and pub["overlay_opacity"] == 0.3
    assert pub["logs_keep"] == 50 and pub["language"] == "en" and "listen_port" not in pub
    assert Settings(tmp_path / "s.json").get("show_route") is False  # saved
    # nothing that could leave you unable to get back: no switch for the whole overlay or for starting
    for gone in ("overlay", "start_with_game", "overlay_side", "record"):
        assert gone not in pub and s.update({gone: False}).get(gone) is None
    (tmp_path / "old.json").write_text('{"overlay": false, "start_with_game": false, "record": true}', encoding="utf-8")
    assert Settings(tmp_path / "old.json").get("overlay") is None  # old files: the retired keys are ignored
    # where the box was dragged to: a share of the game's picture, or -1 for "at the chosen side"
    pub = s.update({"overlay_x": 0.5, "overlay_y": "7"})
    assert pub["overlay_x"] == 0.5 and pub["overlay_y"] == 0.98
    assert s.update({"overlay_x": -3, "overlay_y": "no"})["overlay_x"] == -1.0


def test_where_the_box_goes():
    from companion.overlay import place

    game = (100, 50, 1600, 900)
    right = place(game, 400, 300, _Settings())
    assert right == (100 + 1600 - 400 - 19, 50 + 81)
    assert place(game, 400, 300, _Settings(overlay_x=0.25, overlay_y=0.5)) == (100 + 400, 50 + 450)
    # always inside the game's picture, even when a taller panel comes up near the bottom
    assert place(game, 400, 600, _Settings(overlay_x=0.9, overlay_y=0.9)) == (100 + 1600 - 400, 50 + 900 - 600)
    assert place(game, 400, 300, _Settings(overlay_x=None, overlay_y=0.5)) == right


def test_dragging_the_box_and_its_buttons(tmp_path):
    from companion.overlay import Overlay
    from companion.settings import Settings

    class Win:
        x, y = 1000, 100

        def winfo_x(self):
            return self.x

        def winfo_y(self):
            return self.y

        def geometry(self, g):
            pass  # applied later, like Tk: the drop is taken from the pointer, not from the window

    s = Settings(tmp_path / "s.json")
    o = Overlay(SimpleNamespace(settings=s, url="http://127.0.0.1:1/"))
    o.win, o._rect, o.shown = Win(), (0, 0, 2000, 1000), False
    ev = lambda x, y, w=None: SimpleNamespace(x_root=x, y_root=y, widget=w)  # noqa: E731
    o._on_press(ev(1100, 120))
    o._on_motion(ev(1101, 121))  # a twitch isn't a drag
    assert o._drop is None and not o._dragging
    o._on_motion(ev(700, 420))
    assert o._drop == (600, 400) and o._dragging
    o._on_release(ev(700, 420))
    assert s.get("overlay_x") == 0.3 and s.get("overlay_y") == 0.4 and not o._dragging
    assert Settings(tmp_path / "s.json").get("overlay_x") == 0.3  # kept for next time
    # the buttons: a click (no drag) runs the button's action
    ran = []
    btn = SimpleNamespace(_ov_action=lambda: ran.append(1))
    o._on_press(ev(5, 5, btn))
    o._on_release(ev(5, 5, btn))
    assert ran == [1]
    o._on_press(ev(5, 5, btn))
    o._on_motion(ev(50, 50, btn))
    o._on_release(ev(50, 50, btn))  # dragged from the button: a move, not a click
    assert ran == [1]
    # double-click the title: back to its place
    o._on_double(SimpleNamespace(widget=SimpleNamespace(_ov_title=True)))
    assert s.get("overlay_x") == -1.0 and s.get("overlay_y") == -1.0
    # ⚙ shows the settings in the box, ⚙ again goes back (no ✕ anywhere)
    o._toggle_settings()
    assert o._settings_open
    o._toggle_settings()
    assert not o._settings_open
    assert not hasattr(o, "_dismiss")


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_the_settings_in_the_box(tmp_path, lang):
    from companion.overlay import settings_blocks, step
    from companion.settings import Settings

    s = Settings(tmp_path / "s.json")
    s.update({"language": lang})
    bl = settings_blocks(s, lang)
    assert bl[0]["t"] == "title" and "buttons" not in bl[0]
    checks = {b["key"]: b for b in bl if b["t"] == "check"}
    assert set(checks) == {"show_route", "show_card_reward", "show_wants", "show_event", "show_card_choice",
                           "show_deck", "show_win", "show_strengths", "show_ready", "show_next_fight", "show_fight_hp"}
    for k in ("show_strengths", "show_ready", "show_next_fight"):  # every extra is its own switch, under its panel
        assert checks[k]["sub"] == 1 and checks[k]["enabled"]
    s.update({"show_route": False})
    assert not {b["key"]: b for b in settings_blocks(s, lang) if b["t"] == "check"}["show_ready"]["enabled"]
    s.update({"show_route": True})
    steps = {b["key"]: b for b in bl if b["t"] == "step"}
    assert set(steps) == {"overlay_scale", "overlay_opacity", "logs_keep"}
    assert not any(b["t"] == "action" and b.get("changes") for b in bl)  # not moved: no "put it back"
    assert all("{" not in b.get("text", "") and b.get("text") != b.get("key") for b in bl)
    assert all(not b.get("text", "").startswith("set_") for b in bl)  # every line has its words
    # the rank of each card needs the card reasons
    s.update({"show_card_reward": False})
    assert not {b["key"]: b for b in settings_blocks(s, lang) if b["t"] == "check"}["show_wants"]["enabled"]
    s.update({"overlay_x": 0.1, "overlay_y": 0.1})
    assert any(b.get("changes") == {"overlay_x": -1.0, "overlay_y": -1.0} for b in settings_blocks(s, lang))
    # − and +: within limits, logs from a short list
    assert step("overlay_scale", 1.0, 1) == 1.1 and step("overlay_scale", 2.0, 1) is None
    assert step("overlay_opacity", 0.97, 1) == 1.0 and step("overlay_opacity", 0.3, -1) is None
    assert step("logs_keep", 10, 1) == 20 and step("logs_keep", 10, -1) == 5 and step("logs_keep", 1, -1) is None
    assert step("logs_keep", 50, 1) is None and step("logs_keep", 7, 1) == 10


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_the_header_always_says_what_the_companion_is_doing(lang):
    from companion import __version__
    from companion.overlay import header_block, status_line

    ready = {"status": "ready", "mod_version": "1.7.4", "engine": "ready", "device": "NVIDIA GeForce RTX 4060",
             "model": "FOOL-s44fr4-h15-v255133-ema.pt", "bridge": True}
    text, warn = status_line(ready, lang)
    assert "SpireAdvisor 1.7.4" in text and "FOOL" in text and "GPU" in text and not warn
    assert "{" not in text and "hdr_" not in text
    for change, word, bad in (({"engine": "loading"}, "hdr_loading", False), ({"engine": "not loaded"}, "hdr_idle", False),
                              ({"status": "starting"}, "hdr_starting", False),
                              ({"status": "error", "detail": "port busy"}, "port busy", True),
                              ({"engine": "error: no CUDA"}, "no CUDA", True), ({"bridge": False}, "hdr_no_bridge", True)):
        from whatif.i18n import w

        text, warn = status_line({**ready, **change}, lang)
        assert (word if not word.startswith("hdr_") else w(lang, word)) in text and warn == bad, (change, text)
    app = SimpleNamespace(brief=lambda: ready)
    h = header_block(app, lang, True)
    assert h["t"] == "header" and h["text"] == "SpireAdvisor Companion" and h["version"] == f"v{__version__}"
    assert h["active"] and h["status"] == status_line(ready, lang)[0]
    # an app that can't say (or a failing one) still gets a header
    assert header_block(SimpleNamespace(), lang, False)["text"] == "SpireAdvisor Companion"
    broken = SimpleNamespace(brief=lambda: 1 / 0)
    assert header_block(broken, lang, False)["warn"]


def test_game_logs_are_kept_and_pruned(tmp_path):
    from companion.gamelog import GameLog, move_old_runs
    from companion.recorder import read_recording

    def ex(game, seq, op="infer"):
        return SimpleNamespace(op=op, game=game, frame=b"f", reply={"ok": True}, t_request=1.0, t_reply=2.0,
                               request_payload=b"", reply_payload=b"")

    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "20200101-000000_old.sarec.gz").write_bytes(b"x")
    assert move_old_runs(tmp_path) == 1 and not (tmp_path / "runs").exists()
    gl = GameLog(tmp_path / "logs", keep=2)
    names = []
    for g in ("a", "b", "c"):
        gl.on_exchange(ex(g, 1))
        names.append(gl._files[g][0].name)
        gl.on_exchange(ex(g, 0, op="reset"))  # a new game: this one's file is closed
        __import__("time").sleep(1.05)  # names carry the second
    left = sorted(p.name for p in (tmp_path / "logs").glob("*.sarec.gz"))
    assert left == sorted(names[1:])  # the oldest (and the moved one) went
    gl.set_keep(1)
    assert len(list((tmp_path / "logs").glob("*.sarec.gz"))) == 1


def test_screen_panels():
    from whatif.engine import screen_panel

    assert screen_panel("MAP", 0, False) == "route"
    assert screen_panel("CARD_REWARD", 0, False) == "card"
    assert screen_panel("EVENT", 0, False) == "event"
    assert screen_panel("CARD_SELECT", 10, False) == "choice"  # remove a card from the deck
    assert screen_panel("CARD_SELECT", 4, False) is None       # a card from hand: combat
    assert screen_panel("COMBAT", 0, True) is None
    assert screen_panel("EVENT", 0, True) is None
    assert screen_panel("SHOP", 0, False) is None and screen_panel("REST", 0, False) is None


# ---------------------------------------------------------------------- which panel shows
class _Settings(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def _auto(infos, bridge=None, **settings):
    from companion.auto import Auto, Info

    exs = [SimpleNamespace(seq=i, header={}, game="g", frame=b"x") for i in range(len(infos))]
    rec = SimpleNamespace(latest=lambda: exs[-1] if exs else None, history=lambda game: list(exs))
    s = _Settings(language="en", show_route=True, show_card_reward=True, show_wants=True,
                  show_event=True, show_card_choice=True, show_deck=True)
    s.update(settings)
    a = Auto(SimpleNamespace(settings=s, recorder=rec, link=None), bridge)
    from whatif.engine import screen_panel

    for i, (kind, combat) in enumerate(infos):
        a._info[i] = Info(i, kind, 0, combat, 10 + i, 2, screen_panel(kind, 0, combat))
    return a


def _bridge(*open_):
    from companion.bridge import Bridge

    b = Bridge(0)
    b.handle(json.dumps({"v": 1, "pid": 1, "open": list(open_)}).encode())
    return b


def test_which_panel_shows():
    seq = [("MAP", False), ("COMBAT", True), ("CARD_REWARD", False)]
    a = _auto(seq)
    assert a.target()[0] == "card"
    assert _auto(seq, show_card_reward=False).target() is None
    # the deck view is open: the deck check, for the last screen outside combat
    t = _auto(seq[:2], _bridge("NDeckViewScreen")).target()
    assert t[0] == "deck" and t[1].seq == 0 and t[3]
    assert _auto(seq[:2], _bridge("NDeckViewScreen"), show_deck=False).target() is None
    # the map opened by hand in a fight: the plan from the last map decision
    t = _auto(seq[:2], _bridge("NMapScreen")).target()
    assert t[0] == "route" and t[1].seq == 0 and t[3]
    assert _auto(seq[:2]).target() is None  # a fight: nothing
    # the game asks for the next room: the route, even if the bridge isn't there
    t = _auto([("CARD_REWARD", False), ("MAP", False)]).target()
    assert t[0] == "route" and not t[3]
    # SpireAdvisor's preview requests are what's on screen: playing by hand, the map often comes only as one
    a = _auto([("CARD_REWARD", False), ("REWARD", False), ("MAP", False)])
    for e in a.app.recorder.history("g")[1:]:
        e.header["peek"] = True
    t = a.target()
    assert t[0] == "route" and t[1].seq == 2 and not t[3]
    t = _auto([("CARD_REWARD", False), ("MAP", False)], _bridge("NMapScreen")).target()
    assert t[0] == "route" and t[1].seq == 1


def test_panel_states_and_one_job_at_a_time():
    a = _auto([("EVENT", False)])
    p = a.panel()
    assert p["kind"] == "event" and p["status"] == "working"
    ran = []

    def picks(ex, lang, screen):
        ran.append((ex.seq, screen))
        return {"mode": "picks", "rows": [{"row": 0}, {"row": 1}], "pick_row": 0, "summary": "", "ms": 1.0}

    a.app.get_engine = lambda: SimpleNamespace(picks=picks)
    assert a._step() and not a._step()  # done once, then nothing to do
    assert ran == [(0, "event")] and a.panel()["status"] == "ready"
    a.app.get_engine = lambda: (_ for _ in ()).throw(RuntimeError("no model"))
    a.forget()
    a._step()
    p = a.panel()
    assert p["status"] == "error" and "no model" in p["error"]
    # one way on (e.g. only "Fight!" left): nothing to choose, so nothing shows
    a.app.get_engine = lambda: SimpleNamespace(picks=lambda *_: {"rows": [{"row": 0}], "pick_row": 0})
    a.forget()
    a._step()
    assert a.panel() is None


# ---------------------------------------------------------------------- what each panel draws
def _check(bl):
    assert bl[0]["t"] == "title" and bl[0]["text"]
    for b in bl:
        for k in ("text", "label", "reason", "tag", "sub"):
            if b.get(k):
                assert "{" not in str(b[k]), b
        assert "share" not in b  # no odds in the box: SpireAdvisor already shows them
        for line in b.get("reasons") or []:
            assert "{" not in line and "%" not in line, b


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_blocks_for_every_panel(lang):
    from companion.overlay import blocks

    s = _Settings(show_wants=True)
    base = {"seq": 1, "floor": 12, "act": 1, "lang": lang, "by_hand": False, "status": "ready", "error": ""}
    route = dict(base, kind="route", data={
        "summary": "Pick: Elite (70%).", "pick_row": 1,
        "map": {"nodes": [{"id": 0, "row": 0, "col": 1, "type": "Monster", "state": "current"},
                          {"id": 1, "row": 1, "col": 0, "type": "Elite", "state": "reachable"},
                          {"id": 2, "row": 1, "col": 2, "type": "Shop", "state": "reachable"}],
                "edges": [[0, 1], [0, 2]], "current": 0, "boss": 2},
        "routes": [{"row": 1, "nodes": [1]}, {"row": 2, "nodes": [2]}],
        "rows": [{"row": 1, "label": "Elite", "share": 0.7, "reason": "r1", "reasons": ["r1"], "counts": {"elites": 1}},
                 {"row": 2, "label": "Shop", "share": 0.3, "reason": "r2", "reasons": ["r2"], "counts": {"shops": 1}}]})
    bl = blocks(route, s)
    _check(bl)
    m = next(b for b in bl if b["t"] == "map")
    assert m["pick"] == [1] and m["alts"] == [[2]]
    rows = [b for b in bl if b["t"] == "row"]
    assert rows[0]["pick"] and rows[0]["label"] == "Elite" and rows[0]["tag"] and rows[0]["reasons"] == ["r1"]
    by_hand = blocks(dict(route, by_hand=True), s)
    assert by_hand[1]["t"] == "text" and "12" in by_hand[1]["text"]

    card = dict(base, kind="card", data={
        "rows": [{"row": 1, "label": "Quick Shot", "share": 0.2, "rank": 12, "rank_of": 86, "reason": "a"},
                 {"row": 4, "label": "Skip", "share": 0.8, "rank": None, "rank_of": 86, "reason": "b"}],
        "wants": {"n": 86, "n_beat": 24, "lines": ["Wanted most right now: x."]}})
    bl = blocks(card, s)
    _check(bl)
    rows = [b for b in bl if b["t"] == "row"]
    assert rows[0]["label"] == "Skip" and rows[0]["pick"] and "86" in rows[1]["tag"]
    assert any("24" in b.get("text", "") for b in bl)
    assert not any(b.get("tag") or "24" in b.get("text", "") for b in blocks(card, _Settings(show_wants=False))[1:])

    choice = dict(base, kind="choice", data={"pick_row": 0, "rows": [
        {"row": i, "label": f"c{i}", "share": 1 / 7, "reason": ""} for i in range(7)]})
    bl = blocks(choice, s)
    _check(bl)
    assert len([b for b in bl if b["t"] == "row"]) == 4 and "3" in bl[-1]["text"]
    # the stock "nothing in particular" line belongs to the pick only; a row's reasons are one per line
    from whatif.i18n import w

    stock = w(lang, "card_nothing")
    choice = dict(base, kind="choice", data={"pick_row": 0, "rows": [
        {"row": 0, "label": "a", "share": 0.98, "reasons": [stock]}, {"row": 1, "label": "b", "share": 0.02, "reasons": [stock]},
        {"row": 2, "label": "c", "share": 0.01, "reasons": ["real", "two"]},
        {"row": 3, "label": "d", "share": 0.0, "reason": "old style"}]})
    assert [b["reasons"] for b in blocks(choice, s) if b["t"] == "row"] == [[stock], [], ["real", "two"], ["old style"]]

    deck = dict(base, kind="deck", data={"pwin": 0.4, "size": 20, "relies": [{"text": "x"}] * 5, "wants": [{"text": "y"}]})
    bl = blocks(deck, s)
    _check(bl)
    assert not any("%" in b.get("text", "") or "40" in b.get("text", "") for b in bl)  # no win chance
    assert [b["t"] for b in bl].count("head") == 2 and len([b for b in bl if b.get("text") == "x"]) == 3

    for status in ("working", "error"):
        bl = blocks(dict(base, kind="event", status=status, data=None, error="boom"), s)
        _check(bl)
        assert len(bl) == 2
    assert blocks(None, s) == []


# ---------------------------------------------------------------------- the bridge mod
def test_bridge_mod_builds(tmp_path):
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "bridge"))
    try:
        import build
    finally:
        sys.path.pop(0)
    # the bridge, the box it draws in the game and its JSON reader, all in the one dll
    assert {f.name for f in build.sources()} >= {"SpireAdvisorCompanion.cs", "Box.cs", "MiniJson.cs"}
    game = build.game_dir()
    if game is None or build.csc_path() is None:
        pytest.skip("game or compiler not found")
    dll = build.build(game, tmp_path)
    assert b"SACB" in dll.read_bytes().replace(b"\x00", b"")  # the box's messages are understood
    assert dll.is_file() and dll.stat().st_size > 2000
    manifest = json.loads((root / "bridge" / "SpireAdvisorCompanion.json").read_text(encoding="utf-8"))
    assert manifest["id"] == dll.stem and manifest["has_dll"] and not manifest["affects_gameplay"]
    # only with SpireAdvisor: the game loads it after SpireAdvisor, and not at all without it
    assert [d["id"] for d in manifest["dependencies"]] == ["SpireAdvisor"]
    shutil.rmtree(tmp_path, ignore_errors=True)


# ---------------------------------------------------------------------- reasons on event and card choices (GPU)
def test_event_and_card_choice_reasons(link, engine, request):
    from whatif.engine import screen_panel

    exs = []
    for name in ("exchanges", "run_exchanges"):
        try:
            exs += request.getfixturevalue(name)
        except pytest.skip.Exception:
            pass
    S = link.S
    done = 0
    for ex in exs:
        f = link.parse(ex.frame)
        kind = S.Kind(int(f.kind)).name
        panel = screen_panel(kind, int(f.kind_sub), bool(f.gvals[int(S.G.IN_COMBAT)]))
        acts = [a for a in (ex.reply or {}).get("actions", []) if not a.get("banned")]
        if panel not in ("event", "choice") or len(acts) < 2:
            continue
        engine._picks.clear()  # recordings reuse seq numbers
        for lang in ("en", "zh"):
            res = engine.picks(ex, lang, "event" if panel == "event" else "card")
            assert all("Discard" not in r["label"] and "丢弃" not in r["label"] for r in res["rows"])  # no potions
            if len(res["rows"]) < 2:
                break  # the overlay shows nothing for one way on
            assert all("." not in r["label"] or " " in r["label"] for r in res["rows"])  # names, not keys
            shares = [r["share"] for r in res["rows"]]
            assert math.isclose(sum(shares), 1.0, abs_tol=1e-6) and shares == sorted(shares, reverse=True)
            assert res["rows"][0]["reasons"]  # the pick always says something
            for r in res["rows"]:
                assert r["label"] and all(x and "{" not in x and "%" not in x for x in r["reasons"])
            assert res["summary"] and "{" not in res["summary"]
        done += 1
        if done >= 4:
            break
    if not done:
        pytest.skip("no event or card choice recorded")


def test_the_route_from_a_map_preview(link, engine, run_exchanges):
    """Playing by hand, SpireAdvisor often sends the map only as a preview ("peek"): the route plan works on it."""
    S = link.S
    maps = [e for e in run_exchanges if e.header.get("peek") and int(link.parse(e.frame).kind) == int(S.Kind.MAP)]
    if not maps:
        pytest.skip("no map preview recorded")
    for ex in maps[-2:]:
        out = engine.compare(ex, lang="en", cache=False)
        assert out["routes"] and out["rows"]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_bars_status_and_fights(lang):
    """Each extra is a switch: win-chance bars (against Skip), the run's strengths, weaknesses and readiness, HP
    lost in fights like the next rooms, and HP in fights (expected and lost)."""
    from companion.overlay import blocks
    from whatif.i18n import w

    base = {"seq": 1, "floor": 12, "act": 1, "lang": lang, "by_hand": False, "status": "ready", "error": ""}
    rows = [{"row": i, "label": f"Upgrade c{i}", "share": 0.5 / (i + 1), "reasons": ["why"], "delta": d, "ref": False}
            for i, d in enumerate((2.5, -1.0, 0.2, 0.1, 0.0))]
    up = dict(base, kind="choice", data={"pick_row": 0, "upgrade": True, "rows": rows, "ref_label": "x"})
    off = blocks(up, _Settings(show_win=False))
    assert len([b for b in off if b["t"] == "row"]) == 3 and not any(b.get("bar") for b in off)
    on = blocks(up, _Settings(show_win=True))
    bars = [b["bar"] for b in on if b["t"] == "row"]
    assert bars[0]["d"] == 2.5 and bars[1]["d"] == -1.0 and bars[0]["scale"] == 2.5
    assert len(on) == len(off)  # just the bars: no note explaining them
    # an option whose relic gives something random on pickup: no bar, and a line saying why
    rows[1].update(delta=None, no_bar=True)
    r1 = [b for b in blocks(up, _Settings(show_win=True)) if b["t"] == "row"][1]
    assert r1["bar"] is None and r1["tag"] == w(lang, "bar_none_pickup")
    assert not [b for b in blocks(up, _Settings(show_win=False)) if b["t"] == "row"][1]["tag"]
    rows[1].update(delta=-1.0, no_bar=False)
    rows[1].update(avg_n=93)  # a random relic: the average of what it can be
    r1 = [b for b in blocks(up, _Settings(show_win=True)) if b["t"] == "row"][1]
    assert r1["bar"] is not None and r1["tag"] == w(lang, "bar_avg", 93) and "93" in r1["tag"]
    rows[1].update(avg_n=0)
    rows[1].update(chosen="Bash+, Defend+ ×2")  # the upgrades it would pick (Yummy Cookie)
    r1 = [b for b in blocks(up, _Settings(show_win=True)) if b["t"] == "row"][1]
    assert r1["bar"] is not None and r1["tag"] == w(lang, "bar_best_upg", "Bash+, Defend+ ×2")
    rows[1].update(chosen="")
    assert not any(b.get("pwin") or "ov_win" in str(b) for b in on)  # no win chance itself: SpireAdvisor shows it
    card = dict(base, kind="card", data={"ref_label": "Skip", "rows": [
        {"row": 1, "label": "Take A", "share": 0.7, "delta": 1.5, "ref": False, "reasons": []},
        {"row": 0, "label": "Skip", "share": 0.3, "delta": 0.0, "ref": True, "reasons": []}]},
        last_fight={"room": "Elite", "floor": 11, "lost": 16, "expected_start": 24.2})
    bl = blocks(card, _Settings(show_win=True, show_fight_hp=True))
    rws = [b for b in bl if b["t"] == "row"]
    assert rws[0]["bar"]["d"] == 1.5 and rws[1]["bar"] is None  # the reference has no bar
    assert "16" in bl[1]["text"] and "24" in bl[1]["text"]  # the last fight, under the title
    assert not any("16" in b.get("text", "") for b in blocks(card, _Settings(show_win=True, show_fight_hp=False)))

    route = dict(base, kind="route", data={"pick_row": 1, "routes": [], "rows": [
        {"row": 1, "label": "Elite", "share": 0.6, "reasons": ["r"], "first_type": "Elite"},
        {"row": 2, "label": "Shop", "share": 0.4, "reasons": [], "first_type": "Shop"}],
        "next_fights": {"Elite": {"n": 3, "lost": 15.3, "expected": 18.0, "source": "run"}},
        "status": {"strengths": [{"text": "Bulk Up+", "points": 6.5}], "weaknesses": [{"text": "Short on draw", "points": -2.5}],
                   "ready": {"text": "Ready.", "ok": True}}})
    full = blocks(route, _Settings(show_strengths=True, show_ready=True, show_next_fight=True))
    _check(full)
    elite = next(b for b in full if b["t"] == "row" and b["label"] == "Elite")
    assert "15" in elite["fight"] and "18" in elite["fight"] and w(lang, "nf_Elite") in elite["fight"]
    assert not next(b for b in full if b["t"] == "row" and b["label"] == "Shop")["fight"]
    bars = [b for b in full if b["t"] == "bars"]
    assert [x["d"] for b in bars for x in b["items"]] == [6.5, -2.5] and bars[0]["scale"] == 6.5
    assert any(b.get("style") == "good" and b["text"] == "Ready." for b in full)
    bare = blocks(route, _Settings())
    assert not any(b["t"] == "bars" or b.get("fight") or b.get("style") == "good" for b in bare)

    fight = dict(base, kind="fight", data={"fight": {"room": "Boss", "floor": 17, "start_hp": 61, "max_hp": 75,
                                                     "hp_now": 40, "lost": 21, "done": False,
                                                     "expected_start": 24.4, "expected_now": 26.0}})
    bl = blocks(fight, _Settings(show_fight_hp=True))
    _check(bl)
    assert bl[0]["text"] == w(lang, "ov_fight_Boss")
    # the model's prediction for the whole fight, when it began and now; then what it has cost: no minus signs
    assert any(b["t"] == "head" and b["text"] == w(lang, "ov_fight_pred") for b in bl)
    bars = [b for b in bl if b["t"] == "bars"]
    assert [round(x["d"]) for b in bars for x in b["items"]] == [24, 26, 21]
    assert bars[0]["scale"] == bars[1]["scale"] == 26  # one scale, so the bars compare
    healed = dict(card, last_fight={"room": "Monster", "floor": 3, "lost": -5, "expected_start": -1.4})
    text = blocks(healed, _Settings(show_fight_hp=True))[1]["text"]
    assert w(lang, "ov_last_fight_heal", w(lang, "fr_Monster"), 3, 5) in text and w(lang, "ov_last_fight_exp_gain", 1.4) in text


def test_the_fight_panel_and_its_switch():
    from whatif.fights import Fight

    a = _auto([("MAP", False), ("COMBAT", True)], show_fight_hp=True)
    assert a.target() is None  # no fight followed yet
    a._fights = SimpleNamespace(fights=lambda game: [Fight(1, 11, "Elite", 1, 60, 75, 40.0, 50, 42.0)])
    p = a.panel()
    assert p["kind"] == "fight" and p["status"] == "ready" and p["data"]["fight"]["lost"] == 10
    a.app.settings["show_fight_hp"] = False
    assert a.target() is None
    assert all(t[0] != "fight" for t in a._jobs())  # nothing to compute for it


def test_status_points():
    from types import SimpleNamespace as N

    from whatif import status
    from whatif.i18n import w

    facts = {"hp": 41, "max_hp": 75, "gold": 120}
    ab = lambda kind, label="", key=None, n=0: N(kind=kind, label=label, key=key, n=n)  # noqa: E731
    now = 0.90
    done = [(ab("card", "Hologram ×3"), 0.84), (ab("relic", "Vajra"), 0.88), (ab("card", "Hailstorm"), 0.92),
            (ab("gold", "Gold"), 0.895), (ab("hp", "HP"), 0.93), (ab("concept", key="draw"), 0.925),
            (ab("concept", key="aoe"), 0.89), (ab("boss", "Vantom", 7), 0.93), (ab("boss", "Vantom", 8), 0.92),
            (ab("elites", n=3), 0.85)]
    for lang in ("en", "zh"):
        out = status.summarise(lang, now, done, facts)
        good = [(x["text"], round(x["points"], 1)) for x in out["strengths"]]
        bad = [(x["text"], round(x["points"], 1)) for x in out["weaknesses"]]
        assert good[0] == (status.why._item("Hologram ×3", "card", lang), 6.0) and good[1][1] == 2.0
        assert len(good) == 2  # gold (0.5 points) is noise
        assert (w(lang, "st_hp", 41, 75), -3.0) in bad and (w(lang, "st_boss_bad", "Vantom"), -2.5) in bad
        assert (w(lang, "st_short", status.why._cname("draw", lang)), -2.5) in bad and len(bad) == 3
        assert out["ready"]["ok"] is True and "5.0" in out["ready"]["text"]
    worse = status.summarise("en", now, [(ab("elites", n=2), 0.93)], facts)
    assert worse["ready"]["ok"] is False


def test_next_rooms_are_numbered(link, run_exchanges):
    """The rooms you can go to next are numbered 1, 2, ... from left to right, in the labels and on the map:
    "left" and "right" don't say which room, when there are several on a side."""
    from whatif import labels
    from whatif.i18n import w

    S = link.S
    seen = 0
    for ex in run_exchanges:
        if ex.op != "infer" or not ex.frame:
            continue
        f = link.parse(ex.frame)
        if S.Kind(int(f.kind)).name != "MAP":
            continue
        nums = labels.next_node_numbers(link, f)
        if not nums:
            continue
        seen += 1
        nodes = f.table(S.Table.MAP_NODES)
        order = sorted(nums, key=lambda r: nums[r])
        assert sorted(nums.values()) == list(range(1, len(nums) + 1))
        cols = [int(nodes[r][S.MapNodeCol.COL]) for r in order]
        assert cols == sorted(cols)
        acts = f.table(S.Table.ACTIONS)
        for i, a in enumerate(acts):
            if int(a[S.ActionCol.VERB]) == S.Verb.TRAVEL:
                r = int(a[S.ActionCol.SRC_ROW])
                pt = link.vname("enum:MapPointType", int(nodes[r][S.MapNodeCol.POINT_TYPE]))
                for lang in ("en", "zh"):
                    assert labels.action_label(link, f, i, lang) == w(lang, "go", nums[r], w(lang, pt))
    if not seen:
        pytest.skip("no map screens in the logged runs")


def test_fights_from_a_logged_run(link, run_exchanges):
    """Every fight starts with the model's expectation and ends at the first screen outside combat; the next
    rooms get what such fights cost in this act."""
    from whatif import fights

    fl = fights.FightLog()
    for ex in run_exchanges:
        fl.feed(link, ex)
    allf = [x for g in fl.games.values() for x in g]
    done = [x for x in allf if x.done]
    if len(done) < 3:
        pytest.skip("too few fights in the logged runs")
    assert all(x.room in fights.ROOMS for x in allf)
    assert sum(x.expected_start is not None for x in done) >= len(done) - 1
    assert all(x.lost == x.start_hp - x.end_hp for x in done)
    x = done[0]
    avg = fights.averages(done, x.act, x.room)
    assert avg["n"] >= 1 and avg["lost"] == pytest.approx(
        sum(y.lost for y in done if (y.act, y.room) == (x.act, x.room)) / avg["n"])
    nf = fights.next_fights([], done, x.act, x.character)
    assert nf[x.room]["source"] == "logs"
    assert fights.next_fights(done, [], x.act, x.character)[x.room]["source"] == "run"


def test_upgrades_and_relic_choices(link, engine, run_exchanges):
    """Upgrade screens: one row per card, best first, the top ones saying what the upgrade changes. An Ancient's
    relic choices are named by their relics, and each has a win chance after taking it."""
    from whatif import labels, options, pickup, states
    from whatif.frame_edit import EditableFrame
    from whatif.i18n import w

    S = link.S
    ups = rel = 0
    for ex in run_exchanges:
        f = link.parse(ex.frame)
        if bool(f.gvals[int(S.G.IN_COMBAT)]) or ex.header.get("peek"):
            continue
        kind = S.Kind(int(f.kind)).name
        if kind == "CARD_SELECT" and int(f.kind_sub) == int(S.CardSelectSub.DECK_UPGRADE) and f.n_actions >= 3 and ups < 2:
            engine._picks.clear()
            for lang in ("en", "zh"):
                res = engine.picks(ex, lang, "card")
                assert res["upgrade"] and res["title"] == w(lang, "ov_upgrade")
                labs = [r["label"] for r in res["rows"]]
                assert len(labs) == len(set(labs))  # copies of a card are one choice
                top = res["rows"][0]
                assert res["pick_row"] == top["row"] and top["label"].startswith(w(lang, "upg_label", ""))
                # what the upgrade changes, or (an upgrade the catalog has no numbers for) to see the card
                assert top["reasons"][0].startswith(w(lang, "upg_change", "")[:3]) or \
                    top["reasons"][0] == w(lang, "upg_other"), (top["label"], top["reasons"])
                assert all("{" not in x and "%" not in x for r in res["rows"] for x in r["reasons"])
                assert 0 < res["now"]["pwin"] < 1 and res["now"]["floors"] >= 0
                assert sum(r["pwin"] is not None for r in res["rows"]) >= 2  # the deck after each upgrade
            ups += 1
        if kind == "EVENT":
            opt_rows = [r for r in range(len(f.table(S.Table.OPTIONS))) if labels.option_refs(link, f, r)[0]]
            if len(opt_rows) < 2 or rel >= 2:
                continue
            for r in opt_rows:
                lab = labels.option_label(link, f, r, "en")
                assert lab != "Relic Option" and labels.offered_item_label(link, f, r, "en") == lab
            src = EditableFrame.from_frame(link, f)
            base = states.after_room_map(src)
            held = lambda e: sum(int(x[int(S.RelicCol.ZONE)]) == states.OWNED for x in e.tab(S.Table.RELICS))  # noqa: E731
            for ch in options.choices(link, f, src, base, "en"):
                if ch.variants and not ch.is_ref:
                    try:
                        e = ch.variants[0][1](base.copy())
                    except pickup.Unbuildable:  # a random relic on pickup: no state, so no bar
                        continue
                    assert held(e) == held(base) + 1  # the relic (a swap gives one back and takes one)
                    e.frame()
            engine._picks.clear()
            res = engine.picks(ex, "en", "event")
            assert all(x["pwin"] is not None or x.get("no_bar") for x in res["rows"])  # a bar, or why not
            rel += 1
    if not ups and not rel:
        pytest.skip("no upgrade screen or relic choice in the logged runs")
