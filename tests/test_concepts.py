"""The game-terms layer: concept tests, their sentences, the run log, the run review and the lessons.

Run: python -B -m pytest -q tests. Fixtures (mod, recordings, GPU engine) are in conftest.py.
"""
from __future__ import annotations

import json
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import recording_files
from whatif.reasons import concept_text

KINDS = ["add", "strip", "thin_attack", "thin_skill", "clean"]


# ---------------------------------------------------------------------- sentences (no mod needed)
@pytest.mark.parametrize("lang", ["en", "zh"])
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("unit", ["win", "score"])
@pytest.mark.parametrize("gap0,gap1", [(0.03, 0.01), (0.01, 0.03), (0.02, -0.01), (-0.02, -0.04), (-0.02, 0.01)])
def test_concept_sentences_render(lang, kind, unit, gap0, gap1):
    for members in ("Zap ×2, Dualcast", ""):
        s = concept_text.gap_sentence("Bulk Up", "Skip", gap0, gap1, kind, "block", "Shrug It Off", 2, members, unit, lang)
        assert s and "{" not in s and "()" not in s and "（）" not in s
        assert ("Bulk Up" if gap0 >= 0 else "Skip") in s  # told from the leading option's side
        if unit == "win":
            flips = gap0 * gap1 < 0
            assert (("would be ahead" in s) or ("会反超" in s)) == flips
    line = concept_text.deck_line(kind, "block", "Shrug It Off", 2, "", 0.012, lang)
    assert "+1.2" in line and "{" not in line


def test_concept_pick_keeps_one_line_per_concept():
    def t(concept, kind):
        return SimpleNamespace(concept=concept, kind=kind)

    effects = [(t("block", "strip"), 0.0, 0.10), (t("damage", "strip"), 0.0, 0.08), (t("orbs", "strip"), 0.0, 0.06),
               (t("block", "add"), 0.0, 0.09), (t("draw", "add"), 0.0, 0.01), (t("aoe", "add"), 0.0, 0.001)]
    got = concept_text.pick(effects, "win", 3)
    assert [(x[0].concept, x[0].kind) for x in got] == [("block", "strip"), ("damage", "strip"), ("draw", "add")]
    assert concept_text.pick(effects[:3], "win", 3) == effects[:3]  # nothing smaller to keep room for
    assert concept_text.pick([(t("aoe", "add"), 0.0, 0.001)], "win") == []  # under the noise floor


def test_card_features_from_catalog_text():
    from whatif.concepts import features_from_catalog

    def card(text, vars_, typ="Skill", target="Self", **kw):
        return [dict({"level": 0, "type": typ, "target_type": target, "energy_cost": 1, "rarity": "Common",
                      "vars": {k: {"base": v} for k, v in vars_.items()}, "text": text}, **kw)]

    f = features_from_catalog(1, card("At the start of your turn, gain {CoolantPower:diff()} [gold]Block[/gold].",
                                      {"CoolantPower": 2}, typ="Power"), 0)
    assert "stars" not in f.amounts and f.amounts.get("powers")
    f = features_from_catalog(2, card("Gain {Stars:diff()} [star].", {"Stars": 2}), 0)
    assert f.amounts.get("stars")
    f = features_from_catalog(3, card("Deal {Damage:diff()} damage to ALL enemies.", {"Damage": 8}, typ="Attack",
                                      target="AllEnemies"), 0)
    assert f.amounts["damage"] == 8 and f.amounts["aoe"] == 1
    f = features_from_catalog(4, card("Channel 1 [gold]Lightning[/gold]. Draw 2 cards.", {}), 0)
    assert f.amounts["orbs"] == 1 and f.amounts["draw"] == 2
    assert features_from_catalog(5, card("x", {}), 1) is None  # no such level


# ---------------------------------------------------------------------- run log (no mod needed)
def _fake_exchange(seq, game, step, ok=True, op="infer"):
    from companion import wire
    from companion.recorder import Exchange

    header = {"op": op, "game": game, "step": step}
    req = wire.encode_request(header, b"\x01\x02frame")[4:]  # the payload, as the proxy hands it over
    reply = {"ok": ok, "actions": []}
    return Exchange(seq, time.time(), time.time(), header, b"\x01\x02frame", reply, req, json.dumps(reply).encode())


def test_run_log_is_readable_while_written_and_pruned(tmp_path):
    from companion.recorder import read_recording
    from companion.runlog import RunLog, list_runs

    log = RunLog(folder=tmp_path, keep=2)
    for i in range(5):
        log.on_exchange(_fake_exchange(i, "g1", i))
    log.on_exchange(_fake_exchange(9, "g1", 9, ok=False))  # not answered: not logged
    (path,) = list_runs(tmp_path)
    got = list(read_recording(path))  # the gzip file has no end marker yet
    assert [e.header["step"] for e in got] == [0, 1, 2, 3, 4] and got[0].reply["ok"]
    log.on_exchange(_fake_exchange(10, "g1", 0, op="reset"))  # a new game closes the file
    assert len(list(read_recording(path))) == 5
    for g in ("g2", "g3"):
        time.sleep(1.1)  # file names carry the second
        log.on_exchange(_fake_exchange(11, g, 0))
    log.close()
    runs = list_runs(tmp_path)
    assert len(runs) == 2 and path not in runs  # the oldest one beyond keep is gone
    log.set_enabled(False)
    log.on_exchange(_fake_exchange(12, "g4", 0))
    assert len(list_runs(tmp_path)) == 2


# ---------------------------------------------------------------------- recorded frames
def _out_of_combat(link, exchanges, limit=6):
    S = link.S
    seen, out = set(), []
    for ex in exchanges:
        f = link.parse(ex.frame)
        if f.gvals[int(S.G.IN_COMBAT)]:
            continue
        key = (int(f.episode_id), int(f.step_id))
        if key not in seen:
            seen.add(key)
            out.append((ex, f))
    return out[-limit:]


def test_card_synthesis_matches_recorded_cards(link, exchanges):
    from whatif import concepts, states
    from whatif.frame_edit import EditableFrame

    S = link.S
    K, V = S.CardCol, S.VarCol
    cols = [K.ENERGY_COST, K.COST_FLAGS, K.STAR_COST, K.KEYWORD_BITS, K.ENCHANT_ID, K.ENCHANT_AMOUNT,
            K.AFFLICTION_ID, K.REPLAY_COUNT]
    seen: set = set()
    for _ex, f in _out_of_combat(link, exchanges, limit=10**6):
        e = EditableFrame.from_frame(link, f)
        c = e.tab(S.Table.CARDS)
        for i in range(c.shape[0]):
            key = (int(c[i, int(K.CARD_ID)]), int(c[i, int(K.UPGRADE_LEVEL)]))
            if key in seen or int(c[i, int(K.ENCHANT_ID)]) != 0:
                continue
            seen.add(key)
            row, vars_ = concepts.make_card(e, *key)
            for col in cols:
                assert int(row[int(col)]) == int(c[i, int(col)]), (link.vname("card", key[0]), K(col).name)

            def norm(rows):
                return [tuple(int(q[int(x)]) for x in (V.VAR_ID, V.SHOWN, V.BASE, V.ENCHANTED, V.FLAGS)) for q in rows]

            assert norm(vars_) == norm(states._card_vars(e, i)), link.vname("card", key[0])
    assert seen


def test_concept_edits_make_valid_states(link, exchanges):
    from whatif import concepts, states
    from whatif.frame_edit import EditableFrame

    n = 0
    for _ex, f in _out_of_combat(link, exchanges):
        base = states.after_room_map(EditableFrame.from_frame(link, f))
        deck0 = states.seat_get(base, "DECK_COUNT")
        basics = concepts._basic_ids(link, concepts.character(base))
        tests = concepts.tests_for(base)
        assert tests
        for t in tests:
            e = base.copy()
            t.edit(e)
            assert e.problems() == [], (t.concept, t.kind)
            d = states.seat_get(e, "DECK_COUNT") - deck0
            if t.kind == "add":
                assert d == concepts.ADD_COPIES
            elif t.kind.startswith("thin"):
                assert d == -concepts.THIN_COPIES
            elif t.kind == "clean":
                assert d == -t.n_cards
            elif t.kind == "strip" and len(basics) == 2:
                assert d == 0
            n += 1
        prof = concepts.profile(base)
        assert prof["size"] == deck0
    assert n


def test_review_pairs_each_screen_with_your_choice(link):
    from companion.recorder import read_recording
    from whatif import review

    total = 0
    for p in recording_files():
        exs = list(read_recording(p))
        ds = review.decisions(link, exs)
        total += len(ds)
        for d in ds:
            assert 0 <= d.user_row < int(d.frame.n_actions)
            assert d.top_row not in d.banned
        # a re-sent screen and a peek don't add decisions
        live = [e for e in exs if e.op == "infer" and e.frame and (e.reply or {}).get("ok")]
        if live:
            peek = replace(live[0], header=dict(live[0].header, peek=True))
            assert len(review.decisions(link, exs + [peek])) == len(ds)
            assert len(review.decisions(link, exs[:1] + exs)) == len(ds)
    if not recording_files():
        pytest.skip("no recordings")
    # rewards: taking things in some order isn't a choice; leaving something behind is
    S = link.S
    acts = np.zeros((2, max(int(x) for x in S.ActionCol) + 1), np.int32)
    acts[1, int(S.ActionCol.VERB)] = int(S.Verb.PROCEED)
    acts[0, int(S.ActionCol.VERB)] = int(S.Verb.PICK_OFFER_CARD)
    mk = lambda kind, row: review.Decision(None, SimpleNamespace(actions=acts), kind, 0, 1, 1, False, row, {}, set())  # noqa: E731
    assert not review._real_choice(link, mk("REWARD", 0))
    assert review._real_choice(link, mk("REWARD", 1))
    assert review._real_choice(link, mk("CARD_REWARD", 0))


# ---------------------------------------------------------------------- GPU
def test_deck_check_and_why_in_game_terms(link, engine, exchanges):
    from whatif import options

    done = 0
    for ex, f in _out_of_combat(link, exchanges, limit=3):
        res = engine.deck(ex, "en")
        assert 0.0 <= res["pwin"] <= 1.0 and res["size"] > 0
        assert all(r["text"] and "{" not in r["text"] for r in res["relies"] + res["wants"])
        if options.support(link, int(f.kind), int(f.kind_sub)) is None or int(f.n_actions) < 2:
            continue
        w = engine.why(ex, None, option=0, settings={"language": "zh"}, cache=False)
        assert isinstance(w.get("concepts"), list)
        for c in w["concepts"]:
            assert c["text"] and "{" not in c["text"] and c["concept"] in concept_text.NAMES["en"]
        done += 1
    if not done:
        pytest.skip("no out-of-combat decision recorded")


def test_review_of_a_recorded_run(link, engine):
    from companion.recorder import read_recording
    from whatif import review

    files = recording_files()
    if not files:
        pytest.skip("no recordings")
    res = review.review_exchanges(engine, list(read_recording(files[-1])), files[-1].name, "en")
    assert res["n_decisions"] == res["combat"]["n"] + res["other"]["n"]
    assert all(x["cost"] >= review.COST_FLAG and x["yours"] != x["model"] for x in res["flagged"])
    assert res["total_cost"] >= 0


def test_lessons_build_on_recordings(link, engine):
    from whatif import lessons

    files = recording_files()
    if not files:
        pytest.skip("no recordings")
    res = lessons.build(engine, files, None, "en")
    assert res["n_states"] >= 1 and res["cards"]
    agree = res["agreement"]
    if res["n_states"] >= 2:
        assert agree["tier"] is not None and 0.0 <= agree["rules"] <= 1.0
    assert all(r["label"] and len(r["by_count"]) == 4 for r in res["rules"])
    json.dumps(res)  # saved as JSON and sent to the page
