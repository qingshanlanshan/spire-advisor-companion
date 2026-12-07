"""Editable copies of SpireAdvisor frames.

A frame is a binary payload (header, GLOBAL vector, 16-table directory and data, then a chain of
trailer tables, each with its own 5-word entry). :class:`EditableFrame` copies it into writable
numpy arrays, offers row operations that keep every row pointer consistent (the mod's schema
publishes its pointer map: ``POINTERS``, ``DYNAMIC_POINTERS``, ``SLICES``; trailer references are
listed below), and packs the result back into a payload the mod's tokenizer accepts.

Table hashes in the directory are written as 0: nothing on the inference path reads them
(``parse_frame(verify_hashes=False)``, the tokenizer only copies them).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

import numpy as np

_DIR = struct.Struct("<5i")


@dataclass
class Trailer:
    tid: int
    ncols: int
    rows: np.ndarray  # (n, ncols) int32, writable


class Spec:
    """Pointer map of one schema version (built once per mod schema module)."""

    def __init__(self, S: Any) -> None:
        self.S = S
        T = S.Table
        self.n_tables = int(S.N_TABLES)
        self.n_cols = tuple(int(c) for c in S.N_COLS)
        self.static = [(int(t), int(c), int(tgt)) for (t, c), tgt in S.POINTERS.items()]
        self.dynamic = [(int(t), int(tc), int(rc)) for t, tc, rc in S.DYNAMIC_POINTERS]
        self.slices = [(int(s.owner), int(s.off_col), int(s.cnt_col), int(s.child), int(s.child_owner_row_col),
                        None if s.child_owner_table_col is None else int(s.child_owner_table_col)) for s in S.SLICES]
        # static pointers whose row cannot exist without its target (deleted with it); the others become -1
        self.cascade_static = {
            (int(T.MAP_EDGES), int(S.MapEdgeCol.FROM_NODE_ROW)), (int(T.MAP_EDGES), int(S.MapEdgeCol.TO_NODE_ROW)),
            (int(T.POWERS), int(S.PowerCol.OWNER_ROW)), (int(T.INTENTS), int(S.IntentCol.OWNER_ROW)),
        }
        C, M, K, P = int(T.CREATURES), int(T.MAP_NODES), int(T.CARDS), int(T.POTIONS)
        self.trailer_static: dict[tuple[int, int], list[tuple[int, int, bool]]] = {}
        self.trailer_dynamic: dict[tuple[int, int], list[tuple[int, int]]] = {}
        self.trailer_sort: dict[tuple[int, int], list[int]] = {}

        def st(tid: int, nc: int, col: int, tgt: int, cascade: bool = True) -> None:
            self.trailer_static.setdefault((int(tid), int(nc)), []).append((int(col), tgt, cascade))

        if hasattr(S, "ForecastCol"):
            st(S.FORECAST_TABLE, S.FORECAST_N_COLS, S.ForecastCol.OWNER_ROW, C)
        if hasattr(S, "CALC_TABLES"):
            ct, cn = S.CALC_TABLES, S.CALC_N_COLS
            st(ct[0], cn[0], S.TurnCol.OWNER_ROW, C)
            st(ct[1], cn[1], S.FoeCol.OWNER_ROW, C)
            st(ct[2], cn[2], S.RouteCol.OWNER_ROW, M)
        if hasattr(S, "STRUCT_REF_TABLE"):
            key = (int(S.STRUCT_REF_TABLE), int(S.STRUCT_REF_N_COLS))
            R = S.StructRefCol
            self.trailer_dynamic.setdefault(key, []).append((int(R.OWNER_TABLE), int(R.OWNER_ROW)))
            self.trailer_sort[key] = [int(R.OWNER_TABLE), int(R.OWNER_ROW), int(R.ROLE), int(R.VOCAB_ID),
                                      int(R.UPGRADE_LEVEL), int(R.ENCHANT_ID)]
        if hasattr(S, "PUB_V2_TABLES"):
            pt, pn = S.PUB_V2_TABLES, S.PUB_V2_N_COLS
            key = (int(pt[1]), int(pn[1]))
            self.trailer_dynamic.setdefault(key, []).append((int(S.PubCardMetaCol.OWNER_TABLE),
                                                             int(S.PubCardMetaCol.OWNER_ROW)))
            self.trailer_sort[key] = list(range(int(S.PubCardMetaCol.COUNT)))
            st(pt[2], pn[2], S.PubFoePassiveCol.OWNER_ROW, C)
            st(pt[3], pn[3], S.PubCardRowExtraCol.OWNER_CARD_ROW, K)
            X = S.PubCardRowExtraCol
            self.trailer_sort[(int(pt[3]), int(pn[3]))] = [int(X.OWNER_CARD_ROW), int(X.MAD_SCIENCE_CARD_TYPE),
                                                           int(X.MAD_SCIENCE_RIDER)]
            if len(pt) > 4:
                st(pt[4], pn[4], S.PubMapNodeOddsCol.OWNER_MAP_NODE_ROW, M)
                self.trailer_sort[(int(pt[4]), int(pn[4]))] = [int(S.PubMapNodeOddsCol.OWNER_MAP_NODE_ROW)]
        if hasattr(S, "CALC5_TABLES"):
            t5, n5 = S.CALC5_TABLES, S.CALC5_N_COLS
            st(t5[0], n5[0], S.PotCalcCol.OWNER_POTION_ROW, P)
            st(t5[0], n5[0], S.PotCalcCol.BEST_TARGET_ROW, C, cascade=False)
            st(t5[1], n5[1], S.CardXCalcCol.OWNER_CARD_ROW, K)
            st(t5[1], n5[1], S.CardXCalcCol.BEST_FOE_ROW, C, cascade=False)
            st(t5[2], n5[2], S.FoeCalc5Col.OWNER_ROW, C)
        if hasattr(S, "CALC6_TABLES"):
            t6, n6 = S.CALC6_TABLES, S.CALC6_N_COLS
            st(t6[0], n6[0], S.FoeCalc6Col.OWNER_ROW, C)
            st(t6[1], n6[1], S.TurnCalc6Col.OWNER_ROW, C)
        self.action_sort = [int(c) for c in S.ACTION_SORT_COLS]
        V = S.VarCol
        self.var_sort = [int(V.OWNER_TABLE), int(V.OWNER_ROW), int(V.TARGET_ROW), int(V.VAR_ID)]


_SPECS: dict[int, Spec] = {}


def spec_for(S: Any) -> Spec:
    sp = _SPECS.get(id(S))
    if sp is None:
        sp = _SPECS[id(S)] = Spec(S)
    return sp


def _lexsort_rows(a: np.ndarray, cols: Sequence[int]) -> np.ndarray:
    if a.shape[0] < 2:
        return np.arange(a.shape[0])
    return np.lexsort(tuple(a[:, c] for c in reversed(list(cols))))


class EditableFrame:
    """Writable copy of a frame. Row edits go through the methods so pointers stay consistent."""

    def __init__(self, link: Any, header: np.ndarray, glob: np.ndarray, tables: list[np.ndarray],
                 trailers: list[Trailer]) -> None:
        self.link = link
        self.S = link.S
        self.sp = spec_for(link.S)
        self.header = header
        self.g = glob
        self.t = tables
        self.trailers = trailers
        # original row index of every current row (-1 = inserted), per main table
        self.row_ids = [np.arange(a.shape[0], dtype=np.int64) for a in tables]

    # ------------------------------------------------------------------ construction / packing
    @classmethod
    def from_frame(cls, link: Any, f: Any) -> "EditableFrame":
        S = link.S
        if f.elided:
            raise ValueError("frame has elided tables")
        nt = int(S.N_TABLES)
        header = np.array(f.header, dtype=np.int32)
        glob = np.array(f.glob, dtype=np.int32)
        tables = [np.array(f.table(t), dtype=np.int32).reshape(-1, int(S.N_COLS[t])) for t in range(nt)]
        payload = bytes(f.payload)
        pos = int(S.DATA_OFFSET) + sum(a.size for a in tables) * int(S.WORD)
        trailers: list[Trailer] = []
        while pos < len(payload):
            tid, nr, nc, off, _h = _DIR.unpack_from(payload, pos)
            arr = np.frombuffer(payload, dtype="<i4", count=nr * nc, offset=off).reshape(nr, nc).astype(np.int32)
            trailers.append(Trailer(tid, nc, arr))
            pos = off + nr * nc * int(S.WORD)
        return cls(link, header, glob, tables, trailers)

    @classmethod
    def from_bytes(cls, link: Any, payload: bytes) -> "EditableFrame":
        return cls.from_frame(link, link.parse(payload))

    def copy(self) -> "EditableFrame":
        e = EditableFrame(self.link, self.header.copy(), self.g.copy(), [a.copy() for a in self.t],
                          [Trailer(tr.tid, tr.ncols, tr.rows.copy()) for tr in self.trailers])
        e.row_ids = [r.copy() for r in self.row_ids]
        return e

    def current_row(self, table: Any, original: int) -> int:
        """Where an original row of ``table`` is now (-1 if deleted)."""
        hits = np.flatnonzero(self.row_ids[int(table)] == int(original))
        return int(hits[0]) if hits.size else -1

    def pack(self) -> bytes:
        S = self.S
        H, word, stride = S.H, int(S.WORD), int(S.DIR_STRIDE)
        nt = int(S.N_TABLES)
        d = np.zeros((nt, stride), dtype=np.int32)
        off = int(S.DATA_OFFSET)
        body: list[bytes] = []
        for t in range(nt):
            a = np.ascontiguousarray(self.t[t], dtype="<i4")
            d[t] = (t, a.shape[0], int(S.N_COLS[t]), off, 0)
            b = a.tobytes()
            body.append(b)
            off += len(b)
        for tr in self.trailers:
            a = np.ascontiguousarray(tr.rows, dtype="<i4")
            body.append(_DIR.pack(tr.tid, a.shape[0], tr.ncols, off + stride * word, 0))
            b = a.tobytes()
            body.append(b)
            off += stride * word + len(b)
        h = self.header.copy()
        h[int(H.N_TABLES)] = nt + len(self.trailers)
        h[int(H.FRAME_BYTES)] = off
        h[int(H.N_ACTIONS)] = self.t[int(S.Table.ACTIONS)].shape[0]
        h[int(H.FLAGS)] = int(h[int(H.FLAGS)]) & ~int(S.FrameFlag.ELIDED)
        h[int(H.AUTO_STEPS)] = 0
        head = (np.ascontiguousarray(h, dtype="<i4").tobytes() + np.ascontiguousarray(self.g, dtype="<i4").tobytes()
                + np.ascontiguousarray(d, dtype="<i4").tobytes())
        out = head + b"".join(body)
        assert len(out) == off, (len(out), off)
        return out

    def frame(self) -> Any:
        return self.link.parse(self.pack())

    def problems(self) -> list[str]:
        return list(self.link.proto.frame_problems(self.frame()))

    # ------------------------------------------------------------------ accessors
    def tab(self, t: Any) -> np.ndarray:
        return self.t[int(t)]

    def trailer(self, tid: int, ncols: int | None = None) -> Trailer | None:
        for tr in self.trailers:
            if tr.tid == int(tid) and (ncols is None or tr.ncols == int(ncols)):
                return tr
        return None

    def gset(self, idx: Any, value: int) -> None:
        self.g[int(idx)] = int(value)

    def gget(self, idx: Any) -> int:
        return int(self.g[int(idx)])

    # ------------------------------------------------------------------ row operations
    def _remap(self, maps: dict[int, np.ndarray]) -> None:
        """Rewrite every pointer into a table in ``maps`` (old row -> new row, -1 = gone)."""
        sp = self.sp

        def apply(col: np.ndarray, m: np.ndarray) -> np.ndarray:
            ok = (col >= 0) & (col < m.shape[0])
            out = col.copy()
            out[ok] = m[col[ok]]
            return out

        for t, c, tgt in sp.static:
            if tgt in maps and self.t[t].shape[0]:
                self.t[t][:, c] = apply(self.t[t][:, c], maps[tgt])
        for t, tc, rc in sp.dynamic:
            a = self.t[t]
            if not a.shape[0]:
                continue
            for tgt, m in maps.items():
                sel = a[:, tc] == tgt
                if sel.any():
                    a[sel, rc] = apply(a[sel, rc], m)
        for tr in self.trailers:
            key = (tr.tid, tr.ncols)
            a = tr.rows
            if not a.shape[0]:
                continue
            for c, tgt, _cas in sp.trailer_static.get(key, ()):
                if tgt in maps:
                    a[:, c] = apply(a[:, c], maps[tgt])
            for tc, rc in sp.trailer_dynamic.get(key, ()):
                for tgt, m in maps.items():
                    sel = a[:, tc] == tgt
                    if sel.any():
                        a[sel, rc] = apply(a[sel, rc], m)

    def delete_rows(self, table: Any, rows: Iterable[int]) -> None:
        """Delete rows of a main table and everything that cannot exist without them."""
        sp = self.sp
        dels: dict[int, set[int]] = {int(table): {int(r) for r in rows}}
        tr_dels: dict[int, set[int]] = {}
        work = [int(table)]
        while work:
            T = work.pop()
            gone = np.array(sorted(dels[T]), dtype=np.int64)
            if not gone.size:
                continue

            def mark(t: int, idx: np.ndarray) -> None:
                s = dels.setdefault(t, set())
                new = set(int(i) for i in idx) - s
                if new:
                    s |= new
                    work.append(t)

            for owner, _o, _c, child, orc, otc in sp.slices:
                if owner != T or not self.t[child].shape[0]:
                    continue
                a = self.t[child]
                sel = np.isin(a[:, orc], gone)
                if otc is not None:
                    sel &= a[:, otc] == T
                mark(child, np.flatnonzero(sel))
            for t, tc, rc in sp.dynamic:
                a = self.t[t]
                if a.shape[0]:
                    mark(t, np.flatnonzero((a[:, tc] == T) & np.isin(a[:, rc], gone)))
            for t, c, tgt in sp.static:
                if tgt == T and (t, c) in sp.cascade_static and self.t[t].shape[0]:
                    mark(t, np.flatnonzero(np.isin(self.t[t][:, c], gone)))
            for i, tr in enumerate(self.trailers):
                key = (tr.tid, tr.ncols)
                a = tr.rows
                if not a.shape[0]:
                    continue
                sel = np.zeros(a.shape[0], dtype=bool)
                for c, tgt, cas in sp.trailer_static.get(key, ()):
                    if tgt == T and cas:
                        sel |= np.isin(a[:, c], gone)
                for tc, rc in sp.trailer_dynamic.get(key, ()):
                    sel |= (a[:, tc] == T) & np.isin(a[:, rc], gone)
                if sel.any():
                    tr_dels.setdefault(i, set()).update(int(x) for x in np.flatnonzero(sel))

        maps: dict[int, np.ndarray] = {}
        for t, s in dels.items():
            n = self.t[t].shape[0]
            keep = np.ones(n, dtype=bool)
            keep[[r for r in s if 0 <= r < n]] = False
            m = np.full(n, -1, dtype=np.int64)
            m[keep] = np.arange(int(keep.sum()))
            maps[t] = m
            self.t[t] = self.t[t][keep]
            self.row_ids[t] = self.row_ids[t][keep]
        for i, s in tr_dels.items():
            keep = np.ones(self.trailers[i].rows.shape[0], dtype=bool)
            keep[sorted(s)] = False
            self.trailers[i].rows = self.trailers[i].rows[keep]
        self._remap(maps)
        self.recompute_slices()

    def insert_rows(self, table: Any, new_rows: np.ndarray, at: int) -> list[int]:
        """Insert rows before index ``at`` (pointers into the table shift); returns the new row indices.

        The new rows' own pointer columns must already use the indices of the table *after* insertion.
        """
        T = int(table)
        new_rows = np.asarray(new_rows, dtype=np.int32).reshape(-1, self.sp.n_cols[T])
        k = new_rows.shape[0]
        a = self.t[T]
        n = a.shape[0]
        at = max(0, min(int(at), n))
        m = np.arange(n, dtype=np.int64)
        m[at:] += k
        # remap existing pointers first (new rows are not yet in the table, so they are untouched)
        self._remap({T: m})
        self.t[T] = np.concatenate([a[:at], new_rows, a[at:]], axis=0) if n else new_rows.copy()
        ids = self.row_ids[T]
        self.row_ids[T] = np.concatenate([ids[:at], np.full(k, -1, dtype=np.int64), ids[at:]])
        return list(range(at, at + k))

    def reorder(self, table: Any, order: Sequence[int]) -> None:
        """Put rows in a new order (``order[j]`` = old index of new row j); pointers follow."""
        T = int(table)
        order = np.asarray(order, dtype=np.int64)
        m = np.empty(order.shape[0], dtype=np.int64)
        m[order] = np.arange(order.shape[0])
        self.t[T] = self.t[T][order]
        self.row_ids[T] = self.row_ids[T][order]
        self._remap({T: m})
        self.recompute_slices()

    def add_trailer_rows(self, tid: int, ncols: int, rows: np.ndarray) -> None:
        tr = self.trailer(tid, ncols)
        if tr is None:
            raise KeyError(f"frame has no trailer table {tid}")
        tr.rows = np.concatenate([tr.rows, np.asarray(rows, dtype=np.int32).reshape(-1, ncols)], axis=0)

    # ------------------------------------------------------------------ canonical forms
    def recompute_slices(self) -> None:
        """Rebuild every owner's (off, cnt) from the child rows (children must be grouped by owner)."""
        for owner, oc, cc, child, orc, otc in self.sp.slices:
            own = self.t[owner]
            if not own.shape[0]:
                continue
            own[:, oc] = -1
            own[:, cc] = 0
            ch = self.t[child]
            if not ch.shape[0]:
                continue
            sel = np.ones(ch.shape[0], dtype=bool) if otc is None else ch[:, otc] == owner
            idx = np.flatnonzero(sel)
            if not idx.size:
                continue
            rows = ch[idx, orc]
            start = 0
            while start < idx.size:
                r = int(rows[start])
                end = start
                while end + 1 < idx.size and int(rows[end + 1]) == r and idx[end + 1] == idx[end] + 1:
                    end += 1
                if 0 <= r < own.shape[0]:
                    if own[r, cc] != 0:
                        raise ValueError(f"table {child}: rows of owner {owner}:{r} are not contiguous")
                    own[r, oc] = int(idx[start])
                    own[r, cc] = end - start + 1
                start = end + 1

    def sort_canonical(self) -> None:
        """Restore the canonical orders of VARS, ACTIONS and the sorted trailer tables."""
        S, sp = self.S, self.sp
        V = int(S.Table.VARS)
        if self.t[V].shape[0] > 1:
            order = _lexsort_rows(self.t[V], sp.var_sort)
            if (order != np.arange(order.size)).any():
                self.t[V] = self.t[V][order]  # nothing points into VARS except the slices
                self.row_ids[V] = self.row_ids[V][order]
        A = int(S.Table.ACTIONS)
        if self.t[A].shape[0] > 1:
            order = _lexsort_rows(self.t[A], sp.action_sort)
            self.t[A] = self.t[A][order]  # nothing points into ACTIONS
            self.row_ids[A] = self.row_ids[A][order]
        for tr in self.trailers:
            cols = sp.trailer_sort.get((tr.tid, tr.ncols))
            if cols and tr.rows.shape[0] > 1:
                tr.rows = tr.rows[_lexsort_rows(tr.rows, cols)]
        self.recompute_slices()
