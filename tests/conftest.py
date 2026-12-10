"""Shared fixtures: the installed mod (read-only), recorded screens, and the GPU engine.

Missing pieces skip, they don't fail: no mod -> frame tests skip; no recordings -> recorded-screen tests
skip; no CUDA -> GPU tests skip.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from companion import paths as _paths  # noqa: E402



def recording_files() -> list[Path]:
    dirs = {d.resolve() for d in (ROOT / "recordings", _paths.recordings_dir(), _paths.home_dir() / "app" / "recordings")
            if d.is_dir()}
    return sorted((p for d in dirs for p in d.glob("*.sarec")), key=lambda p: p.name)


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

    exs = [e for r in recording_files() for e in read_recording(r) if e.op == "infer" and e.frame]
    if not exs:
        pytest.skip("no recordings (start the companion with --record and play a few screens)")
    return exs


@pytest.fixture(scope="session")
def engine(link):
    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("no CUDA")
    from companion import paths
    from whatif.engine import Engine

    return Engine(link, paths.find_mod_installs()[0])


@pytest.fixture(scope="session")
def run_exchanges(link):
    """Screens from the newest runs logged by earlier versions (local data, like the recordings)."""
    from companion import paths
    from companion.recorder import read_recording

    d = paths.companion_data_dir()
    files = sorted((p for sub in ("logs", "runs") for p in (d / sub).glob("*.sarec.gz")), key=lambda p: p.name)[-3:]
    exs = [e for p in files for e in read_recording(p) if e.op == "infer" and e.frame]
    if not exs:
        pytest.skip("no logged runs (play with the companion running)")
    return exs
