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
        "sum_map": "Model's pick: {0}. Planned route from there: {2}.",
        "sum_map_one": "Model's pick: {0}.",
        "card_nothing": "No single card, relic or gap in the deck stands out: it comes from the deck and the run as a whole.",
        "sum_pick_only": "Model's pick: {0}.",
        "sum_rank": "For this deck, {0} ranks #{1} of the {2} cards a card reward can offer you.",
        "sum_rank_best": "The best offer for this deck, {0}, ranks #{1} of the {2} cards a card reward can offer you.",
        "sum_bar": "{0} of those {1} would beat skipping right now.",
        "sum_close_card": "Win chances after each choice are within {0:.1f} points, inside the model's noise, so "
                          "they don't decide this one.",
        "sum_win_other": "The highest win chance after choosing is {0}, {1:.1f} points ahead; the pick is the "
                         "model's direct judgement of this screen and counts more.",
        "no_after_state": "Win chances aren't shown here: the map after this reward isn't known yet (for example "
                          "after the boss).",
        "card_note": "The reasons come from the model's own pick on this screen: one thing at a time is changed (a "
                     "card or relic of yours, two more cards of one kind, your HP, the act's boss, the elites left) and "
                     "the model is asked again. Starting cards and relics are never named. The rank places each offer "
                     "among every card a card reward can offer you.",
        "wants_note": "Every Common, Uncommon and Rare card of your character was put into this reward in turn and "
                      "scored by the model against Skip. Above 0, it would rather take the card than skip. "
                      "Unupgraded versions; offers keep their real version.",
        "wants_note_noskip": "Every Common, Uncommon and Rare card of your character was put into this reward in "
                             "turn and scored by the model against another offer (this reward can't be skipped). "
                             "Unupgraded versions; offers keep their real version.",
        "want_group": "Wanted most right now: {0}.",
        "unwant_group": "Wanted least right now: {0}.",
        "want_item": "{0} ({1}…)",
        "why_rank_two": "For this deck, {0} ranks #{1} and {2} #{3} of the {4} cards a card reward can offer you.",
        "why_rank_one": "For this deck, {0} ranks #{1} of the {2} cards a card reward can offer you.",
        "why_has_wanted": "{0} is one of the {1}, which this deck wants most right now.",
        "why_has_unwanted": "{0} is one of the {1}, which this deck wants least right now.",
        "map_nothing": "No single card, relic or gap in the deck stands out: it comes from the map and the run as a whole.",
        "event_nothing": "No single card, relic or gap in the deck stands out: it comes from the event and the run as a whole.",
        "rs_works_with": "Works with your {0}.", "rs_because": "Because of your {0}.",
        "rs_short": "Your deck is short on {0}; this fills that gap.", "rs_grows": "Gets better as you add more {0}.",
        "rs_hp_low": "Your HP is low ({0}/{1}).", "rs_hp_full": "Your HP is full ({0}/{1}).",
        "rs_gold": "You have {0} gold to spend.", "rs_boss": "Good against this act's boss, {0}.",
        "rs_elites": "Helps with the elites still on the map.",
        "rs_held_back": "Held back by your {0}.", "rs_needs_more": "Would need more {0} in your deck.",
        "rs_better_full_hp": "Would be better at full HP.", "rs_better_low_hp": "Would be better at lower HP.",
        "rs_other_boss": "Better against the act's other bosses than {0}.",
        "rs_fewer_elites": "Would be better with fewer elites ahead.",
        "rs_wanted": "Brings {0}, which this deck wants most right now.",
        "rs_unwanted": "Brings {0}, which this deck wants least right now.",
        "ov_route": "Route plan", "ov_card": "Card reward", "ov_event": "Event", "ov_choice": "Card choice",
        "ov_deck": "Deck check", "ov_floor": "floor {0}", "ov_working": "Thinking…",
        "ov_error": "Couldn't analyse this screen: {0}", "ov_rank": "#{0} of {1} for this deck",
        "ov_beat": "{0} of the {1} cards a reward can offer beat skipping.",
        "ov_counts": "Elites {0} · Rests {1} · Shops {2} · ? {3}",
        "ov_planned": "Planned on floor {0}.", "ov_relies": "Relies on", "ov_would_like": "Would like",
        "ov_deck_win": "Your deck: {1} cards",
        "ov_more": "+{0} more",
        "set_title": "Settings", "set_language": "Language", "set_show": "Show",
        "set_route": "Route plan on the map", "set_card": "Reasons on card rewards",
        "set_wants": "Each card's rank for your deck", "set_event": "Reasons on events",
        "set_choice": "Reasons when choosing cards (remove, upgrade, …)", "set_deck": "Deck check when you open the deck",
        "set_box": "This box", "set_size": "Text size", "set_opacity": "Opacity",
        "set_reset": "Put the box back in its place", "set_logs_head": "Logs", "set_logs": "Game logs to keep",
        "set_page": "Open the companion's page in the browser",
        "hdr_starting": "Starting…", "hdr_takeover": "Taking over SpireAdvisor's server…", "hdr_error": "Error: {0}",
        "hdr_model": "model {0} on the {1}", "hdr_loading": "loading the model…", "hdr_idle": "model loads when needed",
        "hdr_model_error": "model error: {0}", "hdr_no_bridge": "bridge mod not heard",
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
        "sum_map": "模型选择：{0}。之后的计划路线：{2}。",
        "sum_map_one": "模型选择：{0}。",
        "map_nothing": "没有哪张牌、遗物或牌组缺口特别突出：它取决于地图和整局的情况。",
        "card_nothing": "没有哪张牌、遗物或牌组缺口特别突出：它取决于整副牌和整局的情况。",
        "sum_pick_only": "模型选择：{0}。",
        "sum_rank": "对这副牌来说，{0}在卡牌奖励可能给你的 {2} 张牌中排第 {1}。",
        "sum_rank_best": "这次最好的选项{0}，在卡牌奖励可能给你的 {2} 张牌中排第 {1}。",
        "sum_bar": "这 {1} 张牌中，现在有 {0} 张比跳过更好。",
        "sum_close_card": "各选项选择后的胜率相差在 {0:.1f} 个百分点以内，属于模型的误差范围，不能决定这次选择。",
        "sum_win_other": "选择后胜率最高的是{0}，高 {1:.1f} 个百分点；模型选择是对当前界面的直接判断，更可信。",
        "no_after_state": "这里不显示胜率：这次奖励之后的地图还不知道（例如打完首领之后）。",
        "card_note": "理由来自模型在当前界面上的选择：每次只改一样东西（你的一张牌或遗物、多两张某类牌、生命值、本幕首领、剩下的精英），"
                     "再让模型判断一次。初始牌和初始遗物不会被列为理由。排名是每个选项在卡牌奖励可能给你的所有牌中的位置。",
        "wants_note": "把你角色的每张普通、罕见、稀有牌依次放进这次奖励，由模型与跳过比较打分。高于 0 表示模型宁可拿这张牌也不跳过。"
                      "按未升级版本计算；奖励中的牌按实际版本计算。",
        "wants_note_noskip": "把你角色的每张普通、罕见、稀有牌依次放进这次奖励，由模型与另一张奖励牌比较打分（这次奖励不能跳过）。"
                             "按未升级版本计算；奖励中的牌按实际版本计算。",
        "want_group": "现在最想要：{0}。",
        "unwant_group": "现在最不想要：{0}。",
        "want_item": "{0}（{1}…）",
        "why_rank_two": "对这副牌来说，在卡牌奖励可能给你的 {4} 张牌中，{0}排第 {1}，{2}排第 {3}。",
        "why_rank_one": "对这副牌来说，{0}在卡牌奖励可能给你的 {2} 张牌中排第 {1}。",
        "why_has_wanted": "{0}属于{1}，这正是这副牌现在最想要的。",
        "why_has_unwanted": "{0}属于{1}，这是这副牌现在最不想要的。",
        "event_nothing": "没有哪张牌、遗物或牌组缺口特别突出：它取决于事件本身和整局的情况。",
        "rs_works_with": "和你的{0}配合。", "rs_because": "因为你的{0}。",
        "rs_short": "你的牌组缺{0}，这张正好补上。", "rs_grows": "牌组里{0}越多，它越强。",
        "rs_hp_low": "你的生命值偏低（{0}/{1}）。", "rs_hp_full": "你的生命值是满的（{0}/{1}）。",
        "rs_gold": "你有 {0} 金币可以花。", "rs_boss": "适合对付本幕首领{0}。",
        "rs_elites": "有助于应对地图上剩下的精英。",
        "rs_held_back": "被你的{0}拖累。", "rs_needs_more": "牌组里{0}更多时才会更好。",
        "rs_better_full_hp": "满血时会更好。", "rs_better_low_hp": "血量更低时会更好。",
        "rs_other_boss": "对付本幕其他首领更好，不太适合{0}。",
        "rs_fewer_elites": "前方精英更少时会更好。",
        "rs_wanted": "带来{0}，正是这副牌现在最想要的。",
        "rs_unwanted": "带来{0}，而这副牌现在最不想要这个。",
        "ov_route": "路线规划", "ov_card": "卡牌奖励", "ov_event": "事件", "ov_choice": "选择卡牌",
        "ov_deck": "牌组检查", "ov_floor": "第 {0} 层", "ov_working": "分析中…",
        "ov_error": "无法分析这个界面：{0}", "ov_rank": "对这副牌排第 {0}/{1}",
        "ov_beat": "奖励可能给出的 {1} 张牌中，有 {0} 张比跳过更好。",
        "ov_counts": "精英 {0} · 休息 {1} · 商店 {2} · 问号 {3}",
        "ov_planned": "第 {0} 层时的规划。", "ov_relies": "依赖", "ov_would_like": "还想要",
        "ov_deck_win": "你的牌组：{1} 张牌",
        "ov_more": "还有 {0} 项",
        "set_title": "设置", "set_language": "语言", "set_show": "显示",
        "set_route": "地图上的路线规划", "set_card": "卡牌奖励的理由",
        "set_wants": "每张牌对你牌组的排名", "set_event": "事件选项的理由",
        "set_choice": "选择卡牌时的理由（删除、升级……）", "set_deck": "打开牌组时显示牌组检查",
        "set_box": "浮层", "set_size": "文字大小", "set_opacity": "不透明度",
        "set_reset": "把浮层放回原位", "set_logs_head": "日志", "set_logs": "保留的游戏日志数",
        "set_page": "在浏览器中打开伴侣程序页面",
        "hdr_starting": "正在启动…", "hdr_takeover": "正在接管 SpireAdvisor 的服务器…", "hdr_error": "错误：{0}",
        "hdr_model": "模型 {0}（{1}）", "hdr_loading": "正在加载模型…", "hdr_idle": "模型需要时加载",
        "hdr_model_error": "模型错误：{0}", "hdr_no_bridge": "未收到桥接模组消息",
    },
}


def w(lang: str, key: str, *args: object) -> str:
    table = WORDS.get(lang) or WORDS["en"]
    text = table.get(key) or WORDS["en"].get(key) or key
    return text.format(*args) if args else text
