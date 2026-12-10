"""Analysis engine behind the overlay: the route plan (map), card rewards, reasons for event and card choices, and
the deck check.

Everything runs on the GPU copy of the model the mod's server is currently using, in the companion's own process;
the mod's advice is never touched.
"""
from __future__ import annotations

import logging
import math
import re
import sys
import threading
import time
import types
from dataclasses import dataclass, field
from typing import Any


def _drop_stale_siblings() -> None:
    """After a hot reload the ``whatif`` package (and its subpackages) can still hold the old submodules
    as attributes, and ``from . import x`` returns those instead of loading the new code. Drop every
    attribute whose module is no longer the one in ``sys.modules``, so the imports below are fresh.
    The companion always imports this module first after a reload (for ``screen_panel``).
    """
    root = __package__ or "whatif"
    for name, pkg in list(sys.modules.items()):
        if pkg is None or not (name == root or name.startswith(root + ".")):
            continue
        for attr, val in list(vars(pkg).items()):
            if (isinstance(val, types.ModuleType) and val.__name__.startswith(root + ".")
                    and sys.modules.get(val.__name__) is not val):
                delattr(pkg, attr)


_drop_stale_siblings()

from . import concepts, factors, labels, names, options, pickup, probes, route, states, status, upgrades, wants  # noqa: E402
from .frame_edit import EditableFrame  # noqa: E402
from .i18n import w  # noqa: E402
from .reasons import concept_text, template, why  # noqa: E402

log = logging.getLogger("whatif.engine")

_NONCOMBAT_SELECT = ("SIMPLE_GRID", "SIMPLE_GRID_REWARDS", "DECK_UPGRADE", "DECK_TRANSFORM", "DECK_ENCHANT",
                     "DECK_REMOVAL", "DECK_GENERIC", "CHOOSE_A_CARD")


def screen_panel(kind: str, kind_sub: int, in_combat: bool) -> str | None:
    """The overlay panel for a decision screen: route | card | event | choice, or None (no panel)."""
    if kind == "MAP":
        return "route"
    if in_combat:
        return None
    if kind == "CARD_REWARD":
        return "card"
    if kind == "EVENT":
        return "event"
    if kind == "BUNDLE":
        return "choice"
    if kind == "CARD_SELECT":
        try:
            from spire.schema import CardSelectSub as C

            ok = {int(getattr(C, n)) for n in _NONCOMBAT_SELECT if hasattr(C, n)}
        except Exception:  # noqa: BLE001
            ok = {1, 2, 7, 8, 9, 10, 11, 12}
        return "choice" if int(kind_sub) in ok else None
    return None


@dataclass
class Result:
    """The made-up state and its numbers for one choice (its best variant)."""
    row: int
    label: str
    sub: str
    state: EditableFrame
    pwin: float
    floors: float


@dataclass
class Analysis:
    seq: int
    lang: str
    mode: str | None
    frame: Any
    src: EditableFrame
    base: EditableFrame | None = None
    choices: list[options.Choice] = field(default_factory=list)
    results: dict[int, Result] = field(default_factory=dict)  # action row -> best variant
    ref: Result | None = None  # skip / leave, or "no change"
    branches: list[route.Branch] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    used: list[factors.Ablation] = field(default_factory=list)  # shared ablations behind the row reasons
    drops: dict[int, list[float]] = field(default_factory=dict)  # action row -> drop per ablation
    pick: dict[int, float] = field(default_factory=dict)  # map, card reward: row -> model score on the real screen
    pick_alt: list[tuple[factors.Ablation, dict[int, float]]] = field(default_factory=list)  # the same per change
    wants: wants.Wants | None = None  # card reward: every pool card scored in this reward
    now: tuple[float, float] | None = None  # the real screen's win chance and expected floors


def _chosen_label(link: Any, e: EditableFrame, lang: str) -> str:
    """The upgrades picked for an option, by name ("Bash+, Defend+ ×2")."""
    n: dict[tuple[int, int], int] = {}
    for cid, lvl, _ in e.chosen_upgrades:
        n[(cid, lvl + 1)] = n.get((cid, lvl + 1), 0) + 1
    sep = "、" if lang == "zh" else ", "
    return sep.join(names.card(link, cid, lvl, lang) + (f" ×{k}" if k > 1 else "") for (cid, lvl), k in n.items())


class Engine:
    def __init__(self, link: Any, inst: Any) -> None:
        from companion import paths

        from .runner import Runner

        self.link = link
        self.inst = inst
        self.runner = Runner(link, inst.vocab_dir, paths.models_dir(inst))
        self.device_name = self.runner.device_name
        self._lock = threading.Lock()
        self._cache: dict[tuple[int, str], Analysis] = {}
        self._picks: dict[tuple[int, str, str], dict] = {}

    # ------------------------------------------------------------------ shared
    def _load(self, ex: Any) -> Any:
        rep = ex.reply or {}
        mf = rep.get("model_file")
        if not mf:
            raise RuntimeError("the mod's reply names no model file")
        self.runner.model_for(mf)
        if self.runner.uses_history:
            log.warning("model uses public history; what-ifs are scored without it")
        return self.link.parse(ex.frame)

    def _analysis(self, ex: Any, lang: str, cache: bool = True) -> Analysis:
        """``cache=False`` for exchanges that aren't the live ones (run review): their seq numbers are their own."""
        key = (ex.seq, lang)
        if cache and key in self._cache:
            return self._cache[key]
        f = self._load(ex)
        link = self.link
        mode = options.support(link, int(f.kind), int(f.kind_sub))
        if mode not in ("map", "card_reward"):
            mode = None  # other screens: reasons from the model's pick only (``picks``), or the deck check
        src = EditableFrame.from_frame(link, f)
        an = Analysis(ex.seq, lang, mode, f, src)
        if mode == "map":
            self._analyse_map(an)
        elif mode is not None:
            self._analyse_options(an)
        if cache:
            self._cache = {k: v for k, v in self._cache.items() if k[0] >= ex.seq - 3}
            self._cache[key] = an
        return an

    def _analyse_map(self, an: Analysis) -> None:
        """Route plan, and what moves the model's pick on the real map screen, in one batch.

        Win chances of "standing on" each next node don't rank the next step: the room itself (the fight, the
        event) can't be simulated, and it is most of the difference. The model's own scores of the real screen
        already weigh the room, so the reasons come from those, one change (card, relic, HP, gold) at a time.
        """
        plan = route.prepare(an.src)
        rows = sorted(plan.first)
        extra, used = self._pick_frames(an, rows, on_map=True)
        n = len(plan.order)
        evs = self.runner.evaluate([plan.frames[k].frame() for k in plan.order] + extra)
        an.branches = route.finish(plan, evs[:n])
        self._store_pick(an, rows, evs[n:], used)

    def _pick_frames(self, an: Analysis, rows: list[int], *, adds_cards: bool = False,
                     on_map: bool = False) -> tuple[list[Any], list[tuple[factors.Ablation, list[int]]]]:
        """The real screen, then one copy per probe (``whatif.probes``: your cards, relics, potions, HP, gold,
        what the deck lacks, the act's boss, the elites left)."""
        A = int(self.link.S.Table.ACTIONS)
        frames = [an.src.frame()]
        used: list[tuple[factors.Ablation, list[int]]] = []
        if len(rows) >= 2:
            for ab in probes.for_screen(an.src, an.lang, adds_cards=adds_cards, on_map=on_map):
                try:
                    x = an.src.copy()
                    ab.edit(x)
                    cur = [x.current_row(A, r) for r in rows]
                    if sum(c >= 0 for c in cur) < 2:  # the change may take options away (a card to upgrade)
                        continue
                    frames.append(x.frame())
                    used.append((ab, cur))
                except Exception as e:  # noqa: BLE001 - skip a change that can't be made on this screen
                    log.info("skipped pick factor %s: %s", ab.label, e)
        return frames, used

    @staticmethod
    def _store_pick(an: Analysis, rows: list[int], evs: list[Any], used: list[tuple[factors.Ablation, list[int]]]) -> None:
        """``evs``: the real screen first, then one per change, as ``_pick_frames`` built them."""
        an.pick = {r: float(evs[0].logits[r]) for r in rows}
        an.pick_alt = [(ab, {r: float(evs[1 + k].logits[c]) for r, c in zip(rows, cur) if c >= 0})
                       for k, (ab, cur) in enumerate(used)]
        an.now = (float(evs[0].pwin), float(evs[0].floors))

    def _analyse_options(self, an: Analysis) -> None:
        """Every choice's made-up state, then the shared ablations behind the row reasons.

        One batch when every choice has one state; two when some have several (Smith, card removal),
        because only each choice's best variant is explained.
        """
        link, lang = self.link, an.lang
        card = an.mode == "card_reward"
        try:
            an.base = states.after_room_map(an.src)
        except states.StateError:
            if not card:
                raise
            an.base = None  # e.g. the boss's card reward: the next act's map isn't known yet
            an.errors.append(w(lang, "no_after_state"))
        an.choices = options.choices(link, an.frame, an.src, an.base, lang)
        jobs: list[tuple[options.Choice, str, EditableFrame]] = []
        for ch in an.choices:
            if an.base is None:
                break
            for sub, apply in ch.variants:
                try:
                    jobs.append((ch, sub, pickup.settled(apply(an.base.copy()))))
                except Exception as e:  # noqa: BLE001 - this variant can't be built; others still can
                    log.info("variant %s / %s failed: %s", ch.label, sub, e)
                    if isinstance(e, states.StateError) and not ch.note:
                        ch.note = str(e)
        need_base = an.base is not None and not any(ch.is_ref for ch in an.choices)
        multi = len(jobs) != len({id(ch) for ch, _, _ in jobs})
        sides = [e for _, _, e in jobs]
        extra, used = ([], [])
        if not card and not multi and len(sides) >= 2:
            extra, used = factors.ablated_frames(sides, factors.shared_ablations(sides, lang))
        # card rewards: the reasons come from the model's pick on the real screen (win chances after each card
        # sit within noise of each other on most screens), and every pool card is scored in this reward
        pick_rows: list[int] = []
        pick_frames: list[Any] = []
        pick_used: list[tuple[factors.Ablation, list[int]]] = []
        wplan = None
        if card:
            pick_rows = [ch.row for ch in an.choices if ch.variants]
            pick_frames, pick_used = self._pick_frames(an, pick_rows, adds_cards=True)
            try:
                wplan = wants.prepare(link, an.src, [ch.row for ch in an.choices if ch.is_ref])
            except Exception:  # noqa: BLE001 - the rest of the comparison still stands
                log.exception("want-list failed")
        want_frames = [x.frame() for x in wplan.frames] if wplan else []
        frames = ([e.frame() for e in sides] + ([an.base.frame()] if need_base else []) + extra + pick_frames
                  + want_frames)
        evs = self.runner.evaluate(frames) if frames else []
        if card:
            k0 = len(frames) - len(pick_frames) - len(want_frames)
            pev = evs[k0:k0 + len(pick_frames)]
            self._store_pick(an, pick_rows, pev, pick_used)
            if wplan is not None:
                an.wants = wants.finish(link, an.src, wplan, pev[0].logits, evs[k0 + len(pick_frames):])
        for (ch, sub, e), ev in zip(jobs, evs):
            cur = an.results.get(ch.row)
            if cur is None or ev.pwin > cur.pwin:
                an.results[ch.row] = Result(ch.row, ch.label, sub, e, ev.pwin, ev.floors)
        refs = [an.results[ch.row] for ch in an.choices if ch.is_ref and ch.row in an.results]
        if refs:
            an.ref = refs[0]
        elif need_base:
            ev = evs[len(sides)]
            an.ref = Result(-1, w(lang, "no_change"), "", an.base, ev.pwin, ev.floors)
        rows = sorted(an.results)
        if used:
            d = factors.drops(evs[:len(sides)], evs[len(sides) + int(need_base):], len(sides), len(used))
            by_row = {ch.row: d[j] for j, (ch, _, _) in enumerate(jobs)}
            an.used, an.drops = used, {r: by_row[r] for r in rows}
        elif not card and multi and len(rows) >= 2:  # explain the best variant of every choice
            best_sides = [an.results[r].state for r in rows]
            extra, used = factors.ablated_frames(best_sides, factors.shared_ablations(best_sides, lang))
            if used:
                evs2 = self.runner.evaluate([e.frame() for e in best_sides] + extra)
                d = factors.drops(evs2[:len(rows)], evs2[len(rows):], len(rows), len(used))
                an.used, an.drops = used, {r: d[j] for j, r in enumerate(rows)}

    # ------------------------------------------------------------------ Compare options
    def compare(self, ex: Any, history: Any = None, lang: str = "en", cache: bool = True) -> dict:
        t0 = time.perf_counter()
        with self._lock:
            an = self._analysis(ex, lang, cache)
        if an.mode is None:
            raise RuntimeError("no route or card-reward analysis for this screen")
        out: dict[str, Any] = {"rows": [], "routes": [], "notes": [], "device": self.device_name}
        if an.mode == "map":
            self._compare_map(ex, an, out)
        elif an.mode == "card_reward":
            self._compare_cards(ex, an, out)
        out["now"] = {"pwin": an.now[0], "floors": an.now[1]} if an.now else None
        out["ms"] = 1000 * (time.perf_counter() - t0)
        return out

    def _compare_map(self, ex: Any, an: Analysis, out: dict) -> None:
        """The model's pick, the route it plans after each next node, the map to draw, and what moves the pick."""
        link, lang, f, src = self.link, an.lang, an.frame, an.src
        lab = {b.first_row: labels.action_label(link, f, b.first_row, lang) for b in an.branches}
        types = src.tab(link.S.Table.MAP_NODES)[:, int(link.S.MapNodeCol.POINT_TYPE)]
        share = _softmax(an.pick)
        best = max(an.pick, key=lambda r: an.pick[r]) if len(an.pick) >= 2 else None
        facts = {"hp": states.seat_get(src, "HP"), "max_hp": states.seat_get(src, "MAX_HP"),
                 "gold": states.seat_get(src, "GOLD")}
        lines = why.screen_reasons(lang, an.pick, an.pick_alt, facts, "map") if best is not None else {}
        for b in an.branches:
            words = self._path_words(src, b.path, lang)
            rs = lines.get(b.first_row, [])
            reason = " ".join(rs) if lang != "zh" else "".join(rs)
            item = {"row": b.first_row, "label": lab[b.first_row], "path": words, "nodes": list(b.path),
                    "counts": route.path_counts(link, src, b.path)}
            out["routes"].append(item)
            out["rows"].append(dict(item, pwin=None, floors=None, vs_best=None, vs_ref=None, note="",
                                    share=share.get(b.first_row), reason=reason, reasons=rs,
                                    first_type=self.link.vname("enum:MapPointType", int(types[b.first_node]))))
        out["mode"] = "map"
        out["map"] = route.map_view(link, src)
        out["map"]["next"] = [[node, num] for node, num in labels.next_node_numbers(link, f).items()]  # as in the labels
        out["ref_label"] = ""
        acts = [a for a in (ex.reply or {}).get("actions", []) if not a.get("banned") and int(a.get("row", -1)) in lab]
        if acts:
            pick = max(acts, key=lambda a: float(a.get("prob", 0.0)))
            prow = int(pick["row"])
            words = next(r["path"] for r in out["routes"] if r["row"] == prow)
            out["pick_row"] = prow
            prob = 100 * float(pick.get("prob", 0.0))
            if len(words) > 1:
                out["summary"] = w(lang, "sum_map", lab[prow], prob, " → ".join(words))
            else:  # the next node is the boss itself: no route to plan
                out["summary"] = w(lang, "sum_map_one", lab[prow], prob)
        out["notes"].append(w(lang, "map_note"))

    def _row_notes(self, an: Analysis, ch: options.Choice, r: Result | None) -> list[str]:
        notes = []
        if r is not None and r.sub and len(ch.variants) > 1:
            notes.append(w(an.lang, "best_variant", r.sub))
        elif r is not None and r.sub:
            notes.append(r.sub)
        if r is None and not ch.note and an.base is not None:
            notes.append(w(an.lang, "not_estimated"))
        if ch.note:
            notes.append(ch.note)
        return notes

    def _compare_cards(self, ex: Any, an: Analysis, out: dict) -> None:
        """Card reward: the model's pick and what moves it, each offer's rank among every card the reward could
        offer, win chances after each choice (when the next map is known), and what the deck wants."""
        lang, src = an.lang, an.src
        lab = {ch.row: ch.label for ch in an.choices}
        share = _softmax(an.pick) if an.pick else {}
        best = max(an.pick, key=lambda r: an.pick[r]) if len(an.pick) >= 2 else None
        facts = {"hp": states.seat_get(src, "HP"), "max_hp": states.seat_get(src, "MAX_HP"),
                 "gold": states.seat_get(src, "GOLD")}
        top = max((r.pwin for r in an.results.values()), default=None)
        ref, W = an.ref, an.wants
        offered = {}
        for row, (cid, lvl) in probes.offered_cards(src, list(an.pick)).items():
            ft = concepts.feat(self.link, cid, lvl)
            offered[row] = set(ft.amounts) if ft else set()
        wanted, unwanted = wants.groups(self.link, W) if W is not None else ([], [])
        lines = (why.screen_reasons(lang, an.pick, an.pick_alt, facts, "card", offered=offered,
                                    wanted={g["concept"] for g in wanted}, unwanted={g["concept"] for g in unwanted})
                 if best is not None else {})
        for ch in an.choices:
            r = an.results.get(ch.row)
            rank = W.rank(W.offered[ch.row]) if W is not None and ch.row in W.offered else None
            rs = lines.get(ch.row, [])
            reason = " ".join(rs) if lang != "zh" else "".join(rs)
            out["rows"].append({
                "row": ch.row, "label": ch.label,
                "pwin": r.pwin if r else None, "floors": r.floors if r else None,
                "vs_best": (r.pwin - top) if (r and top is not None) else None,
                "vs_ref": (r.pwin - ref.pwin) if (r and ref) else None,
                "note": "; ".join(self._row_notes(an, ch, r)),
                "share": share.get(ch.row), "rank": rank, "rank_of": W.n if W is not None else None,
                "reason": reason, "reasons": rs, "ref": ch.is_ref,
                "delta": 100 * (r.pwin - ref.pwin) if (r and ref) else None,
            })
        out["mode"] = "card_reward"
        out["ref_label"] = ref.label if ref else ""
        out["summary"] = self._card_summary(ex, an, share, lab)
        out["wants"] = self._wants_view(an) if W is not None else None
        out["notes"] += an.errors
        out["notes"].append(w(lang, "card_note"))
        if an.results:
            out["notes"].append(w(lang, "after_note"))

    def _offer_name(self, an: Analysis, row: int) -> str:
        cid, lvl = an.wants.offered_ids[row]
        return names.card(self.link, cid, lvl, an.lang)

    def _card_summary(self, ex: Any, an: Analysis, share: dict[int, float], lab: dict[int, str]) -> str:
        lang, W = an.lang, an.wants
        acts = [a for a in (ex.reply or {}).get("actions", []) if not a.get("banned") and int(a.get("row", -1)) in share]
        if not acts:
            return ""
        pick = max(acts, key=lambda a: float(a.get("prob", 0.0)))
        prow = int(pick["row"])
        out = [w(lang, "sum_pick_only", lab.get(prow, "?"), 100 * float(pick.get("prob", 0.0)))]
        if W is not None:
            if prow in W.offered:
                out.append(w(lang, "sum_rank", self._offer_name(an, prow), W.rank(W.offered[prow]), W.n))
            elif W.offered:
                b = max(W.offered, key=lambda r: W.offered[r])
                out.append(w(lang, "sum_rank_best", self._offer_name(an, b), W.rank(W.offered[b]), W.n))
            if W.ref_skip:
                out.append(w(lang, "sum_bar", W.n_beat, W.n))
        pw = {r: res.pwin for r, res in an.results.items()}
        if len(pw) >= 2:
            spread = max(pw.values()) - min(pw.values())
            hi = max(pw, key=lambda r: pw[r])
            if spread < template.SMALL_WIN:
                out.append(w(lang, "sum_close_card", 100 * spread))
            elif hi != prow and prow in pw:
                out.append(w(lang, "sum_win_other", lab.get(hi, "?"), 100 * (pw[hi] - pw[prow])))
        return " ".join(out) if lang != "zh" else "".join(out)

    def _wants_view(self, an: Analysis) -> dict:
        W, link, lang = an.wants, self.link, an.lang
        offered = {cid for cid, _ in W.offered_ids.values()}

        def item(cid: int, s: float) -> dict:
            return {"name": names.card(link, cid, 0, lang), "score": s, "rarity": W.rarity.get(cid, ""),
                    "offered": cid in offered}

        def nm(cids: list[int]) -> str:
            return ("、" if lang == "zh" else ", ").join(names.card(link, c, 0, lang) for c in cids)

        def kinds(gs: list[dict], key: str) -> str:
            items = [w(lang, "want_item", _bare(concept_text.name(g["concept"], lang)), nm(g[key])) for g in gs]
            return ("；" if lang == "zh" else "; ").join(items)

        wanted, unwanted = wants.groups(link, W)
        lines = ([w(lang, "want_group", kinds(wanted, "best"))] if wanted else []) +                 ([w(lang, "unwant_group", kinds(unwanted, "worst"))] if unwanted else [])
        offers = [{"row": r, "name": names.card(link, cid, lvl, lang), "rank": W.rank(W.offered[r]),
                   "score": W.offered[r]} for r, (cid, lvl) in W.offered_ids.items()]
        return {"n": W.n, "n_beat": W.n_beat if W.ref_skip else None, "ref_skip": W.ref_skip,
                "top": [item(c, s) for c, s in W.pool[:10]], "bottom": [item(c, s) for c, s in W.pool[-5:]][::-1],
                "offers": sorted(offers, key=lambda o: o["rank"]), "lines": lines,
                "note": w(lang, "wants_note" if W.ref_skip else "wants_note_noskip")}

    def _path_words(self, e: EditableFrame, path: list[int], lang: str) -> list[str]:
        S = self.link.S
        types = e.tab(S.Table.MAP_NODES)[:, int(S.MapNodeCol.POINT_TYPE)]
        return [w(lang, self.link.vname("enum:MapPointType", int(types[n]))) for n in path]

    # ------------------------------------------------------------------ concepts (game terms)
    def _member_words(self, base: EditableFrame, key: str, lang: str) -> str:
        m = concepts.members(self.link, concepts.deck_counts(base), key)
        items = sorted(m.items(), key=lambda kv: -kv[1])
        words = [names.card(self.link, cid, lvl, lang) + (f" ×{n}" if n > 1 else "") for (cid, lvl), n in items[:3]]
        if len(items) > 3:
            words.append("…")
        return ("、" if lang == "zh" else ", ").join(words)

    # ------------------------------------------------------------------ event and card choices
    def picks(self, ex: Any, lang: str = "en", screen: str = "event") -> dict:
        """Every option's share of the model's pick, and the single change (a deck card group, relic, potion, HP,
        gold) that moves it most: the same reasons as the map and card rewards, for any choice screen."""
        t0 = time.perf_counter()
        key = (ex.seq, lang, screen)
        if key in self._picks:
            return self._picks[key]
        with self._lock:
            f = self._load(ex)
            V = self.link.S.Verb
            acts = f.table(self.link.S.Table.ACTIONS)
            potion = {int(V.USE_POTION), int(V.DISCARD_POTION)}
            rows = sorted({int(a["row"]) for a in (ex.reply or {}).get("actions", [])
                           if not a.get("banned") and 0 <= int(a.get("row", -1)) < len(acts)
                           and int(acts[int(a["row"])][self.link.S.ActionCol.VERB]) not in potion})
            if not rows:
                raise RuntimeError("no options on this screen")
            src = EditableFrame.from_frame(self.link, f)
            an = Analysis(ex.seq, lang, None, f, src)
            S = self.link.S
            upgrade = (int(f.kind) == int(S.Kind.CARD_SELECT)
                       and int(f.kind_sub) == int(getattr(S.CardSelectSub, "DECK_UPGRADE", -99)))
            frames, used = self._pick_frames(an, rows, adds_cards=upgrade)
            after, base, refs, blocked = self._after_states(an, rows)
            flat = [(r, pw, x) for r, outs in after.items() for pw, x in outs]
            extra = [x.frame() for _, _, x in flat] + ([base.frame()] if base is not None else [])
            evs = self.runner.evaluate(frames + extra)
            self._store_pick(an, rows, evs[:len(frames)], used)
            win: dict[int, tuple[float, float]] = {}
            for (r, pw, _), ev in zip(flat, evs[len(frames):]):  # a random result: the average of its outcomes
                a = win.get(r, (0.0, 0.0))
                win[r] = (a[0] + pw * float(ev.pwin), a[1] + pw * float(ev.floors))
            n_out = {r: len(outs) for r, outs in after.items()}
            chosen = {r: _chosen_label(self.link, outs[0][1], lang) for r, outs in after.items()
                      if getattr(outs[0][1], "chosen_upgrades", None)}
            base_win = float(evs[-1].pwin) if base is not None else None
        share = _softmax(an.pick)
        best = max(an.pick, key=lambda r: an.pick[r]) if len(an.pick) >= 2 else None
        facts = {"hp": states.seat_get(src, "HP"), "max_hp": states.seat_get(src, "MAX_HP"),
                 "gold": states.seat_get(src, "GOLD")}
        lab = {r: labels.action_label(self.link, f, r, lang) for r in rows}
        sep = "" if lang == "zh" else " "
        if upgrade:
            out_rows = self._upgrade_rows(an, rows, facts, lab)
        else:
            lines = why.screen_reasons(lang, an.pick, an.pick_alt, facts, screen) if best is not None else {}
            out_rows = []
            for r in rows:
                rs = lines.get(r, [])
                out_rows.append({"row": r, "label": lab[r], "share": share.get(r), "reason": sep.join(rs), "reasons": rs})
            out_rows.sort(key=lambda x: -(x["share"] or 0.0))
        for x in out_rows:
            pw = win.get(x["row"])
            x["pwin"], x["floors"] = (pw if pw else (None, None))
            x["ref"] = x["row"] in refs
            x["delta"] = 100 * (pw[0] - base_win) if (pw and base_win is not None) else None
            x["no_bar"] = x["row"] in blocked  # what its relic gives on pickup is chosen later or unknown
            x["avg_n"] = n_out.get(x["row"], 1) if n_out.get(x["row"], 1) > 1 else 0  # averaged over this many
            x["chosen"] = chosen.get(x["row"], "")  # the upgrades it would pick (Yummy Cookie)
        prob = {int(a["row"]): float(a.get("prob", 0.0)) for a in (ex.reply or {}).get("actions", [])
                if not a.get("banned") and int(a.get("row", -1)) in lab}
        prow = max(prob, key=lambda r: prob[r]) if prob else (best if best is not None else rows[0])
        tot = sum(prob.values()) or 1.0
        prob = {r: p / tot for r, p in prob.items()}  # among the options shown (no potions)
        if upgrade:  # the pick is the best card, whichever copy of it the mod's odds favour
            prow = out_rows[0]["row"]
        ref_label = next((lab[r] for r in rows if r in refs), "") or w(lang, "ref_none")
        out = {"mode": "picks", "screen": screen, "rows": out_rows, "pick_row": prow, "upgrade": upgrade,
               "ref_label": ref_label,
               "now": {"pwin": an.now[0], "floors": an.now[1]} if an.now else None,
               "title": (labels.event_title(self.link, f, lang) if screen == "event"
                         else w(lang, "ov_upgrade") if upgrade else ""),
               "summary": w(lang, "sum_pick_only", lab.get(prow, "?"), 100 * prob.get(prow, 0.0)) if prob else "",
               "ms": 1000 * (time.perf_counter() - t0)}
        self._picks = {k: v for k, v in self._picks.items() if k[0] >= ex.seq - 3}
        self._picks[key] = out
        return out

    def _wins(self, sts: list[EditableFrame]) -> list[float]:
        return [float(ev.pwin) for ev in self.runner.evaluate([x.frame() for x in sts])]

    def _after_states(self, an: Analysis, rows: list[int]
                      ) -> tuple[dict[int, list[tuple[float, EditableFrame]]], EditableFrame | None, set[int], set[int]]:
        """The states after each option with their chances, where it can be built (upgrade or remove a card,
        take an Ancient's relic, leave): one state, or every result of what its relic gives at random (Small
        Capsule's relic). Also the state with no change (the reference of the win-chance bars), the options
        that change nothing (Skip, Proceed), and the options whose relic does on pickup what no state can show
        (a choice of cards). ({}, None, set(), ...) when no option has one."""
        from . import pickup

        try:
            base = states.after_room_map(an.src)
            chs = options.choices(self.link, an.frame, an.src, base, an.lang)
        except Exception as e:  # noqa: BLE001 - no win chances on this screen; the reasons still stand
            log.info("no after-states: %s", e)
            return {}, None, set(), set()
        out: dict[int, list[tuple[float, EditableFrame]]] = {}
        refs: set[int] = set()
        blocked: set[int] = set()
        for ch in chs:
            if ch.row in rows and len(ch.variants) == 1:
                try:
                    out[ch.row] = pickup.outcomes(ch.variants[0][1](base.copy()), seed=ch.row, win=self._wins)
                    if ch.is_ref:
                        refs.add(ch.row)
                except pickup.Unbuildable:
                    blocked.add(ch.row)
                except Exception as e:  # noqa: BLE001
                    log.info("after-state of %s failed: %s", ch.label, e)
        if not out:
            return {}, None, set(), blocked
        return out, base, refs, blocked

    def _upgrade_rows(self, an: Analysis, rows: list[int], facts: dict, lab: dict[int, str]) -> list[dict]:
        """An upgrade screen: one row per card (copies are one choice), best first; the top few say what the
        upgrade changes and why the model wants it, the pick also how far ahead it is."""
        link, lang, f = self.link, an.lang, an.frame
        S = link.S
        A, K = S.ActionCol, S.CardCol
        cards = f.table(S.Table.CARDS)
        groups: dict[tuple, list[int]] = {}
        for r in rows:
            a = f.actions[r]
            if int(a[A.VERB]) == int(S.Verb.SELECT_CARD) and int(a[A.SRC_TABLE]) == int(S.Table.CARDS):
                c = cards[int(a[A.SRC_ROW])]
                k: tuple = (int(c[K.CARD_ID]), int(c[K.UPGRADE_LEVEL]))
            else:
                k = ("row", r)
            groups.setdefault(k, []).append(r)
        rep = {k: max(rs, key=lambda r: an.pick.get(r, -1e9)) for k, rs in groups.items()}

        def per_group(lg: dict[int, float]) -> dict[int, float]:
            out = {}
            for k, rs in groups.items():
                v = [lg[r] for r in rs if r in lg]
                if v:
                    m = max(v)
                    out[rep[k]] = m + math.log(sum(math.exp(x - m) for x in v))
            return out

        base = per_group(an.pick)
        alt = [(ab, per_group(lg)) for ab, lg in an.pick_alt]
        order = sorted(groups, key=lambda k: -base[rep[k]])
        top = [k for k in order if k[0] != "row"][:TOP_UPGRADES]
        supplies = {}
        for k in top:
            ft = concepts.feat(link, k[0], k[1])
            supplies[rep[k]] = set(ft.amounts) if ft else set()
        lines = (why.upgrade_reasons(lang, base, alt, facts, [rep[k] for k in top], supplies)
                 if len(base) >= 2 else {})
        share = _softmax(base)
        sep = "" if lang == "zh" else " "
        out = []
        for k in order:
            r = rep[k]
            if k[0] == "row":
                out.append({"row": r, "label": lab[r], "share": share.get(r), "reason": "", "reasons": []})
                continue
            rs = []
            if k in top:
                rs = [upgrades.change_line(link, k[0], k[1], lang)] + lines.get(r, [])
            if k == order[0] and len(order) >= 2:
                rest = [base[rep[x]] for x in order[1:]]
                m = max(rest)
                lo = base[r] - (m + math.log(sum(math.exp(x - m) for x in rest)))
                second = order[1]
                if lo >= FAR_AHEAD:
                    rs.append(w(lang, "rs_far_ahead"))
                elif second[0] != "row" and base[r] - base[rep[second]] < CLOSE_CALL:
                    rs.append(w(lang, "rs_close_call", names.card(link, second[0], second[1], lang)))
            out.append({"row": r, "label": w(lang, "upg_label", names.card(link, k[0], k[1], lang)),
                        "share": share.get(r), "reason": sep.join(rs), "reasons": rs})
        return out

    # ------------------------------------------------------------------ Run status
    def status(self, ex: Any, lang: str = "en") -> dict:
        """Strengths, weaknesses and whether the deck is ready for the elites ahead, each in win-chance points:
        one change at a time (``whatif.status``), one GPU batch."""
        t0 = time.perf_counter()
        key = (ex.seq, lang, "status")
        if key in self._picks:
            return self._picks[key]
        with self._lock:
            f = self._load(ex)
            if bool(f.gvals[int(self.link.S.G.IN_COMBAT)]):
                raise RuntimeError("in combat")
            src = EditableFrame.from_frame(self.link, f)
            done = status.probes_for(src, lang)
            frames, used = [src.frame()], []
            for ab in done:
                try:
                    x = src.copy()
                    ab.edit(x)
                    frames.append(x.frame())
                    used.append(ab)
                except Exception as e:  # noqa: BLE001 - a change that can't be made here
                    log.info("skipped status probe %s: %s", ab.label, e)
            evs = self.runner.evaluate(frames)
        facts = {"hp": states.seat_get(src, "HP"), "max_hp": states.seat_get(src, "MAX_HP"),
                 "gold": states.seat_get(src, "GOLD")}
        out = status.summarise(lang, float(evs[0].pwin), [(ab, float(ev.pwin)) for ab, ev in zip(used, evs[1:])], facts)
        out["ms"] = 1000 * (time.perf_counter() - t0)
        self._picks = {k: v for k, v in self._picks.items() if k[0] >= ex.seq - 3}
        self._picks[key] = out
        return out

    # ------------------------------------------------------------------ Deck check
    def deck(self, ex: Any, lang: str = "en") -> dict:
        """The deck in concepts (facts), and what the model makes of each one on this state (one GPU batch)."""
        t0 = time.perf_counter()
        with self._lock:
            an = self._analysis(ex, lang)
            f = an.frame
            if bool(f.gvals[int(self.link.S.G.IN_COMBAT)]):
                raise RuntimeError(w(lang, "deck_combat"))
            base = an.base if an.base is not None else states.after_room_map(an.src)
            prof = concepts.profile(base)
            tests = concepts.tests_for(base)
            b, effs = concepts.run_after_states(self.runner, [base], tests)
        rows = []
        for key, info in prof["concepts"].items():
            rows.append({"concept": key, "label": concept_text.name(key, lang), "cards": info["cards"],
                         "names": [names.card(self.link, c, l, lang) + (f" ×{n}" if n > 1 else "") for c, l, n in info["names"]]})
        tests_out = []
        for e in effs:
            t = e.test
            ex_name = concepts.example_name(self.link, t.example, lang)
            members = self._member_words(base, t.concept, lang)
            d = e.values[0] - b[0]
            tests_out.append({"concept": t.concept, "kind": t.kind, "delta": d,
                              "change": concept_text.change_phrase(t.kind, t.concept, ex_name, t.n_cards, members, lang),
                              "text": concept_text.deck_line(t.kind, t.concept, ex_name, t.n_cards, members, d, lang)})
        relies = sorted([x for x in tests_out if x["kind"] == "strip"], key=lambda x: x["delta"])
        wants = sorted([x for x in tests_out if x["kind"] != "strip"], key=lambda x: -x["delta"])
        return {"pwin": b[0], "size": prof["size"], "avg_cost": prof["avg_cost"], "character": concepts.character(base),
                "concepts": rows, "relies": relies, "wants": wants, "note": w(lang, "deck_note"),
                "ms": 1000 * (time.perf_counter() - t0)}

TOP_UPGRADES = 3  # upgrade screens: cards explained (and shown)
FAR_AHEAD = 2.2  # the pick's log-odds against every other card (about 90%): "clearly the best upgrade"
CLOSE_CALL = 0.4  # its lead over the second card below this (about 60:40): "a close call with ..."


def _bare(name: str) -> str:
    """A concept name without its explanation in brackets: "AoE cards (hit all enemies)" -> "AoE cards"."""
    return re.sub(r"\s*[(（].*?[)）]", "", name).strip() or name


def _softmax(scores: dict[int, float]) -> dict[int, float]:
    if not scores:
        return {}
    m = max(scores.values())
    ex = {r: math.exp(v - m) for r, v in scores.items()}
    tot = sum(ex.values())
    return {r: v / tot for r, v in ex.items()}


