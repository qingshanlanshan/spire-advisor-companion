"""UI words used in option labels and reasons. Names of cards etc. stay in English."""
from __future__ import annotations

WORDS: dict[str, dict[str, str]] = {
    "en": {
        "end_turn": "End turn", "play": "Play {0}", "play_on": "Play {0} → {1}", "use": "Use {0}",
        "use_on": "Use {0} → {1}", "discard_potion": "Discard {0}", "go": "Go {0} · {1}",
        "left": "left", "right": "right", "straight": "straight", "select": "Select {0}",
        "confirm": "Confirm", "cancel": "Cancel", "skip": "Skip", "take": "Take {0}",
        "proceed": "Proceed", "open_chest": "Open chest", "crystal": "Crystal sphere", "buy": "Buy {0} ({1}g)",
        "reward": "Reward: {0}", "gold": "{0} gold", "card_reward": "Card reward", "option": "{0}",
        "undo_end_turn": "Undo end turn", "unknown": "Action {0}",
        # screen kinds
        "MAP": "Map", "COMBAT": "Combat", "CARD_SELECT": "Choose cards", "REWARD": "Rewards",
        "CARD_REWARD": "Card reward", "EVENT": "Event", "SHOP": "Shop", "REST": "Campfire",
        "TREASURE": "Treasure", "CONFIRM": "Confirm", "BUNDLE": "Bundle", "CRYSTAL": "Crystal sphere",
        # map point types
        "Unknown": "?", "Shop": "Shop", "Treasure": "Treasure", "RestSite": "Rest", "Monster": "Monster",
        "Elite": "Elite", "Boss": "Boss", "Ancient": "Ancient", "Unassigned": "?",
        # rest options
        "HEAL": "Rest (heal)", "SMITH": "Smith", "LIFT": "Lift", "DIG": "Dig", "COOK": "Cook",
        "CLONE": "Clone", "EVOLVE": "Evolve", "HATCH": "Hatch", "KINDLE": "Kindle", "MEND": "Mend",
        "RESTORE": "Restore",
        # card reward alternatives
        "REROLL": "Reroll", "SACRIFICE": "Sacrifice", "SKIP": "Skip",
        # reward types
        "Card": "Card", "Gold": "Gold", "Potion": "Potion", "Relic": "Relic", "RemoveCard": "Remove a card",
        "UpgradeCard": "Upgrade a card", "SpecialCard": "Special card",
        # what-if notes
        "no_change": "No change", "best_variant": "best: {0}", "not_estimated": "not estimated",
        "no_slot": "no free potion slot", "heal_n": "+{0} HP", "remove_x": "remove {0}", "upgrade_x": "upgrade {0}",
        "opens_card_reward": "opens a card reward (compare it there)", "factor_hp": "HP", "factor_gold": "Gold",
        "route_extra": "Planned route after {0}: {1}. After {2}: {3}.",
        "route_counts": "{0} elites, {1} rests, {2} shops, {3} ? rooms",
        "pickup_note": "pickup effects of relics and potions are not simulated",
        "CARD_REMOVAL": "Card removal", "CHARACTER_CARD": "Card", "COLORLESS_CARD": "Colorless card",
        "POTION": "Potion", "RELIC": "Relic",
        "line_best": "Best here, {0:.1f} points ahead of {1}{2}.", "line_behind": "{0:.1f} points behind {1}{2}.",
        "line_level": "Level with {0}.", "line_best_level": "Best here, level with {0}.", "noise": " (within noise)",
        "line_why_ahead": "Mainly because of {0}.", "line_other_way": "{0} favours {1} instead.",
        "line_why_behind": "Mainly because of {0}, which favours {1}.", "line_in_favour": "In its favour: {0}.",
        "sum_pick": "Model's pick: {0} ({1:.0f}%). Highest win chance after choosing: {2} ({3:.1f}%).",
        "sum_close": "All options are within {0:.1f} points of each other, inside the model's noise, so the win chances "
                     "can't rank them; go by the model's pick.",
        "sum_disagree": "The pick and the highest win chance differ by {0:.1f} points. The pick is the model's direct "
                        "judgement of this screen; the win chances are its estimates of the made-up state after each "
                        "option, so a gap under 1–2 points doesn't overrule the pick.",
        "f_hp": "HP {0}/{1} → {2}", "f_gold": "Gold {0} → 0", "f_hand": "{0} (in hand)",
        "ref_no_change": "Reference “No change” = leaving with nothing from this screen ({0:.1f}% win).",
        "after_note": "Each option is scored on the map right after this room, with only its effect applied "
                      "(deck, relics, potions, HP, gold). These are the model's estimates of made-up states; "
                      "differences under 1–2 points are noise.",
        "deck_combat": "The deck check works outside combat (on the map, rewards, shop, campfire).",
        "deck_note": "Each line is one made-up change to your deck, scored by the model on the map after this room. "
                     "Added cards are plain cards of your character; stripped cards become basic Strikes / Defends. "
                     "Changes under about 1 point are noise.",
        "rv_capped": "Only the {0} clearest of {1} differences out of combat were scored.",
        "map_note": "On the map the model's pick already weighs each room (fight, event, shop…). Win chances aren't shown "
                    "here: the room itself can't be simulated, so they can't rank the next step. The route is the "
                    "model's own pick at every later fork with HP, deck and gold as now, so its far end is the least "
                    "certain. Each reason names the single change (a card, relic, potion, HP or gold) that would move "
                    "the model's pick the most.",
        "sum_map": "Model's pick: {0} ({1:.0f}%). Planned route from there: {2}.",
        "sum_map_one": "Model's pick: {0} ({1:.0f}%).",
        "map_flip": "Mainly because of {0}: {1}, the model would take {2} instead ({3:.0f}% → {4:.0f}%).",
        "map_lean": "Supported most by {0}: {1}, its share would drop from {2:.0f}% to {3:.0f}%.",
        "map_other_flip": "Held back mainly by {0}: {1}, the model would take this instead ({2:.0f}% → {3:.0f}%).",
        "map_other_lean": "Held back most by {0}: {1}, its share would rise from {2:.0f}% to {3:.0f}%.",
        "map_nothing": "No single card, relic, potion, HP or gold change moves this much; it comes from the map and "
                       "the run as a whole.",
    },
    "zh": {
        "end_turn": "结束回合", "play": "打出{0}", "play_on": "打出{0} → {1}", "use": "使用{0}",
        "use_on": "使用{0} → {1}", "discard_potion": "丢弃{0}", "go": "向{0} · {1}",
        "left": "左", "right": "右", "straight": "前", "select": "选择{0}",
        "confirm": "确认", "cancel": "取消", "skip": "跳过", "take": "拿取{0}",
        "proceed": "继续", "open_chest": "打开宝箱", "crystal": "水晶球", "buy": "购买{0}（{1} 金币）",
        "reward": "奖励：{0}", "gold": "{0} 金币", "card_reward": "卡牌奖励", "option": "{0}",
        "undo_end_turn": "撤销结束回合", "unknown": "动作 {0}",
        "MAP": "地图", "COMBAT": "战斗", "CARD_SELECT": "选择卡牌", "REWARD": "奖励",
        "CARD_REWARD": "卡牌奖励", "EVENT": "事件", "SHOP": "商店", "REST": "篝火",
        "TREASURE": "宝箱", "CONFIRM": "确认", "BUNDLE": "卡包", "CRYSTAL": "水晶球",
        "Unknown": "?", "Shop": "商店", "Treasure": "宝箱", "RestSite": "休息", "Monster": "普通怪",
        "Elite": "精英", "Boss": "Boss", "Ancient": "先古", "Unassigned": "?",
        "HEAL": "休息（回血）", "SMITH": "锻造", "LIFT": "举重", "DIG": "挖掘", "COOK": "烹饪",
        "CLONE": "复制", "EVOLVE": "进化", "HATCH": "孵化", "KINDLE": "点燃", "MEND": "修补",
        "RESTORE": "恢复",
        "REROLL": "重抽", "SACRIFICE": "献祭", "SKIP": "跳过",
        "Card": "卡牌", "Gold": "金币", "Potion": "药水", "Relic": "遗物", "RemoveCard": "移除卡牌",
        "UpgradeCard": "升级卡牌", "SpecialCard": "特殊卡牌",
        "no_change": "不变", "best_variant": "最佳：{0}", "not_estimated": "未估算",
        "no_slot": "没有空药水栏", "heal_n": "+{0} 生命", "remove_x": "移除 {0}", "upgrade_x": "升级 {0}",
        "opens_card_reward": "会打开卡牌奖励（到那里再比较）", "factor_hp": "生命值", "factor_gold": "金币",
        "route_extra": "{0}之后的计划路线：{1}。{2}之后：{3}。",
        "route_counts": "{0} 个精英、{1} 个休息处、{2} 个商店、{3} 个?房间",
        "pickup_note": "遗物和药水的拾取效果未模拟",
        "CARD_REMOVAL": "移除卡牌", "CHARACTER_CARD": "卡牌", "COLORLESS_CARD": "无色卡牌",
        "POTION": "药水", "RELIC": "遗物",
        "line_best": "本页最佳，比{1}高 {0:.1f} 个百分点{2}。", "line_behind": "比{1}低 {0:.1f} 个百分点{2}。",
        "line_level": "与{0}持平。", "line_best_level": "本页最佳，与{0}持平。", "noise": "（在误差范围内）",
        "line_why_ahead": "主要得益于{0}。", "line_other_way": "{0}则更有利于{1}。",
        "line_why_behind": "主要因为{0}更有利于{1}。", "line_in_favour": "对它有利的是{0}。",
        "sum_pick": "模型选择：{0}（{1:.0f}%）。选择后胜率最高：{2}（{3:.1f}%）。",
        "sum_close": "所有选项相差都在 {0:.1f} 个百分点以内，属于模型的误差范围，胜率无法区分它们；以模型选择为准。",
        "sum_disagree": "模型选择与胜率最高的选项相差 {0:.1f} 个百分点。模型选择是模型对当前界面的直接判断；"
                        "胜率是它对每个选项之后假设局面的估计，相差不到 1–2 个百分点时不足以推翻模型选择。",
        "f_hp": "生命 {0}/{1} → {2}", "f_gold": "金币 {0} → 0", "f_hand": "{0}（手牌）",
        "ref_no_change": "参照“不变”= 本界面什么都不拿就离开（胜率 {0:.1f}%）。",
        "after_note": "每个选项都按“离开本房间后的地图界面”打分，只加上该选项本身的效果（牌组、遗物、药水、生命、金币）。"
                      "这些是模型对假设局面的估计，相差 1–2 个百分点以内可视为噪声。",
        "deck_combat": "牌组检查只在战斗外可用（地图、奖励、商店、篝火）。",
        "deck_note": "每一行都是对你牌组的一次假设改动，由模型在离开本房间后的地图界面上打分。"
                     "加入的是你角色的普通卡牌；“换掉”的牌变为基础打击/防御。约 1 个百分点以内的变化可视为噪声。",
        "rv_capped": "战斗外共有 {1} 处不同，只为最明显的 {0} 处计算了胜率。",
        "map_note": "在地图上，模型选择已经考虑了每个房间本身（战斗、事件、商店……）。这里不显示胜率：房间本身无法模拟，"
                    "所以胜率无法比较下一步。路线是模型在之后每个岔路口自己的选择（生命、牌组、金币按现在计算），"
                    "越远越不确定。每条理由给出最能改变模型选择的单项改动（一张牌、遗物、药水、生命或金币）。",
        "sum_map": "模型选择：{0}（{1:.0f}%）。之后的计划路线：{2}。",
        "sum_map_one": "模型选择：{0}（{1:.0f}%）。",
        "map_flip": "主要是因为{0}：{1}，模型会改走{2}（{3:.0f}% → {4:.0f}%）。",
        "map_lean": "最支持它的是{0}：{1}，它的比例会从 {2:.0f}% 降到 {3:.0f}%。",
        "map_other_flip": "主要被{0}拖住：{1}，模型会改走这条（{2:.0f}% → {3:.0f}%）。",
        "map_other_lean": "最拖累它的是{0}：{1}，它的比例会从 {2:.0f}% 升到 {3:.0f}%。",
        "map_nothing": "单独去掉任何一张牌、遗物、药水，或改变生命/金币，都不会明显改变这个选择；它取决于地图和整局的情况。",
    },
}


def w(lang: str, key: str, *args: object) -> str:
    table = WORDS.get(lang) or WORDS["en"]
    text = table.get(key) or WORDS["en"].get(key) or key
    return text.format(*args) if args else text
