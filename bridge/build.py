"""Build the bridge mod (SpireAdvisorCompanionBridge.dll) against the installed game, and install or remove it.

The bridge is our own small mod in its own folder, ``<game>/mods/SpireAdvisorCompanionBridge``; SpireAdvisor's folder is
never touched. It is compiled with the C# compiler that ships with Windows (.NET Framework 4), referencing the
game's own .NET assemblies, so no SDK is needed.

    python bridge/build.py [--install | --uninstall]
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "SpireAdvisorCompanionBridge"
GAME_DIR_NAME = "Slay the Spire 2"
REFS = ("System.Private.CoreLib.dll", "System.Runtime.dll", "System.Collections.dll", "System.Net.Primitives.dll",
        "System.Net.Sockets.dll", "System.Diagnostics.Process.dll", "System.ComponentModel.Primitives.dll",
        "netstandard.dll", "GodotSharp.dll", "sts2.dll")
CFG = "companion.cfg"  # where the companion is, for the bridge to start it with the game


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
    for lib in paths.steam_libraries():
        d = lib / "steamapps" / "common" / GAME_DIR_NAME
        if (d / "SlayTheSpire2.exe").is_file():
            return d
    return None


def data_dir(game: Path) -> Path:
    for d in sorted(game.glob("data_*")):
        if (d / "sts2.dll").is_file():
            return d
    raise FileNotFoundError(f"the game's sts2.dll was not found under {game}")


def build(game: Path, out_dir: Path) -> Path:
    csc = csc_path()
    if csc is None:
        raise FileNotFoundError("the C# compiler of .NET Framework 4 (csc.exe) was not found")
    data = data_dir(game)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{NAME}.dll"
    cmd = [str(csc), "/nologo", "/noconfig", "/nostdlib+", "/target:library", "/optimize+", "/warn:0",
           f"/out:{out}", *[f"/reference:{data / r}" for r in REFS if (data / r).is_file()],
           str(HERE / f"{NAME}.cs")]
    r = subprocess.run(cmd, capture_output=True, timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    text = (r.stdout + r.stderr).decode("utf-8", errors="replace").strip()
    if r.returncode != 0 or not out.is_file():
        raise RuntimeError(f"building the bridge failed:\n{text}")
    return out


def mod_folder(game: Path) -> Path:
    return game / "mods" / NAME


def up_to_date(dll: Path) -> bool:
    """Is the installed dll newer than its source (so the game, which may have it loaded, needn't get a new one)?"""
    try:
        return dll.stat().st_mtime >= (HERE / f"{NAME}.cs").stat().st_mtime
    except OSError:
        return False


def install(game: Path, python: Path | None = None, launch: Path | None = None) -> Path:
    """Build and copy the mod; with ``python`` and ``launch``, also tell it how to start the companion."""
    dest = mod_folder(game)
    dest.mkdir(parents=True, exist_ok=True)
    if not up_to_date(dest / f"{NAME}.dll"):
        with tempfile.TemporaryDirectory() as tmp:
            dll = build(game, Path(tmp))
            try:
                shutil.copy2(dll, dest / dll.name)
            except PermissionError as e:
                raise RuntimeError("the game is running with the bridge loaded; close the game and run install.py "
                                   "again") from e
    shutil.copy2(HERE / f"{NAME}.json", dest / f"{NAME}.json")
    cfg = dest / CFG
    if python is not None and launch is not None:
        cfg.write_text(f"python={python}\nlaunch={launch}\n", encoding="utf-8")
    elif cfg.is_file():
        cfg.unlink()
    return dest


def uninstall(game: Path) -> bool:
    dest = mod_folder(game)
    if not dest.is_dir():
        return False
    for f in (dest / f"{NAME}.dll", dest / f"{NAME}.json", dest / CFG):
        if f.is_file():
            f.unlink()
    try:
        dest.rmdir()  # only if nothing else is in it
    except OSError:
        pass
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--install", action="store_true")
    g.add_argument("--uninstall", action="store_true")
    ap.add_argument("--game", type=Path, help="game folder (default: found through Steam)")
    args = ap.parse_args(argv)
    game = args.game or game_dir()
    if game is None:
        print("Slay the Spire 2 was not found in your Steam libraries; pass --game <folder>.")
        return 1
    if args.uninstall:
        print("removed" if uninstall(game) else "not installed", mod_folder(game))
    elif args.install:
        print("installed", install(game))
    else:
        print("built", build(game, HERE / "build"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
