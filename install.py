r"""Put the drop-in folder together: into the game's mods (to play from this checkout), or as release zips.

The drop-in folder, ``<game>\mods\SpireAdvisorCompanion``, is all a player needs: the bridge mod
(SpireAdvisorCompanion.dll and .json; the game loads it right after SpireAdvisor, and not at all without it) and
the companion's code. When the game starts, the bridge runs launch.py, which runs the companion with
SpireAdvisor's own Python (read-only), or with our own if setup-python.cmd made one. Nothing is written to the
folder while playing: settings, logs and caches go to ``%LOCALAPPDATA%\SpireAdvisorCompanion``.
SpireAdvisor's folder is never touched.

    python install.py                      build the folder into the game's mods (close the game first)
    python install.py --zip dist           make the release zips in dist (below)
    python install.py --workshop workshop\upload   put the Steam Workshop upload folder together (see below)
    python install.py --game-dir "D:\Games\Slay the Spire 2"   when the game isn't found by itself
    python install.py --uninstall          take the folder out of the game's mods

The game is looked for in every Steam library (any drive); ``--game-dir`` is remembered for later runs. Needs
only the standard library, and the game installed (the bridge is compiled against the game's own files).

There are two ways to get the companion, and two zips for GitHub's release page:
- ``SpireAdvisorCompanion-<version>.zip``: the drop-in folder, to unzip into the game's mods. Its bridge starts
  the companion with the game.
- ``SpireAdvisorCompanion-Addon-<version>.zip``: the add-on, for players who got the box from the Steam Workshop
  (whose rules let no mod start programs). "Install add-on.cmd" in it sets up a helper that starts the
  companion when the game starts (addon.py).

The Workshop folder is what Mega Crit's uploader (github.com/megacrit/sts2-mod-uploader) takes:
``ModUploader.exe upload -w workshop\upload`` with Steam running, then ``ModUploader.exe status -w
workshop\upload`` to see whether the upload passed their review. It holds ``content`` (only the box: the bridge
built without anything that starts programs, its manifest, the licence), ``workshop.json`` (from
workshop\workshop.template.json and the descriptions next to it) and ``image.png``. Upload private first; the
uploader's ``mod_id.txt`` and ``uploaded_content.txt`` stay in the folder between runs and are what later
uploads and status checks need.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
from companion import paths  # noqa: E402 - standard library only
import addon  # noqa: E402 - the add-on's installer (its files go into the add-on zip)

sys.path.pop(0)
HOME = Path.home() / paths.HOME_NAME
OLD_HOME = Path.home() / paths.OLD_HOME_NAME  # before the rename
NAME = paths.MOD_NAME
DIRS = ("companion", "whatif")
FILES = ("launch.py", "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "requirements.txt", "setup-python.cmd",
         "setup-python.ps1", "uninstall.cmd", "Start SpireAdvisor + Companion.cmd")
SKIP = {"__pycache__", ".pytest_cache", "build"}
# The Workshop item is the box only: the bridge built without starting anything, and no code but the dll (Mega
# Crit's review takes only C# and GDScript, and no starting of programs). Steam installs and removes it itself.
WORKSHOP_FILES = ("LICENSE",)
BOX_DESCRIPTION = ("The in-game box of SpireAdvisor Companion: why SpireAdvisor picks what it picks, with the "
                   "reasons for each card, relic, event choice and route, win-chance bars and more. Needs SpireAdvisor "
                   "and the Companion add-on from GitHub, which fills the box; until it runs, the box says where to get "
                   "it. Read-only; starts no programs and changes nothing in the game, your saves or SpireAdvisor.")
ADDON_NAME = f"{NAME}-Addon"
WORKSHOP_SRC = SRC / "workshop"
WORKSHOP_KEEP = {"mod_id.txt", "uploaded_content.txt", "mod-uploader.log", "previews"}  # the uploader's own
IMAGE_LIMIT = 1024 * 1024  # Steam's limit for Workshop images
DESCRIPTION_LIMIT = 8000  # bytes
SHORTCUT_NAME = "SpireAdvisor Companion.lnk"  # earlier versions' desktop shortcut (the overlay opens the page now)
OLD_SHORTCUTS = (SHORTCUT_NAME, "SpireAdvisor What-If.lnk")
OLD_LINK_KEY = r"Software\Classes\spirewhatif"  # an earlier version's link; Chrome would not pass it on

_SHORTCUT_PS = r"""
$path = Join-Path ([Environment]::GetFolderPath('Desktop')) $env:SW_NAME
if ($env:SW_REMOVE) { if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path; 'removed' }; exit 0 }
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$s.TargetPath = $env:SW_TARGET
$s.Arguments = $env:SW_ARGS
$s.WorkingDirectory = $env:SW_DIR
$s.IconLocation = $env:SW_ICON
$s.Description = 'Start SpireAdvisor Companion and open its page'
$s.Save()
$path
"""


def _sync_dir(src: Path, dst: Path) -> int:
    """Make ``dst`` match ``src`` (code only); returns the number of files written."""
    n = 0
    dst.mkdir(parents=True, exist_ok=True)
    want = {p.name for p in src.iterdir() if p.name not in SKIP and p.suffix != ".pyc"}
    for p in dst.iterdir():
        if p.name not in want and p.name not in SKIP:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    for name in sorted(want):
        s, d = src / name, dst / name
        if s.is_dir():
            n += _sync_dir(s, d)
        elif not d.is_file() or d.read_bytes() != s.read_bytes():
            shutil.copy2(s, d)
            n += 1
    return n


def shortcut(pyw: Path | None, remove: bool = True, name: str = SHORTCUT_NAME) -> str:
    """Remove a desktop shortcut of an earlier version; returns its path ("" if there was none)."""
    env = dict(os.environ, SW_NAME=name, SW_REMOVE="1")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SHORTCUT_PS], env=env,
                         capture_output=True, text=True, errors="replace", timeout=60,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return (out.stdout or "").strip() if out.returncode == 0 else ""


def remove_old_link() -> bool:
    """Remove the ``spirewhatif://`` link an earlier version registered."""
    try:
        import winreg
    except ImportError:
        return False

    def delete(path: str) -> None:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                delete(path + "\\" + sub)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)

    try:
        delete(OLD_LINK_KEY)
        return True
    except FileNotFoundError:
        return False


def _inside(p: Path | str, folder: Path) -> bool:
    try:
        Path(p).resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def move_old_home() -> str:
    """Move our folder of before the rename (``.spire-whatif``: our own Python environment, if one was made) to
    the new name; returns what happened, or raises SystemExit with what to do when it can't be moved yet."""
    if HOME.exists() or not OLD_HOME.is_dir():
        return ""
    if _inside(sys.prefix, OLD_HOME):
        base = getattr(sys, "_base_executable", "") or "py"
        raise SystemExit(f"{OLD_HOME} has to be renamed to {HOME}, and this Python runs from inside it.\n"
                         f"Close the game, then run install.py with another Python, e.g.:\n"
                         f'  & "{base}" "{Path(__file__).resolve()}"')
    for _ in range(10):
        try:
            os.rename(OLD_HOME, HOME)
            return f"Moved {OLD_HOME} to {HOME}."
        except OSError:
            time.sleep(0.5)
    raise SystemExit(f"Could not rename {OLD_HOME} to {HOME}: something in it is in use (the companion runs from\n"
                     f"there while the game is open). Close the game, then run install.py again.")


def _bridge():
    sys.path.insert(0, str(SRC / "bridge"))
    try:
        import build as bridge_build  # bridge/build.py
    finally:
        sys.path.pop(0)
    return bridge_build


def version() -> str:
    return str(json.loads((SRC / "bridge" / f"{NAME}.json").read_text(encoding="utf-8"))["version"])


def manifest(box: bool = False) -> bytes:
    """The mod's manifest; the Workshop box's says it needs the add-on."""
    raw = (SRC / "bridge" / f"{NAME}.json").read_bytes()
    if not box:
        return raw
    m = json.loads(raw.decode("utf-8"))
    m["description"] = BOX_DESCRIPTION
    return (json.dumps(m, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def assemble(dest: Path, game: Path, files: tuple[str, ...] = FILES, box: bool = False) -> int:
    """Make ``dest`` the drop-in folder (code, scripts, the bridge built against ``game``), or with ``box`` the
    Workshop's box (the bridge built to start nothing, its manifest, ``files``); returns the number of files
    written. A dll the running game has loaded can't be replaced: close the game first."""
    dest.mkdir(parents=True, exist_ok=True)
    dirs = () if box else DIRS
    want = set(dirs) | set(files) | {f"{NAME}.dll", f"{NAME}.json"}
    for p in dest.iterdir():
        if p.name not in want and p.name not in SKIP:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    n = sum(_sync_dir(SRC / d, dest / d) for d in dirs)
    for f in files:
        s, d = SRC / f, dest / f
        if not s.is_file():
            raise FileNotFoundError(s)
        if not d.is_file() or d.read_bytes() != s.read_bytes():
            shutil.copy2(s, d)
            n += 1
    b = _bridge()
    dll = dest / f"{NAME}.dll"
    # also after a game update (it's compiled against the game's own files), and when it's the other build
    if not b.up_to_date(dll, game) or bool(b.scan(dll)) == box:
        with tempfile.TemporaryDirectory() as tmp:
            built = b.build(game, Path(tmp), box=box)
            try:
                shutil.copy2(built, dll)
            except PermissionError as e:
                raise SystemExit("The game has the bridge loaded; close the game and run install.py again.") from e
        n += 1
    if box and b.scan(dll):
        raise SystemExit(f"The Workshop build of the bridge refers to {', '.join(b.scan(dll))}, which Mega Crit's "
                         "review turns down.")
    man, data = dest / f"{NAME}.json", manifest(box)
    if not man.is_file() or man.read_bytes() != data:
        man.write_bytes(data)
        n += 1
    return n


def _zip_folder(folder: Path, out: Path) -> Path:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file() and f.suffix not in (".pyc", ".pyo", ".log") and "__pycache__" not in f.parts:
                z.write(f, f.relative_to(folder.parent).as_posix())
    return out


def make_zip(out_dir: Path, game: Path) -> list[Path]:
    """The release zips: the drop-in folder, and the add-on for the Workshop's box."""
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / NAME
        assemble(folder, game)
        made.append(_zip_folder(folder, out_dir / f"{NAME}-{version()}.zip"))
        folder = Path(tmp) / ADDON_NAME
        addon.copy_files(SRC, folder)
        made.append(_zip_folder(folder, out_dir / f"{ADDON_NAME}-{version()}.zip"))
    return made


def workshop_config(version: str, published: bool) -> dict:
    """workshop.json for the uploader: the template, the descriptions (English, then Chinese) and the change
    note. Before the first upload it is private; after that its visibility is left as set on Steam."""
    cfg = json.loads((WORKSHOP_SRC / "workshop.template.json").read_text(encoding="utf-8"))
    parts = [(WORKSHOP_SRC / f"description_{lang}.txt").read_text(encoding="utf-8").strip() for lang in ("en", "zh")]
    cfg["description"] = "\n\n".join(parts).replace("{version}", version)
    if len(cfg["description"].encode("utf-8")) > DESCRIPTION_LIMIT:
        raise SystemExit(f"The Workshop description is over {DESCRIPTION_LIMIT} bytes; shorten workshop\\description_*.txt.")
    note = WORKSHOP_SRC / "changenote.txt"
    cfg["changeNote"] = f"v{version}" + (": " + note.read_text(encoding="utf-8").strip() if note.is_file() else "")
    if published:
        cfg.pop("visibility", None)  # leave it as it is on Steam
    else:
        cfg["visibility"] = "private"
    return cfg


def make_workshop(out: Path, game: Path) -> Path:
    """Put the uploader's workspace together in ``out``; the uploader's own files there are kept."""
    out.mkdir(parents=True, exist_ok=True)
    for p in out.iterdir():
        if p.name not in WORKSHOP_KEEP | {"content", "workshop.json", "image.png"}:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    content = out / "content"
    assemble(content, game, WORKSHOP_FILES, box=True)
    for p in sorted(content.rglob("*"), reverse=True):  # nothing left over from running or testing
        if p.name == "__pycache__" and p.is_dir():
            shutil.rmtree(p)
        elif p.is_file() and p.suffix in (".pyc", ".pyo", ".log"):
            p.unlink()
    image = WORKSHOP_SRC / "images" / "cover.png"
    if image.stat().st_size >= IMAGE_LIMIT:
        raise SystemExit(f"{image} is over 1 MB, Steam's limit for Workshop images.")
    shutil.copy2(image, out / "image.png")
    cfg = workshop_config(version(), published=(out / "mod_id.txt").is_file())
    (out / "workshop.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def remove_old_parts(game: Path | None) -> list[str]:
    """Take out what earlier versions installed: the bridge's own folder, the desktop shortcut, the link."""
    done = []
    if game is not None:
        old = game / "mods" / paths.OLD_BRIDGE_NAME
        if old.is_dir():
            try:
                shutil.rmtree(old)
                done.append(f"Removed the old bridge folder {old}.")
            except PermissionError as e:
                raise SystemExit(f"The game has the old bridge loaded ({old}); close the game and run install.py "
                                 "again.") from e
    for name in OLD_SHORTCUTS:
        if shortcut(None, remove=True, name=name):
            done.append(f"Removed the desktop shortcut {name[:-4]!r} (the overlay's settings open the page now).")
    if remove_old_link():
        done.append("Removed the old spirewhatif:// link.")
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--zip", type=Path, metavar="DIR", help="make a release zip in DIR instead of installing")
    ap.add_argument("--workshop", type=Path, metavar="DIR",
                    help="put the Steam Workshop upload folder together in DIR instead of installing")
    ap.add_argument("--game-dir", help="the game's folder (the one with SlayTheSpire2.exe), if it isn't found")
    ap.add_argument("--uninstall", action="store_true", help="take the folder out of the game's mods")
    args = ap.parse_args(argv)
    if args.game_dir:
        if not paths.is_game_dir(args.game_dir):
            print(f"{args.game_dir} has no {paths.GAME_EXE}; give the folder the game is installed in.")
            return 1
        paths.remember_game_dir(Path(args.game_dir))
    game = paths.game_dir()
    if game is None:
        print("Slay the Spire 2 was not found in any Steam library. Run install.py again with the game's folder\n"
              '(the one with SlayTheSpire2.exe):  install.py --game-dir "D:\\Games\\Slay the Spire 2"')
        return 1
    if args.uninstall:
        dest = game / "mods" / NAME
        if dest.is_dir():
            try:
                shutil.rmtree(dest)
            except PermissionError:
                print(f"The game has {dest} loaded; close the game and run this again.")
                return 1
            print(f"Removed {dest}.")
        else:
            print(f"{dest} wasn't there.")
        for line in remove_old_parts(game):
            print(line)
        print(f"Settings and logs stay in {paths.companion_data_dir()}; our own Python environment, if one was "
              f"made, in {HOME}. Delete them to remove everything.")
        return 0
    if args.zip:
        full, add = make_zip(args.zip, game)
        print(f"Made {full}: unzip it into the game's mods folder.")
        print(f"Made {add}: the add-on for the Workshop's box; unzip it anywhere and run \"Install add-on.cmd\".")
        return 0
    if args.workshop:
        out = make_workshop(args.workshop, game)
        print(f"Made the Workshop upload folder {out}. With Steam running, upload it with Mega Crit's uploader:\n"
              f'  ModUploader.exe upload -w "{out}"\n'
              f'and see whether it passed their review with:  ModUploader.exe status -w "{out}"')
        return 0
    if paths.remembered_game_dir() is None:
        paths.remember_game_dir(game)
    moved = move_old_home()
    if moved:
        print(moved)
    dest = game / "mods" / NAME
    print(f"Wrote {assemble(dest, game)} changed files to {dest}")
    for line in remove_old_parts(game):
        print(line)
    if (HOME / "app").is_dir():
        print(f"{HOME / 'app'} is no longer used (its settings are carried over the next time the companion "
              "starts); you can delete it after that.")
    own = paths.own_python()
    print(f"The companion will run with {own} (our own environment)" if own else
          "The companion will run with SpireAdvisor's own Python.")
    print("Restart the game to load the new folder.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
