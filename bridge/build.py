"""Build the bridge (SpireAdvisorCompanion.dll), the mod part of our drop-in folder, against the installed game.

It is compiled with the C# compiler that ships with Windows (.NET Framework 4), referencing the game's own .NET
assemblies, so no SDK is needed. install.py puts it in the drop-in folder (``<game>/mods/SpireAdvisorCompanion``)
with the companion; SpireAdvisor's folder is never touched.

It is built two ways: for the GitHub drop-in folder (it starts the companion with the game), and with ``--box``
for the Steam Workshop, whose rules let no mod start programs or call native code: that one only draws the box,
and the add-on from GitHub starts the companion (see Notice.cs). ``scan`` checks a built dll for what Mega Crit's
review turns down.

    python bridge/build.py [--game <folder>] [--box]    builds bridge/build/[box/]SpireAdvisorCompanion.dll
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "SpireAdvisorCompanion"
GAME_DIR_NAME = "Slay the Spire 2"
REFS = ("System.Private.CoreLib.dll", "System.Runtime.dll", "System.Collections.dll", "System.Net.Primitives.dll",
        "System.Net.Sockets.dll", "System.Diagnostics.Process.dll", "System.ComponentModel.Primitives.dll",
        "netstandard.dll", "GodotSharp.dll", "sts2.dll")


def csc_path() -> Path | None:
    root = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET"
    for fw in ("Framework64", "Framework"):
        p = root / fw / "v4.0.30319" / "csc.exe"
        if p.is_file():
            return p
    return None


def game_dir() -> Path | None:
    sys.path.insert(0, str(HERE.parent))
    try:
        from companion import paths
    finally:
        sys.path.pop(0)
    return paths.game_dir()  # the one install.py was given or found, else any Steam library's


def data_dir(game: Path) -> Path:
    for d in sorted(game.glob("data_*")):
        if (d / "sts2.dll").is_file():
            return d
    raise FileNotFoundError(f"the game's sts2.dll was not found under {game}")


# What Mega Crit's review rejects (megacrit.com/sts2-mod-rules), as names in a dll's metadata: starting or stopping
# programs, native code, and loading or making code at runtime. The Workshop build must have none of them.
FORBIDDEN = ("Process", "ProcessStartInfo", "DllImportAttribute", "NativeLibrary", "Marshal", "LoadFrom",
             "LoadFile", "DynamicMethod", "AssemblyBuilder", "TypeBuilder", "LoadResourcePack")


def scan(dll: Path) -> list[str]:
    """The forbidden names a built dll refers to (none for the Workshop build). Names in .NET metadata are
    stored once each, ending in a zero byte, so a whole name is matched, not a part of a longer one."""
    data = dll.read_bytes()
    return [n for n in FORBIDDEN if re.search(rb"\x00" + n.encode("ascii") + rb"\x00", data)]


def build(game: Path, out_dir: Path, box: bool = False) -> Path:
    csc = csc_path()
    if csc is None:
        raise FileNotFoundError("the C# compiler of .NET Framework 4 (csc.exe) was not found")
    data = data_dir(game)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{NAME}.dll"
    cmd = [str(csc), "/nologo", "/noconfig", "/nostdlib+", "/target:library", "/optimize+", "/warn:0",
           "/codepage:65001", f"/out:{out}", *(["/define:BOX"] if box else []), *[f"/reference:{data / r}" for r in REFS if (data / r).is_file()],
           *[str(f) for f in sources()]]
    r = subprocess.run(cmd, capture_output=True, timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    text = (r.stdout + r.stderr).decode("utf-8", errors="replace").strip()
    if r.returncode != 0 or not out.is_file():
        raise RuntimeError(f"building the bridge failed:\n{text}")
    return out


def sources() -> list[Path]:
    """The mod's C# files: the bridge, the box drawn in the game, the JSON reader, the Workshop build's notice."""
    return sorted(HERE.glob("*.cs"))


def up_to_date(dll: Path, game: Path | None = None) -> bool:
    """Is ``dll`` newer than its sources, and than the game files it's compiled against when ``game`` is given
    (so the game, which may have it loaded, needn't get a new one)?"""
    deps = list(sources())
    if game is not None:
        try:
            data = data_dir(game)
        except FileNotFoundError:
            pass  # building will say so
        else:
            deps += [data / r for r in REFS if (data / r).is_file()]
    try:
        return dll.stat().st_mtime >= max(f.stat().st_mtime for f in deps)
    except (OSError, ValueError):
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--game", type=Path, help="game folder (default: found through Steam)")
    ap.add_argument("--box", action="store_true", help="the Steam Workshop build (draws the box, starts nothing)")
    args = ap.parse_args(argv)
    game = args.game or game_dir()
    if game is None:
        print("Slay the Spire 2 was not found in your Steam libraries; pass --game <folder>.")
        return 1
    out = build(game, HERE / "build" / ("box" if args.box else ""), box=args.box)
    print("built", out)
    bad = scan(out)
    if bad:
        print("refers to", ", ".join(bad), "(fine for GitHub; the Workshop build must not)")
    return 1 if args.box and bad else 0


if __name__ == "__main__":
    sys.exit(main())
