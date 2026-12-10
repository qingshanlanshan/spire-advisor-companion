"""The box our mod draws in the game: what the companion sends it, what comes back, and the mod's JSON reader.

The drawing itself (bridge/Box.cs, Godot) runs only inside the game; these check everything around it.
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _app(tmp_path, panel=None):
    from companion.settings import Settings

    s = Settings(tmp_path / "s.json")
    app = SimpleNamespace(settings=s, url="http://127.0.0.1:1/", auto=SimpleNamespace(panel=lambda: panel),
                          brief=lambda: {"status": "ready", "mod_version": "1.7.4", "engine": "ready",
                                         "device": "GPU", "model": "m1-x", "bridge": True},
                          bridge=None)
    app.change_settings = s.update
    return app


class _Bridge:
    """Stands in for companion.bridge.Bridge: records what is sent to the mod."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self.alive, self.box_ok, self.box_have, self.box_err = True, True, 0, ""

    def send(self, data: bytes) -> None:
        self.sent.append(data)


def _boxes(sent: list[bytes]) -> list[dict]:
    """The boxes in what was sent, put back together the way the mod does."""
    parts: dict[int, dict[int, bytes]] = {}
    out = []
    for d in sent:
        head, _, body = d.partition(b"\n")
        f = head.decode("ascii").split()
        if f[0] != "SACB":
            continue
        ver, i, n = int(f[1]), int(f[2]), int(f[3])
        parts.setdefault(ver, {})[i] = body
        if len(parts[ver]) == n:
            out.append(json.loads(b"".join(parts[ver][k] for k in range(n)).decode("utf-8")))
    return out


def test_clickable_things_get_ids_and_bars_their_numbers(tmp_path):
    from companion.gamebox import prepare
    from companion.overlay import settings_blocks

    s = _app(tmp_path).settings
    s.update({"overlay_x": 0.2, "overlay_y": 0.3})
    acts: dict = {}
    bl = prepare([{"t": "header", "text": "x"}] + settings_blocks(s, "en") +
                 [{"t": "bars", "unit": "hp", "items": [{"text": "lost", "d": 12.4}]},
                  {"t": "row", "label": "Bash", "bar": {"d": -1.25, "scale": 2.0}}], "en", acts)
    assert acts[bl[0]["id"]] == {"do": "gear"}
    check = next(b for b in bl if b["t"] == "check" and b["key"] == "show_route")
    assert acts[check["id"]] == {"changes": {"show_route": False}}
    lang = next(b for b in bl if b["t"] == "choice")
    assert [o[2] == "" for o in lang["options"]] == [True, False]  # the chosen language isn't a button
    assert acts[lang["options"][1][2]] == {"changes": {"language": "zh"}}
    size = next(b for b in bl if b["t"] == "step" and b["key"] == "overlay_scale")
    assert acts[size["up_id"]] == {"changes": {"overlay_scale": 1.1}}
    reset = next(b for b in bl if b["t"] == "action" and b.get("changes"))
    assert acts[reset["id"]] == {"changes": {"overlay_x": -1.0, "overlay_y": -1.0}}
    page = next(b for b in bl if b["t"] == "action" and b.get("do"))
    assert acts[page["id"]] == {"do": "open_page"}
    from companion.overlay import bar_text

    assert bl[-2]["items"][0]["v"] == bar_text(12.4, "hp", "en") and "12" in bl[-2]["items"][0]["v"]
    assert bl[-1]["bar"]["v"] == bar_text(-1.25, "points", "en") and "1.2" in bl[-1]["bar"]["v"]
    assert len(set(acts)) == len(acts)


def test_the_box_is_sent_when_it_changes_and_again_when_the_mod_lacks_it(tmp_path):
    from companion.gamebox import GameBox

    app = _app(tmp_path)
    app.bridge = br = _Bridge()
    g = GameBox(app)
    assert g.active
    assert g.push() and not g.push()  # sent once; nothing new, nothing sent
    box = _boxes(br.sent)[-1]
    assert box["ver"] == g.ver and box["blocks"][0]["t"] == "header" and box["show"]
    assert box["x"] == -1.0 and box["scale"] == 1.0  # not moved: the mod puts it at the right
    br.box_have = g.ver - 1  # the mod didn't get it: the next heartbeat sends it again
    n = len(br.sent)
    g.on_heartbeat()
    assert len(br.sent) == n + 1 and _boxes(br.sent[n:])[0]["ver"] == g.ver
    br.box_have = g.ver  # it has it: just say it's current (so the mod knows the companion is there)
    g.on_heartbeat()
    assert br.sent[-1] == f"SACK {g.ver}\n".encode()
    app.settings.update({"language": "zh"})
    g.on_heartbeat()  # a change goes out at once
    assert _boxes(br.sent)[-1]["lang"] == "zh"


def test_a_big_box_comes_in_pieces(tmp_path, monkeypatch):
    from companion import gamebox

    monkeypatch.setattr(gamebox, "CHUNK", 200)
    app = _app(tmp_path, panel={"lang": "en", "kind": "deck", "floor": 3, "status": "ready", "data": {
        "relies": [{"text": "x" * 300}], "wants": [{"text": "日本語 " * 80}]}})
    app.bridge = br = _Bridge()
    g = gamebox.GameBox(app)
    g.push()
    assert len(br.sent) > 3 and all(len(d) <= 200 + 40 for d in br.sent)
    box = _boxes(br.sent)[0]
    assert any("日本語" in b.get("text", "") for b in box["blocks"])


def test_what_the_player_does_with_the_box(tmp_path, monkeypatch):
    from companion import gamebox

    app = _app(tmp_path)
    app.bridge = br = _Bridge()
    g = gamebox.GameBox(app)
    g.push()
    box = _boxes(br.sent)[-1]
    gear = box["blocks"][0]["id"]
    g.on_event({"ev": "act", "id": gear, "ver": g.ver})  # ⚙: the settings, in the box
    assert g.settings_open
    box = _boxes(br.sent)[-1]  # sent at once
    assert box["blocks"][1]["t"] == "title" and any(b["t"] == "check" for b in box["blocks"])
    check = next(b for b in box["blocks"] if b["t"] == "check" and b["key"] == "show_deck")
    g.on_event({"ev": "act", "id": check["id"], "ver": box["ver"]})
    assert app.settings.get("show_deck") is False
    g.on_event({"ev": "act", "id": check["id"], "ver": box["ver"] - 10})  # a click on a box long gone
    assert app.settings.get("show_deck") is False
    g.on_event({"ev": "act", "id": "a999", "ver": g.ver})  # nothing there
    g.on_event({"ev": "move", "x": 0.25, "y": 1.7})
    assert app.settings.get("overlay_x") == 0.25 and 0.9 < app.settings.get("overlay_y") <= 1.0  # kept inside
    assert _boxes(br.sent)[-1]["x"] == 0.25
    g.on_event({"ev": "reset"})
    assert app.settings.get("overlay_x") == -1.0
    opened = []
    monkeypatch.setattr(gamebox.webbrowser, "open", lambda url: opened.append(url))
    page = next(b for b in _boxes(br.sent)[-1]["blocks"] if b["t"] == "action" and not b.get("changes"))
    g.on_event({"ev": "act", "id": page["id"], "ver": g.ver})
    time.sleep(0.2)
    assert opened == ["http://127.0.0.1:1/"]
    g.on_event({"ev": "move", "x": "?"})  # nonsense is ignored
    g.on_event({"ev": "act", "id": gear, "ver": g.ver})
    assert not g.settings_open


def test_the_window_stays_hidden_while_the_mod_draws_the_box(tmp_path):
    from companion.gamebox import GameBox

    app = _app(tmp_path)
    app.bridge = br = _Bridge()
    app.gamebox = g = GameBox(app)
    assert g.active
    br.box_ok = False  # an older mod, or its box failed: the window draws it
    br.box_err = "NullReferenceException: x"
    assert not g.active and "NullReference" in g.error
    br.box_ok, br.alive = True, False  # the game is gone
    assert not g.active


def test_the_exchange_over_udp(tmp_path):
    """The companion's bridge socket and a stand-in for the mod: heartbeat, box, click, keepalive."""
    from companion.bridge import Bridge
    from companion.gamebox import GameBox

    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    app = _app(tmp_path)
    br = Bridge(port)
    app.bridge = br
    g = GameBox(app)
    br.on_event, br.on_heartbeat = g.on_event, g.on_heartbeat
    br.start()
    mod = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    mod.bind(("127.0.0.1", 0))
    mod.settimeout(5)
    try:
        def beat(have: int) -> None:
            mod.sendto(json.dumps({"v": 1, "pid": 1, "open": [], "box": {"ok": 1, "have": have}}).encode(),
                       ("127.0.0.1", port))

        beat(0)
        data, src = mod.recvfrom(65535)
        assert src[1] == port and data.startswith(b"SACB ")  # from the companion's own port, as the mod checks
        box = _boxes([data])[0]
        assert br.box_ok and br.addr == mod.getsockname()
        beat(box["ver"])
        assert mod.recvfrom(65535)[0] == f"SACK {box['ver']}\n".encode()
        mod.sendto(json.dumps({"v": 1, "pid": 1, "ev": "act", "id": box["blocks"][0]["id"], "ver": box["ver"]}).encode(),
                   ("127.0.0.1", port))
        data, _ = mod.recvfrom(65535)
        assert _boxes([data])[0]["blocks"][1]["t"] == "title"  # ⚙ opened the settings, sent at once
        mod.sendto(json.dumps({"v": 1, "pid": 1, "open": [], "box": {"ok": 0, "err": "no fonts"}}).encode(),
                   ("127.0.0.1", port))
        time.sleep(0.3)
        assert not br.box_ok and br.box_err == "no fonts"
    finally:
        mod.close()
        br.stop()


# ---------------------------------------------------------------------- the mod's JSON reader (C#, no Godot)
HARNESS = r"""
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using SpireAdvisorCompanion;

static class Check
{
    static void Write(StringBuilder sb, object v)
    {
        if (v == null) sb.Append("null");
        else if (v is bool) sb.Append((bool)v ? "true" : "false");
        else if (v is double) sb.Append(((double)v).ToString("R", CultureInfo.InvariantCulture));
        else if (v is string) sb.Append(MiniJson.Quote((string)v));
        else if (v is List<object>)
        {
            sb.Append('[');
            bool first = true;
            foreach (object x in (List<object>)v) { if (!first) sb.Append(','); first = false; Write(sb, x); }
            sb.Append(']');
        }
        else
        {
            sb.Append('{');
            bool first = true;
            foreach (KeyValuePair<string, object> kv in (Dictionary<string, object>)v)
            {
                if (!first) sb.Append(',');
                first = false;
                sb.Append(MiniJson.Quote(kv.Key)).Append(':');
                Write(sb, kv.Value);
            }
            sb.Append('}');
        }
    }

    static int Main(string[] args)
    {
        string text = File.ReadAllText(args[0], Encoding.UTF8);
        StringBuilder sb = new StringBuilder();
        Write(sb, MiniJson.Parse(text));
        File.WriteAllText(args[1], sb.ToString(), new UTF8Encoding(false));
        try { MiniJson.Parse("{\"a\": [1, 2"); return 2; } catch (FormatException) { }
        return 0;
    }
}
"""


def test_the_mods_json_reader(tmp_path):
    sys.path.insert(0, str(ROOT / "bridge"))
    try:
        import build
    finally:
        sys.path.pop(0)
    csc = build.csc_path()
    if csc is None:
        pytest.skip("no C# compiler")
    (tmp_path / "Check.cs").write_text(HARNESS, encoding="utf-8")
    exe = tmp_path / "check.exe"
    r = subprocess.run([str(csc), "/nologo", "/codepage:65001", f"/out:{exe}", str(ROOT / "bridge" / "MiniJson.cs"),
                        str(tmp_path / "Check.cs")], capture_output=True, timeout=120)
    assert r.returncode == 0, r.stdout.decode("gbk", errors="replace")
    from companion.gamebox import GameBox

    g = GameBox(_app(tmp_path, panel={"lang": "zh", "kind": "deck", "floor": 3, "status": "ready", "data": {
        "relies": [{"text": "依赖 \"引号\" \\ 反斜杠\t制表"}], "pwin": 0.4123}}))
    m, _ = g.model()
    m["extra"] = {"nums": [0, -1.5, 1e-7, 123456789.25, 2 ** 40], "empty": {}, "list": [], "t": True, "n": None,
                  "esc": "line\nbreak \u0001 ⚙ \U0001F600"}
    for name, text in (("ascii", json.dumps(m)), ("utf8", json.dumps(m, ensure_ascii=False, indent=1))):
        src, out = tmp_path / f"{name}.json", tmp_path / f"{name}.out.json"
        src.write_text(text, encoding="utf-8")
        r = subprocess.run([str(exe), str(src), str(out)], capture_output=True, timeout=60)
        assert r.returncode == 0, (name, r.stdout, r.stderr)
        assert json.loads(out.read_text(encoding="utf-8")) == json.loads(text), name
