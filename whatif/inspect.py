"""Look inside a companion recording.

    python -B -m whatif.inspect recordings/<file>.sarec            # one line per decision
    python -B -m whatif.inspect recordings/<file>.sarec --seq 42   # dump one frame's tables
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from companion import paths
from companion.recorder import read_recording
from whatif import labels
from whatif.modlink import ModLink


def _link() -> ModLink:
    inst = paths.find_mod_installs()[0]
    return ModLink(inst.server_dir, inst.vocab_dir, inst.version)


def _enum_name(enum: type, v: int) -> str:
    try:
        return enum(int(v)).name
    except ValueError:
        return str(int(v))


def summarize(link: ModLink, path: Path) -> None:
    S = link.S
    for ex in read_recording(path):
        if ex.op != "infer" or not ex.frame:
            print(f"{ex.seq:5d} {ex.op}")
            continue
        try:
            f = link.parse(ex.frame)
        except Exception as e:  # noqa: BLE001
            print(f"{ex.seq:5d} infer  <parse error {e}>")
            continue
        g = f.gvals
        verbs = Counter(_enum_name(S.Verb, v) for v in f.actions[:, int(S.ActionCol.VERB)])
        top = ""
        acts = (ex.reply or {}).get("actions") or []
        if acts:
            try:
                top = labels.action_label(link, f, int(acts[0]["row"]), "en") + f" {acts[0]['prob']:.0%}"
            except Exception as e:  # noqa: BLE001
                top = f"<label error {e}>"
        print(f"{ex.seq:5d} {_enum_name(S.Kind, f.kind):12s} sub={f.kind_sub:<3d} act={g[int(S.G.ACT_INDEX)]} "
              f"floor={g[int(S.G.TOTAL_FLOOR)]:<3d} ep={f.episode_id} step={f.step_id} prev={ex.header.get('prev_action')} "
              f"n_act={f.n_actions:<3d} {dict(verbs)} -> {top}")


def dump(link: ModLink, path: Path, seq: int, tables: list[str] | None) -> None:
    S = link.S
    ex = next((e for e in read_recording(path) if e.seq == seq), None)
    if ex is None:
        sys.exit(f"no exchange {seq}")
    f = link.parse(ex.frame)
    print("header:", {k: ex.header[k] for k in ex.header if k != "op"})
    print("frame:", f)
    gl = {G.name: int(f.gvals[int(G)]) for G in S.G if int(G) < len(f.gvals)}
    print("globals:", {k: v for k, v in gl.items() if v not in (0, -1)})
    cols = dict(zip(S.Table, S.COLUMNS))
    np.set_printoptions(linewidth=250)
    for t in S.Table:
        if tables and t.name not in tables:
            continue
        a = f.table(int(t))
        if not a.shape[0]:
            continue
        print(f"\n== {t.name} ({a.shape[0]} rows)")
        names = [c.name for c in cols[t]]
        print("    " + " ".join(f"{n[:9]:>9s}" for n in names))
        for i, r in enumerate(a):
            extra = ""
            if t == S.Table.CARDS:
                extra = "  " + labels.card_name(link, f, i)
            elif t == S.Table.RELICS:
                extra = "  " + link.title("relic", int(r[int(S.RelicCol.RELIC_ID)]))
            elif t == S.Table.ACTIONS:
                extra = "  " + labels.action_label(link, f, i, "en")
            print(f"{i:3d} " + " ".join(f"{int(v):9d}" for v in r) + extra)
    # trailers
    from whatif.frame_edit import EditableFrame

    ef = EditableFrame.from_frame(link, f)
    for tr in ef.trailers:
        if tables and str(tr.tid) not in tables and "TRAILERS" not in tables:
            continue
        print(f"\n== trailer {tr.tid} ({tr.rows.shape[0]} rows x {tr.ncols})")
        for i, r in enumerate(tr.rows[:60]):
            print(f"{i:3d} " + " ".join(f"{int(v):7d}" for v in r))
    if ex.reply:
        print("\nreply:", {k: ex.reply[k] for k in ("pwin", "value", "floors_pred", "model_file") if k in ex.reply})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--seq", type=int)
    ap.add_argument("--tables", nargs="*")
    a = ap.parse_args()
    link = _link()
    if a.seq is None:
        summarize(link, a.path)
    else:
        dump(link, a.path, a.seq, a.tables)


if __name__ == "__main__":
    main()
