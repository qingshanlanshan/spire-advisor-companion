"""Card rewards: reasons from the model's own pick, and what the deck wants (every pool card in one offer slot)."""
from __future__ import annotations

import math

import pytest

from whatif.reasons import template


# ---------------------------------------------------------------------- wording (no GPU)
def test_card_group_phrases():
    facts = {"hp": 40, "max_hp": 80, "gold": 99}
    card = lambda label: {"label": label, "kind": "card"}  # noqa: E731
    assert template.factor_phrase(card("Strike ×4"), facts, "en") == "your 4 Strikes"
    assert template.factor_phrase(card("Whistling Arrows ×2"), facts, "en") == "your 2 Whistling Arrows"
    assert template.factor_phrase(card("Strike+ ×2"), facts, "en") == "your 2 Strike+ cards"
    assert template.factor_phrase(card("Ki Hop"), facts, "en") == "the Ki Hop in your deck"
    assert template.cf_phrase(card("Strike ×4"), facts, "en") == "without them"
    assert template.cf_phrase(card("Ki Hop"), facts, "en") == "without it"
    assert template.factor_phrase(card("打击 ×4"), facts, "zh") == "牌组中的4张打击"
    assert template.cf_phrase(card("打击 ×4"), facts, "zh") == "没有它们时"


def test_card_pick_lines():
    """Reasons in words: what the pick depends on, against the other cards too; nothing for Skip; no numbers."""
    from types import SimpleNamespace

    from whatif.i18n import w
    from whatif.reasons import why

    facts = {"hp": 40, "max_hp": 80, "gold": 99}
    probe = lambda kind, label="", key=None: SimpleNamespace(label=label, kind=kind, key=key, n=0)  # noqa: E731
    base = {0: 0.0, 1: 2.0, 2: -1.0}  # Skip, Take A (the pick), Take B
    offered = {1: {"energy", "draw"}, 2: {"orbs"}}
    alt = [
        (probe("card", "Trash to Treasure"), {0: 0.0, 1: -1.0, 2: -1.0}),  # without it, A drops below Skip
        (probe("concept", "energy", "energy"), {0: 0.0, 1: 0.5, 2: -1.0}),  # with more energy cards, A is worth less
        (probe("concept", "block", "block"), {0: 0.0, 1: 0.5, 2: -1.0}),  # ... but A brings no block: not named
        (probe("relic", "Lava Rock"), {0: 1.0, 1: 2.0, 2: -1.0}),  # every card worse than Skip alike: not about A
        (probe("concept", "shivs", "shivs"), {0: 0.0, 1: 3.5, 2: -1.0}),  # A gets better with more Shiv cards
        (probe("card", "Glacier"), {0: 0.0, 1: 2.0, 2: 1.5}),  # B would be a contender without Glacier: not A's reason
    ]
    for lang in ("en", "zh"):
        lines = why.screen_reasons(lang, base, alt, facts, "card", offered=offered, wanted={"draw"},
                                   unwanted={"orbs"})
        a, b, skip = lines[1], lines[2], lines[0]
        assert a[0] == w(lang, "rs_works_with", "Trash to Treasure")
        assert w(lang, "rs_short", why._cname("energy", lang)) in a
        assert not any(why._cname("block", lang) in x for x in a) and not any("Lava Rock" in x for x in a)
        assert w(lang, "rs_wanted", why._cname("draw", lang)) in a
        assert a[-1] == w(lang, "rs_grows", why._cname("shivs", lang))
        assert b == [w(lang, "rs_unwanted", why._cname("orbs", lang)), w(lang, "rs_held_back", "Glacier")]
        assert skip == []
        for x in a + b:
            assert "{" not in x and "%" not in x
    # nothing clear: the stock line, for the pick only
    quiet = why.screen_reasons("en", base, [(probe("gold", "Gold"), base)], facts, "card", offered=offered)
    assert quiet[1] == [w("en", "card_nothing")] and quiet[2] == [] and quiet[0] == []
    # starting cards and relics are never probed, and neither are relics that only act on pickup
    from whatif.factors import _pickup_only

    assert _pickup_only("Upon pickup, replace {StarterRelic.StringValue:cond:[gold]{StarterRelic}[/gold] with "
                        "[gold]{UpgradedRelic}[/gold]|your starter [gold]Relic[/gold]}.")
    assert not _pickup_only("Upon pickup, remove {Cards} cards. After each combat, add 1 back.")
    assert not _pickup_only("At the start of each combat, apply 1 Vulnerable to ALL enemies.")


def test_concept_names_without_brackets():
    from whatif.engine import _bare

    assert _bare("AoE cards (hit all enemies)") == "AoE cards"
    assert _bare("群体攻击牌") == "群体攻击牌"


# ---------------------------------------------------------------------- recorded card rewards (GPU)
@pytest.fixture(scope="module")
def card_screens(link, request):
    exs = []
    for name in ("exchanges", "run_exchanges"):
        try:
            exs += request.getfixturevalue(name)
        except pytest.skip.Exception:
            pass
    S = link.S
    out = []
    for ex in exs:
        f = link.parse(ex.frame)
        if int(f.kind) == int(S.Kind.CARD_REWARD) and not bool(f.gvals[int(S.G.IN_COMBAT)]):
            out.append((ex, f))
    if not out:
        pytest.skip("no card reward recorded")
    return out


def _skip_rows(link, f):
    from whatif import options

    return [ch.row for ch in options.choices(link, f, None, None, "en") if ch.is_ref]


def test_an_offer_rebuilt_from_the_catalog_scores_like_the_real_one(link, engine, card_screens):
    from whatif import wants
    from whatif.frame_edit import EditableFrame

    A = int(link.S.Table.ACTIONS)
    checked = 0
    for ex, f in card_screens[-4:]:
        engine._load(ex)
        src = EditableFrame.from_frame(link, f)
        plan = wants.prepare(link, src, _skip_rows(link, f))
        if plan is None:
            continue
        real = engine.runner.evaluate([src.frame()])[0].logits
        acts = src.tab(A)
        for r, (cid, lvl) in plan.offered.items():  # each offer rebuilt in its own slot
            if lvl:  # the ranking puts in unupgraded cards only (an offer that came upgraded, late in a run)
                continue
            crow = int(acts[r, int(link.S.ActionCol.SRC_ROW)])
            x = src.copy()
            wants.swap_offer(x, crow, cid, lvl)
            assert not x.problems()
            ev = engine.runner.evaluate([x.frame()])[0]
            got = float(ev.logits[x.current_row(A, r)] - ev.logits[x.current_row(A, plan.ref)])
            assert abs(got - float(real[r] - real[plan.ref])) < 0.35, (ex.seq, cid, got)
            checked += 1
    if not checked:
        pytest.skip("no card reward with an offer to rebuild")


def _starter_words(link, f, lang):
    """Names of the character's starting cards and relics (and the relics that never count), as reasons would
    write them: "your Strike", "your 5 Strikes", "your Cracked Core"."""
    from whatif import names
    from whatif.factors import starters
    from whatif.frame_edit import EditableFrame

    e = EditableFrame.from_frame(link, f)
    cards, relics = starters(e)
    out = set()
    for c in cards:
        nm = names.card(link, c, 0, lang)
        out |= {f"your {nm}", f"your {nm}+", f"{nm}s", f"你的{nm}", f"张{nm}"}
    for r in relics:
        nm = names.title(link, "relic", r, lang)
        out |= {f"your {nm}", f"你的{nm}"}
    return out


def _other_names(link, f, lang):
    """Names of the held relics and deck cards that aren't starters, longest first (a reason about "your
    Strike Dummy" isn't one about "your Strike")."""
    from whatif import names, states
    from whatif.factors import starters
    from whatif.frame_edit import EditableFrame

    e = EditableFrame.from_frame(link, f)
    cards, relics = starters(e)
    S = link.S
    out = set()
    for x in e.tab(S.Table.RELICS):
        rid = int(x[int(S.RelicCol.RELIC_ID)])
        if int(x[int(S.RelicCol.ZONE)]) == states.OWNED and rid not in relics:
            out.add(names.title(link, "relic", rid, lang))
    c = e.tab(S.Table.CARDS)
    for r in states.deck_rows(e):
        cid = int(c[r, int(S.CardCol.CARD_ID)])
        if cid not in cards:
            out.add(names.card(link, cid, 0, lang))
    return sorted(out, key=len, reverse=True)


def test_card_reward_compare(link, engine, card_screens):
    from whatif import states
    from whatif.frame_edit import EditableFrame

    picked = card_screens[-2:]
    for ex, f in card_screens:  # a boss reward too, if one was recorded: no map after it
        try:
            states.after_room_map(EditableFrame.from_frame(link, f))
        except states.StateError:
            picked.append((ex, f))
            break
    for ex, f in picked:
        for lang in ("en", "zh"):
            res = engine.compare(ex, None, lang, cache=False)
            assert res["mode"] == "card_reward" and res["rows"]
            shares = [r["share"] for r in res["rows"] if r["share"] is not None]
            assert len(shares) >= 2 and math.isclose(sum(shares), 1.0, abs_tol=1e-6)
            assert res["summary"] and "{" not in res["summary"]
            pick = max((r for r in res["rows"] if r["share"] is not None), key=lambda r: r["share"])
            assert pick["reasons"]  # the pick always says something
            starters = _starter_words(link, f, lang)
            others = _other_names(link, f, lang)
            for r in res["rows"]:
                for line in r["reasons"]:
                    assert line and "{" not in line and "%" not in line
                    # the character's starting cards and relics are never a reason
                    bare = line
                    for nm in others:
                        bare = bare.replace(nm, "·")
                    assert not any(s in bare for s in starters), (line, starters)
            W = res["wants"]
            assert W and W["n"] >= 20 and W["top"] and W["bottom"]
            scores = [x["score"] for x in W["top"]]
            assert scores == sorted(scores, reverse=True)
            assert all(1 <= o["rank"] <= W["n"] + 1 for o in W["offers"])
            ranked = [r for r in res["rows"] if r["rank"] is not None]
            assert ranked and all(r["rank_of"] == W["n"] for r in ranked)
            if W["n_beat"] is not None:
                assert 0 <= W["n_beat"] <= W["n"] and str(W["n_beat"]) in res["summary"]
            assert all(ln and "{" not in ln and ") (" not in ln for ln in W["lines"])
            if all(r["pwin"] is None for r in res["rows"]):
                assert any(n for n in res["notes"])
            # the model's own share here is the mod's probability among the same choices
            if not engine.runner.uses_history:
                mod = {int(a["row"]): float(a["prob"]) for a in ex.reply["actions"] if not a.get("banned")}
                rows = [r for r in res["rows"] if r["share"] is not None and r["row"] in mod]
                tot = sum(mod[r["row"]] for r in rows)
                for r in rows:
                    assert abs(r["share"] - mod[r["row"]] / tot) < 0.05




# ---------------------------------------------------------------------- upgrade screens
def test_upgrade_lines():
    """Each of the top cards gets its own reasons; a change that takes a competitor off the screen is read on the
    cards both screens have, so losing a competitor is no reason."""
    from types import SimpleNamespace

    from whatif.i18n import w
    from whatif.reasons import why

    facts = {"hp": 40, "max_hp": 80, "gold": 99}
    probe = lambda kind, label="", key=None: SimpleNamespace(label=label, kind=kind, key=key, n=0)  # noqa: E731
    base = {10: 2.0, 11: 1.0, 12: 0.0}  # upgrade A (the pick), B, C
    supplies = {10: {"block"}, 11: {"draw"}}
    alt = [
        (probe("card", "Hologram ×3"), {10: 0.5, 11: 1.0, 12: 0.0}),  # without the Holograms, A matters less
        (probe("card", "Boost Away"), {10: 2.0, 12: 0.0}),  # Boost Away is B itself: B gone, A unchanged against C
        (probe("concept", "block", "block"), {10: 0.8, 11: 1.0, 12: 0.0}),  # more block cards: A matters less
        (probe("concept", "draw", "draw"), {10: 2.0, 11: 2.5, 12: 0.0}),  # B gets better with more draw
    ]
    for lang in ("en", "zh"):
        lines = why.upgrade_reasons(lang, base, alt, facts, [10, 11], supplies)
        a, b = lines[10], lines[11]
        assert w(lang, "rs_works_with", why._item("Hologram ×3", "card", lang)) in a
        assert w(lang, "rs_short_upg", why._cname("block", lang)) in a
        assert not any("Boost Away" in x for x in a)  # losing a competitor is not support
        assert b == [w(lang, "rs_grows", why._cname("draw", lang))]
        assert 12 not in lines
    # nothing measured: no stock line (the change line says what the upgrade does)
    assert why.upgrade_reasons("en", base, [], facts, [10], supplies) == {10: []}


def test_what_an_upgrade_changes(link):
    from whatif import upgrades

    cid = lambda name: link.vocab.id("card", name)  # noqa: E731
    holo = upgrades.change_line(link, cid("HOLOGRAM"), 0, "en")
    assert "Block 3 → 5" in holo and "Exhaust" in holo and holo.startswith("Upgrade:")
    assert "1 → 0" in upgrades.change_line(link, cid("ZAP"), 0, "en")
    zh = upgrades.change_line(link, cid("HOLOGRAM"), 0, "zh")
    assert "格挡 3 → 5" in zh and "消耗" in zh and zh.startswith("升级后")
    assert "Weak 1 → 2" in upgrades.change_line(link, cid("GO_FOR_THE_EYES"), 0, "en")
    for lang in ("en", "zh"):
        assert "{" not in upgrades.change_line(link, cid("GO_FOR_THE_EYES"), 0, lang)
