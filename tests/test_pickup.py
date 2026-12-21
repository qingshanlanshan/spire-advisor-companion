"""What a relic does on pickup, for the state after taking it (whatif.pickup)."""
from __future__ import annotations

import pytest

from whatif import pickup

GOLD = {"Gold": {"base": 333}}


def test_numbers_are_added():
    p = pickup.parse("Upon pickup, receive [red]Greed[/red]. Gain [blue]{Gold}[/blue] [gold]Gold[/gold].", GOLD,
                     shown=True, swap=False)
    assert p.buildable and p.gold == 333  # Greed comes with the option itself (Cursed Pearl + Greed)
    p = pickup.parse("Upon pickup, raise your Max HP by [blue]{MaxHp}[/blue] and heal all of your HP.",
                     {"MaxHp": {"base": 7}}, shown=False, swap=False)
    assert p.buildable and p.max_hp == 7 and p.heal_all
    p = pickup.parse("Upon pickup, lose [blue]9[/blue] Max HP.", {}, shown=False, swap=False)
    assert p.buildable and p.max_hp == -9
    p = pickup.parse("Upon pickup, heal [green]{Heal}%[/green] of your HP.", {"Heal": {"base": 10}}, False, False)
    assert p.buildable and p.heal_pct == 10


def test_later_effects_are_not_pickup():
    p = pickup.parse("Upon pickup, raise your Max HP by [blue]{MaxHp}[/blue]. At the start of each combat, draw "
                     "[blue]{Cards}[/blue] fewer cards.", {"MaxHp": {"base": 20}}, shown=False, swap=False)
    assert p.buildable and p.max_hp == 20
    assert pickup.parse("Gain {Energy:energyIcons()} at the start of each turn.", {}, False, False) is None


@pytest.mark.parametrize("text", [
    "Upon pickup, gain {Relics} random Neow {Relics:plural:Relic|Relics}. Add {Curses} random Curses to your Deck.",
    "Upon pickup, choose [blue]1[/blue] of [blue]2[/blue] Colorless cards to add to your [gold]Deck[/gold].",
    "Upon pickup, Transform {Cards} cards.",
    "Upon pickup, remove [blue]{Cards}[/blue] cards from your [gold]Deck[/gold].",
    "Upon pickup, obtain [blue]2[/blue] [gold]Common[/gold] cards, [blue]2[/blue] [gold]Uncommon[/gold] cards, and "
    "[blue]1[/blue] [gold]Rare[/gold] card.",
    "Upon pickup, Enchant {Cards} random cards in your Deck with Swift 2.",
])
def test_random_or_chosen_later_is_not_built(text):
    for shown in (False, True):
        p = pickup.parse(text, {"HpLoss": {"base": 15}, "Cards": {"base": 2}}, shown=shown, swap=False)
        assert p is not None and not p.buildable
        with pytest.raises(pickup.Unbuildable):
            pickup.apply(None, p)


def test_cards_and_swaps_the_option_shows():
    text = "Upon pickup, add [blue]1[/blue] [red]Enthralled[/red] to your [gold]Deck[/gold]."
    assert pickup.parse(text, {}, shown=True, swap=False).buildable  # Blood-Soaked Rose + Enthralled
    assert not pickup.parse(text, {}, shown=False, swap=False).buildable  # the card isn't in the state
    swap = ("Upon pickup, replace {StarterRelic.StringValue:cond:[gold]{StarterRelic}[/gold] with "
            "[gold]{UpgradedRelic}[/gold]|your starter [gold]Relic[/gold] with an [gold]Ancient[/gold] version}.")
    assert pickup.parse(swap, {}, shown=True, swap=True).buildable  # Touch of Orobas (Cracked Core → Infused Core)


def test_every_catalog_relic_reads(link):
    """Every relic of the mod's catalog reads without error, and the ones that act on pickup are either built
    or marked as not buildable."""
    from pathlib import Path

    from whatif import states

    cat = states._catalog(str(Path(link.vocab_dir) / "catalog.json"))["relic"]
    on_pickup = 0
    for k, r in cat.items():
        p = pickup.of(link, int(k), False, False)
        if "upon pickup" in str(r.get("text") or "").lower():
            on_pickup += 1
            assert p is not None
    assert on_pickup > 20


def test_random_results_are_read():
    p = pickup.parse("Upon pickup, obtain a random [gold]Relic[/gold].", {}, shown=False, swap=False)
    assert p.buildable and p.random == [("relic", 1)]  # Small Capsule
    p = pickup.parse("Upon pickup, obtain {Relics} random {Relics:plural:Relic|Relics}. Add an additional Strike and "
                     "Defend to your Deck.", {"Relics": {"base": 2}}, shown=False, swap=False)
    assert p.buildable and p.random == [("relic", 2), ("starter",)]  # Large Capsule
    p = pickup.parse("Upon pickup, lose {HpLoss} HP and [gold]Upgrade[/gold] {Cards} random {Cards:plural:card|cards}.",
                     {"HpLoss": {"base": 15}, "Cards": {"base": 2}}, shown=False, swap=False)
    assert p.buildable and p.hp == -15 and p.random == [("upgrade", 2, None)]  # Fragrant Mushroom
    p = pickup.parse("Upon pickup, Upgrade {Cards} random {Cards:plural:Attack|Attacks}.", {"Cards": {"base": 2}},
                     shown=False, swap=False)
    assert p.random == [("upgrade", 2, "Attack")]  # Whetstone
    p = pickup.parse("Upon pickup, obtain a random Rare Card to add to your Deck.", {}, shown=False, swap=False)
    assert p.random == [("card", 1, "Rare")]  # Arcane Scroll
    # random from a pool we don't know: still no bar
    assert not pickup.parse("Upon pickup, add {Curses} random Curses and {Cards} Apparitions to your Deck.", {},
                            shown=True, swap=False).buildable


def _map_states(link, run_exchanges, n=3):
    from whatif.frame_edit import EditableFrame

    S = link.S
    out = []
    for ex in reversed(run_exchanges):
        f = link.parse(ex.frame)
        if S.Kind(int(f.kind)).name == "MAP" and not f.gvals[int(S.G.IN_COMBAT)]:
            out.append(EditableFrame.from_frame(link, f))
            if len(out) >= n:
                break
    if not out:
        pytest.skip("no map screen in the logged runs")
    return out


def _held(e):
    from whatif import states

    R = e.S.RelicCol
    return [int(x[int(R.RELIC_ID)]) for x in e.tab(e.S.Table.RELICS) if int(x[int(R.ZONE)]) == states.OWNED]


def _deck(e):
    from whatif import states

    K = e.S.CardCol
    c = e.tab(e.S.Table.CARDS)
    rows = states.deck_rows(e)
    return sum(max(1, int(c[r, int(K.COUNT)])) for r in rows), sum(
        int(c[r, int(K.UPGRADE_LEVEL)]) * max(1, int(c[r, int(K.COUNT)])) for r in rows)


def test_held_relics_rebuild_from_the_catalog(link, run_exchanges):
    """A relic built from the catalog is encoded like the game's own (all but its counter)."""
    import numpy as np

    from whatif import states

    S = link.S
    R, V = S.RelicCol, S.VarCol
    cols = [c for c in R if c.name not in ("POS", "VAR_OFF", "COUNTER")]
    vc = [int(V.VAR_ID), int(V.SHOWN), int(V.BASE), int(V.ENCHANTED), int(V.FLAGS), int(V.TARGET_ROW)]
    seen = 0
    for src in _map_states(link, run_exchanges):
        rel = src.tab(S.Table.RELICS)
        for i in range(rel.shape[0]):
            if int(rel[i, int(R.ZONE)]) != states.OWNED:
                continue
            if int(rel[i, int(R.STATUS)]) != states._HELD_STATUS:  # lit up since (a rest site's charge, say)
                continue
            rid = int(rel[i, int(R.RELIC_ID)])
            e = src.copy()
            states.remove_owned(e, S.Table.RELICS, e.current_row(S.Table.RELICS, i))
            states.add_new_relic(e, rid)
            e2 = e.tab(S.Table.RELICS)
            j = next(k for k in range(e2.shape[0]) if int(e2[k, int(R.RELIC_ID)]) == rid
                     and int(e2[k, int(R.ZONE)]) == states.OWNED)
            assert all(int(e2[j, int(c)]) == int(rel[i, int(c)]) for c in cols), rid
            a = states._owner_vars(src, S.Table.RELICS, i, R.VAR_OFF, R.VAR_CNT)
            b = states._owner_vars(e, S.Table.RELICS, j, R.VAR_OFF, R.VAR_CNT)
            assert a.shape == b.shape and np.array_equal(a[:, vc], b[:, vc]), rid
            assert not e.problems()
            seen += 1
    assert seen >= 3


def test_a_random_relic_is_every_relic_it_can_be(link, run_exchanges):
    from whatif import states

    e = _map_states(link, run_exchanges, 1)[0]
    held = _held(e)
    e.pending_random = [("relic", 1)]
    outs = pickup.outcomes(e)
    assert len(outs) > 50 and abs(sum(pw for pw, _ in outs) - 1) < 1e-9
    cat = states.relic_catalog(link)
    by: dict[str, float] = {}
    got = set()
    for pw, x in outs:
        new = [r for r in _held(x) if r not in held]
        assert len(_held(x)) >= len(held) + 1 and len(new) >= 1  # (a relic it brings can bring another)
        by[cat[str(new[0])]["rarity"]] = by.get(cat[str(new[0])]["rarity"], 0.0) + pw
        got.add(new[0])
        assert not x.problems()
    assert len(got) == len(outs)  # each relic once, none already held
    assert abs(by["Common"] - 0.50) < 0.01 and abs(by["Uncommon"] - 0.33) < 0.01 and abs(by["Rare"] - 0.17) < 0.01
    outs[0][1].frame()


def test_random_upgrades_cards_and_starters(link, run_exchanges):
    e = _map_states(link, run_exchanges, 1)[0]
    n0, up0 = _deck(e)
    for pending, dn, dup in ([("upgrade", 2, None)], 0, 2), ([("card", 1, "Rare")], 1, 0), ([("starter",)], 2, 0):
        x = e.copy()
        x.pending_random = pending
        outs = pickup.outcomes(x, seed=1)
        assert abs(sum(pw for pw, _ in outs) - 1) < 1e-9
        for _, y in outs:
            n, up = _deck(y)
            assert n == n0 + dn and up == up0 + dup, pending
            assert not y.problems()
    x = e.copy()  # too many results to try them all: a fixed sample
    x.pending_random = [("relic", 1), ("upgrade", 3, None)]
    a = pickup.outcomes(x, seed=5)
    x.pending_random = [("relic", 1), ("upgrade", 3, None)]
    b = pickup.outcomes(x, seed=5)
    assert len(a) == pickup.SAMPLE and [_held(y) for _, y in a] == [_held(y) for _, y in b]
    x.pending_random = [("relic", 1)]
    with pytest.raises(pickup.Unbuildable):  # code that needs one state
        pickup.settled(x)


def test_chosen_upgrades_are_read():
    p = pickup.parse("Upon pickup, [gold]Upgrade[/gold] [blue]{Cards}[/blue] {Cards:plural:card|cards}.",
                     {"Cards": {"base": 4}}, shown=False, swap=False)
    assert p.buildable and p.chosen_upgrades == 4 and not p.random  # Yummy Cookie
    p = pickup.parse("Upon pickup, [gold]Upgrade[/gold] a card.", {"Cards": {"base": 1}}, shown=False, swap=False)
    assert p.buildable and p.chosen_upgrades == 1  # Pomander
    p = pickup.parse("Upon pickup, [gold]Upgrade[/gold] 1 of your Strikes and 1 of your Defends.", {}, False, False)
    assert p.buildable and p.starter_upgrade and not p.chosen_upgrades  # Neow's Talisman
    p = pickup.parse("Upon pickup, Upgrade {Cards} random {Cards:plural:card|cards}.", {"Cards": {"base": 6}},
                     shown=False, swap=False)
    assert p.random == [("upgrade", 6, None)] and not p.chosen_upgrades  # Sand Castle: random, not chosen
    assert not pickup.parse("Upon pickup, Transform {Cards} cards, then Upgrade them.", {"Cards": {"base": 3}},
                            shown=False, swap=False).buildable  # Astrolabe


def test_chosen_upgrades_take_the_best(link, run_exchanges):
    e = _map_states(link, run_exchanges, 1)[0]
    n0, up0 = _deck(e)
    keys = list(dict.fromkeys(pickup._copies(e, None)))
    if len(keys) < 2:
        pytest.skip("too few cards to upgrade")
    K = e.S.CardCol

    def win(sts):  # a stand-in for the model: prefers upgrading the card with the highest id
        out = []
        for x in sts:
            c = x.tab(x.S.Table.CARDS)
            out.append(sum(int(c[r, int(K.CARD_ID)]) * int(c[r, int(K.UPGRADE_LEVEL)]) * max(1, int(c[r, int(K.COUNT)]))
                           for r in __import__("whatif").states.deck_rows(x)))
        return out

    x = e.copy()
    x.pending_upgrades = 1
    with pytest.raises(pickup.Unbuildable):  # needs the model to pick
        pickup.settled(x)
    y = e.copy()  # (a copy doesn't carry what's pending)
    y.pending_upgrades = 1
    with pytest.raises(pickup.Unbuildable):
        pickup.outcomes(y)
    (pw, y), = pickup.outcomes(x, win=win)
    assert pw == 1.0 and y.chosen_upgrades == [max(keys)] and _deck(y) == (n0, up0 + 1)
    x = e.copy()
    x.pending_upgrades = 2
    (_, y), = pickup.outcomes(x, win=win)
    assert len(y.chosen_upgrades) == 2 and _deck(y) == (n0, up0 + 2) and not y.problems()


def test_starter_upgrade(link, run_exchanges):
    from whatif import concepts

    e = _map_states(link, run_exchanges, 1)[0]
    x = e.copy()
    pickup._upgrade_starters(x)
    n0, up0 = _deck(e)
    n1, up1 = _deck(x)
    assert n1 == n0 and up0 <= up1 <= up0 + 2 and not x.problems()
    K = e.S.CardCol
    changed = set()
    for st, sign in ((e, -1), (x, 1)):
        c = st.tab(st.S.Table.CARDS)
        for r in __import__("whatif").states.deck_rows(st):
            changed.add((int(c[r, int(K.CARD_ID)]), int(c[r, int(K.UPGRADE_LEVEL)]), sign))
    diff = {(cid, lvl) for cid, lvl, s in changed if (cid, lvl, -s) not in changed}
    assert all(concepts.feat(link, cid, 0).basic for cid, _ in diff)  # only Strikes and Defends
