"""Analysis engine: "Compare options" (what-if states) and "Why?" (factors + reason) for one screen.

Runs only when the page asks (a button click); everything runs on the GPU copy of the model the mod's
server is currently using.
"""
from __future__ import annotations

import logging
import math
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
    The companion always imports this module first after a reload (for ``compare_support``).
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

from . import concepts, factors, labels, names, options, route, states  # noqa: E402
from .frame_edit import EditableFrame  # noqa: E402
from .i18n import w  # noqa: E402
from .reasons import concept_text, template  # noqa: E402

log = logging.getLogger("whatif.engine")

_SUPPORTED = {"CARD_REWARD": "card_reward", "SHOP": "shop", "REST": "rest", "MAP": "map", "REWARD": "reward",
              "TREASURE": "reward"}


def compare_support(kind: str, kind_sub: int) -> str | None:
    """Which comparison the page can offer for a screen kind name (None = Why? only)."""
    if kind in _SUPPORTED:
        return _SUPPORTED[kind]
    if kind == "CARD_SELECT":
        try:
            from spire.schema import CardSelectSub as C

            ok = {int(C.DECK_REMOVAL), int(C.DECK_UPGRADE)}
        except Exception:  # noqa: BLE001
            ok = {7, 10}
        return "card_select" if int(kind_sub) in ok else None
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
    pick: dict[int, float] = field(default_factory=dict)  # map: TRAVEL row -> model score on the real screen
    pick_alt: list[tuple[factors.Ablation, dict[int, float]]] = field(default_factory=list)  # map: scores per change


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
        A = int(self.link.S.Table.ACTIONS)
        rows = sorted(plan.first)
        extra = [an.src.frame()]
        used: list[tuple[factors.Ablation, list[int]]] = []
        if len(rows) >= 2:
            for ab in factors.shared_ablations([an.src], an.lang):
                try:
                    x = an.src.copy()
                    ab.edit(x)
                    cur = [x.current_row(A, r) for r in rows]
                    if min(cur) < 0:
                        continue
                    extra.append(x.frame())
                    used.append((ab, cur))
                except Exception as e:  # noqa: BLE001 - skip a change that can't be made on this screen
                    log.info("skipped map factor %s: %s", ab.label, e)
        n = len(plan.order)
        evs = self.runner.evaluate([plan.frames[k].frame() for k in plan.order] + extra)
        an.branches = route.finish(plan, evs[:n])
        an.pick = {r: float(evs[n].logits[r]) for r in rows}
        an.pick_alt = [(ab, {r: float(evs[n + 1 + k].logits[c]) for r, c in zip(rows, cur)})
                       for k, (ab, cur) in enumerate(used)]

    def _analyse_options(self, an: Analysis) -> None:
        """Every choice's made-up state, then the shared ablations behind the row reasons.

        One batch when every choice has one state; two when some have several (Smith, card removal),
        because only each choice's best variant is explained.
        """
        link, lang = self.link, an.lang
        an.base = states.after_room_map(an.src)
        an.choices = options.choices(link, an.frame, an.src, an.base, lang)
        jobs: list[tuple[options.Choice, str, EditableFrame]] = []
        for ch in an.choices:
            for sub, apply in ch.variants:
                try:
                    jobs.append((ch, sub, apply(an.base.copy())))
                except Exception as e:  # noqa: BLE001 - this variant can't be built; others still can
                    log.info("variant %s / %s failed: %s", ch.label, sub, e)
                    if isinstance(e, states.StateError) and not ch.note:
                        ch.note = str(e)
        need_base = not any(ch.is_ref for ch in an.choices)
        multi = len(jobs) != len({id(ch) for ch, _, _ in jobs})
        sides = [e for _, _, e in jobs]
        extra, used = ([], [])
        if not multi and len(sides) >= 2:
            extra, used = factors.ablated_frames(sides, factors.shared_ablations(sides, lang))
        frames = [e.frame() for e in sides] + ([an.base.frame()] if need_base else []) + extra
        evs = self.runner.evaluate(frames) if frames else []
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
        elif multi and len(rows) >= 2:  # explain the best variant of every choice
            best_sides = [an.results[r].state for r in rows]
            extra, used = factors.ablated_frames(best_sides, factors.shared_ablations(best_sides, lang))
            if used:
                evs2 = self.runner.evaluate([e.frame() for e in best_sides] + extra)
                d = factors.drops(evs2[:len(rows)], evs2[len(rows):], len(rows), len(used))
                an.used, an.drops = used, {r: d[j] for j, r in enumerate(rows)}

    # ------------------------------------------------------------------ row reasons and summary
    def _row_reasons(self, an: Analysis, pw: dict[int, float], labels_: dict[int, str]) -> dict[int, str]:
        """One line per estimated row: how it stands against the best option (the best against the runner-up)."""
        rows = [r for r in pw if r in an.drops]
        if len(rows) < 2:
            return {}
        order = sorted(rows, key=lambda r: -pw[r])
        best, second = order[0], order[1]
        src = an.src
        facts = {"hp": states.seat_get(src, "HP"), "max_hp": states.seat_get(src, "MAX_HP"),
                 "gold": states.seat_get(src, "GOLD")}
        out = {}
        for r in rows:
            vs = second if r == best else best
            fs = factors.pair_factors(an.used, an.drops[r], an.drops[vs])
            out[r] = template.row_line(an.lang, r == best, labels_[vs], pw[r] - pw[vs], fs, facts)
        return out

    def _summary(self, ex: Any, an: Analysis, pw: dict[int, float], labels_: dict[int, str]) -> str:
        lang = an.lang
        acts = [a for a in (ex.reply or {}).get("actions", []) if not a.get("banned")]
        if not acts or not pw:
            return ""
        pick = max(acts, key=lambda a: float(a.get("prob", 0.0)))
        prow = int(pick.get("row", -1))
        plabel = labels_.get(prow) or labels.action_label(self.link, an.frame, prow, lang)
        best = max(pw, key=lambda r: pw[r])
        out = [w(lang, "sum_pick", plabel, 100 * float(pick.get("prob", 0.0)), labels_[best], 100 * pw[best])]
        spread = max(pw.values()) - min(pw.values())
        if len(pw) >= 2 and spread < template.SMALL_WIN:
            out.append(w(lang, "sum_close", 100 * spread))
        elif prow in pw and prow != best:
            out.append(w(lang, "sum_disagree", 100 * (pw[best] - pw[prow])))
        return " ".join(out) if lang != "zh" else "".join(out)

    # ------------------------------------------------------------------ Compare options
    def compare(self, ex: Any, history: Any = None, lang: str = "en", cache: bool = True) -> dict:
        t0 = time.perf_counter()
        with self._lock:
            an = self._analysis(ex, lang, cache)
        if an.mode is None:
            raise RuntimeError("no comparison for this screen; use Why? on an option")
        out: dict[str, Any] = {"rows": [], "routes": [], "notes": [], "device": self.device_name}
        if an.mode == "map":
            self._compare_map(ex, an, out)
        else:
            best = max((r.pwin for r in an.results.values()), default=None)
            ref = an.ref
            for ch in an.choices:
                r = an.results.get(ch.row)
                notes = []
                if r is not None and r.sub and len(ch.variants) > 1:
                    notes.append(w(lang, "best_variant", r.sub))
                elif r is not None and r.sub:
                    notes.append(r.sub)
                if r is None and not ch.note:
                    notes.append(w(lang, "not_estimated"))
                if ch.note:
                    notes.append(ch.note)
                out["rows"].append({
                    "row": ch.row,
                    "pwin": r.pwin if r else None,
                    "floors": r.floors if r else None,
                    "vs_best": (r.pwin - best) if (r and best is not None) else None,
                    "vs_ref": (r.pwin - ref.pwin) if (r and ref) else None,
                    "note": "; ".join(notes),
                })
            pw = {r: res.pwin for r, res in an.results.items()}
            lab = {ch.row: ch.label for ch in an.choices}
            reasons = self._row_reasons(an, pw, lab)
            for row in out["rows"]:
                row["reason"] = reasons.get(row["row"], "")
            out["summary"] = self._summary(ex, an, pw, lab)
            out["ref_label"] = ref.label if ref else ""
            if ref is not None and ref.row < 0:
                out["notes"].append(w(lang, "ref_no_change", 100 * ref.pwin))
            out["notes"].append(w(lang, "after_note"))
            if any(ch.note == w(lang, "pickup_note") for ch in an.choices):
                out["notes"].append(w(lang, "pickup_note"))
        out["ms"] = 1000 * (time.perf_counter() - t0)
        return out

    def _compare_map(self, ex: Any, an: Analysis, out: dict) -> None:
        """The model's pick, the route it plans after each next node, the map to draw, and what moves the pick."""
        link, lang, f, src = self.link, an.lang, an.frame, an.src
        lab = {b.first_row: labels.action_label(link, f, b.first_row, lang) for b in an.branches}
        share = _softmax(an.pick)
        alt = [(ab, _softmax(lg)) for ab, lg in an.pick_alt]
        best = max(share, key=lambda r: share[r]) if len(share) >= 2 else None
        facts = {"hp": states.seat_get(src, "HP"), "max_hp": states.seat_get(src, "MAX_HP"),
                 "gold": states.seat_get(src, "GOLD")}
        for b in an.branches:
            words = self._path_words(src, b.path, lang)
            reason = (template.map_line(lang, b.first_row, best, share, alt, lab, facts)
                      if best is not None and b.first_row in share else "")
            item = {"row": b.first_row, "label": lab[b.first_row], "path": words, "nodes": list(b.path),
                    "counts": route.path_counts(link, src, b.path)}
            out["routes"].append(item)
            out["rows"].append(dict(item, pwin=None, floors=None, vs_best=None, vs_ref=None, note="",
                                    share=share.get(b.first_row), reason=reason))
        out["mode"] = "map"
        out["map"] = route.map_view(link, src)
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

    def _path_words(self, e: EditableFrame, path: list[int], lang: str) -> list[str]:
        S = self.link.S
        types = e.tab(S.Table.MAP_NODES)[:, int(S.MapNodeCol.POINT_TYPE)]
        return [w(lang, self.link.vname("enum:MapPointType", int(types[n]))) for n in path]

    # ------------------------------------------------------------------ Why?
    def why(self, ex: Any, history: Any = None, option: int = 0, versus: int | None = None,
            settings: Any = None, cache: bool = True) -> dict:
        lang = str(settings.get("language")) if settings is not None else "en"
        t0 = time.perf_counter()
        with self._lock:
            an = self._analysis(ex, lang, cache)
            f, link = an.frame, self.link
            n_act = int(f.n_actions)
            if not 0 <= option < n_act:
                raise RuntimeError("unknown option")
            extras: list[str] = []
            rb: Result | None = None
            if an.mode not in (None, "map") and option in an.results:
                if versus is not None:
                    rb = an.results.get(versus)
                else:
                    others = [r for r in an.results.values() if r.row != option]
                    if others:
                        rb = max(others, key=lambda r: r.pwin)
                    elif an.ref is not None and an.ref.row != option:
                        rb = an.ref
            if rb is not None:  # both options have a made-up "after" state: compare win chances
                ra = an.results[option]
                abl = factors.shared_ablations([ra.state, rb.state], lang)
                gap, va, vb, facs = factors.after_state(self.runner, ra.state, rb.state, abl)
                opt_label, vs_label = _with_sub(ra), _with_sub(rb)
                unit, vs_row = "win", rb.row
                for ch in an.choices:
                    if ch.row in (ra.row, rb.row) and ch.note:
                        extras.append(_sentence(ch.note, lang))
            else:
                if versus is None:  # the mod's own top choice other than this one (no extra GPU call)
                    probs = {int(a.get("row", -1)): float(a.get("prob", 0.0)) for a in (ex.reply or {}).get("actions", [])
                             if not a.get("banned")}
                    cand = [r for r in range(n_act) if r != option]
                    if not cand:
                        raise RuntimeError("this screen has only one option")
                    versus = max(cand, key=lambda r: probs.get(r, -1.0))
                if not 0 <= versus < n_act or versus == option:
                    raise RuntimeError("pick a different option to compare with")
                abl = self._score_ablations(an, option, versus, lang)
                gap, facs = factors.score(self.runner, an.src, option, versus, abl)
                va = vb = None
                opt_label = labels.action_label(link, f, option, lang)
                vs_label = labels.action_label(link, f, versus, lang)
                unit, vs_row = "score", versus
                if an.mode == "map":
                    extras += self._route_extras(an, option, versus, lang)
            in_combat = bool(f.gvals[int(link.S.G.IN_COMBAT)])
            concept_rows: list[dict] = []
            if not in_combat:
                try:
                    if rb is not None:
                        concept_rows = self._concepts_after(an, an.results[option], rb, opt_label, vs_label, lang)
                    else:
                        concept_rows = self._concepts_score(an, option, vs_row, opt_label, vs_label, lang)
                except Exception:  # noqa: BLE001 - the factors and the reason still stand
                    log.exception("concept tests failed")
        src = an.src
        facts = {
            "option": opt_label, "versus": vs_label, "unit": unit, "gap": gap,
            "option_value": va, "versus_value": vb,
            "hp": states.seat_get(src, "HP"), "max_hp": states.seat_get(src, "MAX_HP"),
            "gold": states.seat_get(src, "GOLD"),
            "factors": [{"label": x.label, "effect": x.effect, "kind": x.kind} for x in facs],
            "extras": extras,
        }
        text = template.render(facts, lang)
        return {
            "option": {"row": option, "label": opt_label}, "versus": {"row": vs_row, "label": vs_label},
            "gap": gap, "gap_unit": unit, "option_value": va, "versus_value": vb,
            "factors": [{"label": x.display, "effect": x.effect} for x in facs],
            "reason": text,
            "concepts": concept_rows,
            "ms": 1000 * (time.perf_counter() - t0),
        }

    # ------------------------------------------------------------------ concepts (game terms)
    def _member_words(self, base: EditableFrame, key: str, lang: str) -> str:
        m = concepts.members(self.link, concepts.deck_counts(base), key)
        items = sorted(m.items(), key=lambda kv: -kv[1])
        words = [names.card(self.link, cid, lvl, lang) + (f" ×{n}" if n > 1 else "") for (cid, lvl), n in items[:3]]
        if len(items) > 3:
            words.append("…")
        return ("、" if lang == "zh" else ", ").join(words)

    def _concept_rows(self, base: EditableFrame, effs: list[tuple[Any, float, float]], unit: str, opt: str, vs: str,
                      lang: str) -> list[dict]:
        out = []
        for test, g0, g1 in concept_text.pick(effs, unit):
            ex = concepts.example_name(self.link, test.example, lang)
            sentence = concept_text.gap_sentence(opt, vs, g0, g1, test.kind, test.concept, ex, test.n_cards,
                                                 self._member_words(base, test.concept, lang), unit, lang)
            out.append({"concept": test.concept, "kind": test.kind, "label": concept_text.short(test.concept, lang),
                        "gap": g1, "delta": g1 - g0, "text": sentence})
        return out

    def _concepts_after(self, an: Analysis, ra: Result, rb: Result, opt: str, vs: str, lang: str) -> list[dict]:
        base = an.base if an.base is not None else states.after_room_map(an.src)
        tests = concepts.tests_for(base)
        b, effs = concepts.run_after_states(self.runner, [ra.state, rb.state], tests)
        g0 = b[0] - b[1]
        return self._concept_rows(base, [(e.test, g0, e.values[0] - e.values[1]) for e in effs], "win", opt, vs, lang)

    def _concepts_score(self, an: Analysis, a: int, b: int, opt: str, vs: str, lang: str) -> list[dict]:
        tests = concepts.tests_for(an.src)
        g0, effs = concepts.run_scores(self.runner, an.src, a, b, tests)
        return self._concept_rows(an.src, [(e.test, g0, e.values[0]) for e in effs], "score", opt, vs, lang)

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

    def _score_ablations(self, an: Analysis, a: int, b: int, lang: str) -> list[factors.Ablation]:
        S = self.link.S
        f, src = an.frame, an.src
        acts = src.tab(S.Table.ACTIONS)
        A = S.ActionCol
        keep_cards: set[int] = set()
        keep_card_rows: set[int] = set()
        keep_potions: set[int] = set()
        keep_relics: set[int] = set()
        for r in (a, b):
            st, sr = int(acts[r, int(A.SRC_TABLE)]), int(acts[r, int(A.SRC_ROW)])
            if st == int(S.Table.CARDS) and sr >= 0:
                keep_card_rows.add(sr)
                keep_cards.add(int(src.tab(S.Table.CARDS)[sr, int(S.CardCol.CARD_ID)]))
            elif st == int(S.Table.POTIONS) and sr >= 0:
                keep_potions.add(int(src.tab(S.Table.POTIONS)[sr, int(S.PotionCol.POTION_ID)]))
            elif st == int(S.Table.RELICS) and sr >= 0:
                keep_relics.add(int(src.tab(S.Table.RELICS)[sr, int(S.RelicCol.RELIC_ID)]))
            elif st == int(S.Table.OPTIONS) and sr >= 0:
                o = src.tab(S.Table.OPTIONS)[sr]
                rt, rr = int(o[int(S.OptionCol.REF_TABLE)]), int(o[int(S.OptionCol.REF_ROW)])
                if rt == int(S.Table.CARDS) and rr >= 0:
                    keep_cards.add(int(src.tab(S.Table.CARDS)[rr, int(S.CardCol.CARD_ID)]))
                elif rt == int(S.Table.RELICS) and rr >= 0:
                    keep_relics.add(int(src.tab(S.Table.RELICS)[rr, int(S.RelicCol.RELIC_ID)]))
                elif rt == int(S.Table.POTIONS) and rr >= 0:
                    keep_potions.add(int(src.tab(S.Table.POTIONS)[rr, int(S.PotionCol.POTION_ID)]))
        if bool(f.gvals[int(S.G.IN_COMBAT)]):
            out = factors.hand_ablations(src, lang, keep_card_rows)
            out += factors.shared_ablations([src], lang, deck=False, gold=False, keep_relics=keep_relics,
                                            keep_potions=keep_potions)
            return out
        return factors.shared_ablations([src], lang, keep_cards=keep_cards, keep_relics=keep_relics,
                                        keep_potions=keep_potions)

    def _route_extras(self, an: Analysis, a: int, b: int, lang: str) -> list[str]:
        by_row = {br.first_row: br for br in an.branches}
        if a not in by_row or b not in by_row:
            return []
        f = an.frame

        def desc(br: route.Branch) -> str:
            return " → ".join(self._path_words(an.src, br.path, lang))

        return [w(lang, "route_extra", labels.action_label(self.link, f, a, lang), desc(by_row[a]),
                  labels.action_label(self.link, f, b, lang), desc(by_row[b]))]


def _softmax(scores: dict[int, float]) -> dict[int, float]:
    if not scores:
        return {}
    m = max(scores.values())
    ex = {r: math.exp(v - m) for r, v in scores.items()}
    tot = sum(ex.values())
    return {r: v / tot for r, v in ex.items()}


def _with_sub(r: Result) -> str:
    return f"{r.label} ({r.sub})" if r.sub else r.label


def _sentence(s: str, lang: str) -> str:
    s = s.strip()
    if not s:
        return s
    s = s[:1].upper() + s[1:]
    return s if s[-1] in ".。!?" else s + ("。" if lang == "zh" else ".")
