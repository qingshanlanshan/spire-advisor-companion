"""Our folders (and the move from the names before the rename) and finding the game wherever it is."""
from __future__ import annotations

from pathlib import Path

from companion import paths


def _fake_game(d: Path) -> Path:
    d.mkdir(parents=True)
    (d / paths.GAME_EXE).write_bytes(b"")
    return d


def test_the_game_reported_or_given_comes_first(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "user")
    monkeypatch.setattr(paths, "_steam_game_dirs", lambda: [])
    monkeypatch.delenv(paths.GAME_DIR_ENV, raising=False)
    assert paths.game_dir() is None
    given = _fake_game(tmp_path / "Games" / "StS2 anywhere")
    paths.remember_game_dir(given)  # install.py --game-dir
    assert paths.game_dir() == given.resolve()
    reported = _fake_game(tmp_path / "D" / "Slay the Spire 2")
    monkeypatch.setenv(paths.GAME_DIR_ENV, str(reported))  # the bridge mod's --game-dir
    assert paths.game_dirs() == [reported, given.resolve()]
    monkeypatch.setenv(paths.GAME_DIR_ENV, str(tmp_path / "nothing here"))
    assert paths.game_dir() == given.resolve()


def test_steam_libraries_on_any_drive(tmp_path, monkeypatch):
    steam = tmp_path / "Steam"
    lib2 = tmp_path / "E" / "SteamLibrary"
    (steam / "steamapps").mkdir(parents=True)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n "0" { "path" "%s" }\n "1" { "path" "%s" }\n}\n'
        % (str(steam).replace("\\", "\\\\"), str(lib2).replace("\\", "\\\\")), encoding="utf-8")
    (lib2 / "steamapps").mkdir(parents=True)
    (lib2 / "steamapps" / f"appmanifest_{paths.STS2_APP_ID}.acf").write_text(
        '"AppState"\n{\n "appid" "2868840"\n "installdir" "Slay the Spire 2 (renamed)"\n}\n', encoding="utf-8")
    game = _fake_game(lib2 / "steamapps" / "common" / "Slay the Spire 2 (renamed)")
    monkeypatch.setattr(paths, "_steam_roots", lambda: [steam])
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "user")
    monkeypatch.delenv(paths.GAME_DIR_ENV, raising=False)
    assert paths.steam_libraries() == [steam, lib2]
    assert paths.game_dir() == game


def test_folders_before_the_rename_are_used_until_moved(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert paths.home_dir() == tmp_path / paths.HOME_NAME  # a new install: the new names
    assert paths.companion_data_dir() == tmp_path / "Local" / paths.DATA_NAME
    (tmp_path / "Local" / paths.DATA_NAME).rmdir()
    old_data = tmp_path / "Local" / paths.OLD_DATA_NAME
    (old_data / "logs").mkdir(parents=True)
    (old_data / "logs" / "a.sarec.gz").write_bytes(b"x")
    (tmp_path / paths.OLD_HOME_NAME).mkdir()
    assert paths.home_dir() == tmp_path / paths.OLD_HOME_NAME  # an old install keeps working as it is
    assert paths.companion_data_dir() == old_data
    assert paths.move_old_data()  # the companion, as the game starts it
    assert paths.companion_data_dir() == tmp_path / "Local" / paths.DATA_NAME
    assert (tmp_path / "Local" / paths.DATA_NAME / "logs" / "a.sarec.gz").read_bytes() == b"x"
    assert not paths.move_old_data()  # nothing left to move


def test_install_moves_the_old_folder(tmp_path, monkeypatch):
    import install

    old, new = tmp_path / paths.OLD_HOME_NAME, tmp_path / paths.HOME_NAME
    (old / "app").mkdir(parents=True)
    (old / "app" / "settings.local.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(install, "OLD_HOME", old)
    monkeypatch.setattr(install, "HOME", new)
    monkeypatch.setattr(install.sys, "prefix", str(tmp_path / "elsewhere"))
    assert "Moved" in install.move_old_home()
    assert (new / "app" / "settings.local.json").is_file() and not old.exists()
    assert install.move_old_home() == ""  # done already
    old.mkdir()
    (old / "venv").mkdir()
    new.rename(tmp_path / "moved away")
    monkeypatch.setattr(install.sys, "prefix", str(old / "venv"))  # run by the old folder's own Python
    try:
        install.move_old_home()
        raise AssertionError("should have stopped")
    except SystemExit as e:
        assert "another Python" in str(e)
