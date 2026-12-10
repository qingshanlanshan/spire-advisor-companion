# SpireAdvisor Companion

A companion for the [SpireAdvisor](https://github.com/YuuLuo/spire-advisor) mod for **Slay the Spire 2**.
SpireAdvisor tells you the AI's pick; the companion shows **why**, in a panel drawn over the game, using
the mod's own model.

- **Route plan:** when you open the map, the act map with the route the model plans from here to the
  boss, the route after each other next node (elites / rests / shops / `?` on the way), and why the model
  goes that way (e.g. "You have 233 gold to spend").
- **Card rewards:** why the model takes this card over the others, in words: "Your deck is short on energy
  cards; this fills that gap", "Works with your Trash to Treasure", "Your HP is low (41/75)", "Good
  against this act's boss, Vantom", "Helps with the elites still on the map", what to build towards
  ("Gets better as you add more Shiv cards"), and why the others lose ("Brings orb cards, which this deck
  wants least right now"). Also each card's rank among every card a reward can offer your character
  ("#12 of 86 for this deck") and which kinds of cards the deck wants most and least.
- **Events:** why the model picks the option it does (your HP, gold, a card or relic, the boss).
- **Card choices** outside combat (remove, upgrade, transform, choose a card, ...): the same, for each card.
- **Deck check:** when you open your deck, what the deck relies on and what the model would like added
  or removed, each measured by changing the deck and asking the model again.
- Every panel can be turned off. English or 中文 (Chinese names are the game's own translations).

It never changes the SpireAdvisor mod or its models, and your in-game advice stays exactly the same.

> Not affiliated with Mega Crit or the SpireAdvisor author. The reasons are measurements of the model on
> made-up game states, not simulations or proven strategy.

## How it works

```
Game + SpireAdvisor ──TCP 47800──► companion relay ──► the mod's own server (port 47810)
                                    (forwards every byte unchanged; keeps a copy of each decision)
Game + our bridge mod ──UDP 47802──► companion   ("the deck view / the map is open")
Companion ──► overlay window over the game, and a settings page at http://127.0.0.1:47801
```

- **Relay.** The mod connects to an advisor server on port 47800. The companion starts the mod's own
  server (unmodified, with the mod's own Python) on a side port and relays the traffic, keeping a copy
  of each decision. The panels edit those decisions into made-up states and score them with the same
  model the mod uses, loaded from your installed mod.
- **Bridge mod.** The companion installs a tiny mod of its own, **SpireAdvisor Companion bridge**, in its
  own folder (`<game>\mods\SpireAdvisorCompanionBridge`). It does two things:
  - It **starts the companion with the game**, the way SpireAdvisor starts its own server: in the
    background, with no window. The companion stops when the game closes.
  - It tells the companion which screens are open. The game doesn't tell SpireAdvisor when you open your
    deck or the map by hand.

  It is active only when SpireAdvisor is: its manifest depends on SpireAdvisor, so the game loads it right
  after SpireAdvisor and not at all without it, and it checks again when it starts. It doesn't change the
  game (`affects_gameplay: false`) and never touches SpireAdvisor's folder.
- **Overlay.** A see-through box on top of the game. It never takes the focus from the game, and it shows
  only while the game is in front. **Drag it** anywhere; it stays there (double-click its top to put it
  back). Its header is always there, even with nothing else to show: the companion's name and version, and
  its state (SpireAdvisor's version, the model loading or on the GPU, any problem). **⚙** on the header
  shows the settings in the box; **⚙** again goes back. No odds or percentages: SpireAdvisor already shows
  them, so the box only says why.
- **Any start order.** The game and the companion start in any order, and the companion never opens the
  game. If the game was first, its mod is already running its own server on port 47800: the companion
  stops that one server (it checks the command line and stops nothing else) and listens in its place.
  The mod reconnects within a moment. You can close and reopen the game as often as you like.

Start the game without the companion and the mod works exactly as before.

## Requirements

- Windows 10 or 11. Run the game in fullscreen or windowed; the overlay follows the game window.
- Slay the Spire 2 with the SpireAdvisor mod (tested with **1.7.4**). Start the game once with the mod
  and wait until its advisor panel connects, so the mod has set up its own Python.
- Python 3.11 or newer (tested with 3.12), separate from the mod's Python.
- An NVIDIA GPU is recommended. On an RTX 4060 Laptop GPU a panel takes about 0.2–0.5 s (the first one
  after the model loads about 1.5 s, a map with many branches up to about 2 s). Without one it runs on
  the CPU, more slowly.
- About 3 GB of disk space for PyTorch.

## Install

In PowerShell:

```powershell
git clone https://github.com/qingshanlanshan/spire-advisor-companion.git
cd spire-advisor-companion
py -3.12 -m venv "$HOME\.spire-whatif\venv"
```

(`py` comes with the python.org installer; with another Python 3.11+, run its `python.exe -m venv` instead.
Keep the environment at `%USERPROFILE%\.spire-whatif\venv`: the shortcut and the `.cmd` file use it.
The folder keeps the project's earlier name.)

Install PyTorch for your GPU into that environment. Pick the command for your CUDA version at
[pytorch.org](https://pytorch.org/get-started/locally/) (Pip). The tested build is:

```powershell
& "$HOME\.spire-whatif\venv\Scripts\python.exe" -m pip install "torch==2.15.0+cu132" -f https://download.pytorch.org/whl/cu132
```

Then the rest, the bridge mod and the desktop shortcut:

```powershell
& "$HOME\.spire-whatif\venv\Scripts\python.exe" -m pip install -r requirements.txt
& "$HOME\.spire-whatif\venv\Scripts\python.exe" install.py
```

`install.py` copies the program to `%USERPROFILE%\.spire-whatif\app`, builds the bridge mod with the C#
compiler that comes with Windows and copies it to the game's `mods` folder, and puts **SpireAdvisor
Companion** on your desktop. Right-click the shortcut to pin it to the taskbar or Start. Run `install.py`
again after updating (`git pull`); your settings in the installed copy are kept.

**Restart the game once after installing** so it loads the bridge mod. From then on, starting the game
starts the companion.

## Use

1. Start the game as usual. With SpireAdvisor on, the bridge mod starts the companion in the background
   and it takes over the advisor's port before SpireAdvisor's own server comes up, so the game's advice
   goes through the companion from the start. The model loads onto the GPU while the game starts.
2. To change settings, click **⚙** on the box: they open in the box, in the game (click **⚙** again to
   go back). The same settings are on the companion's page, http://127.0.0.1:47801/, which the desktop
   shortcut opens. The shortcut also starts the companion without the game (it then keeps running when
   the game closes, and the game uses it when it starts). If the game was started first without the
   companion, the page shows "taking over from the game's own advisor server" for a moment.
3. Play as usual. The overlay appears on the right of the game (drag it wherever you like):

   | When | Panel |
   |---|---|
   | You choose your next room, or open the map | **Route plan** (opened during a fight: the plan from your last map choice, marked with its floor) |
   | A card reward | **Card reward**: the model's pick and reasons, each card's rank for your deck, what the deck wants |
   | An event | **Event**: each option, and why the model picks the one it does |
   | Choosing cards outside combat (remove, upgrade, transform, ...) | **Card choice**: each card, and why |
   | You open your deck | **Deck check**: what the deck relies on and what the model would like |

   Nothing shows in combat, in shops and at campfires, or when an event has only one way on.

The settings page also shows the same panel ("On screen now"), so you can read it on a second screen.

**Reasons.** Each reason is measured: one thing is changed in a copy of the screen and the model is asked
again. The things changed are a card group or relic of yours, a potion, your HP, your gold, two more cards
of one kind (block, draw, energy, AoE, Powers, ...), the act's boss (each other boss of the act in its
place), and the elites left on the map (made normal fights). A reason is named only when it moves the pick
clearly. On a card reward it must also move the pick itself against Skip, and favour it over the other
cards offered: a change that makes every card better than skipping says nothing about this card. Your
starting cards and relics (Strikes, Defends, ...), their upgraded versions and relics that only act on
pickup are never named, since every run has them. "Wants most / least right now" comes from scoring every
card a reward can offer you. The boss and the elites ahead rarely change a card pick, so they appear only
when they do. Other options get a line only when something real holds them back.

**Route plan.** There are no win chances on the map: the next room itself (the fight, the event) can't be
simulated, and it is most of the difference. The model's pick already weighs the room; the planned
routes keep HP, deck and gold as they are now.

**Card ranking.** Every Common, Uncommon and Rare card of your character is put into this reward in turn
(in place of the first offer) and scored against Skip with the same head that makes the mod's advice; a
real offer rebuilt this way scores within a fraction of a point of the original. It is the model's
preference for this deck right now, not a tier list.

**When it runs.** Panels are computed when their screen comes up, on the GPU; a panel that is turned off
is never computed. The companion has no window. Started by the game, it stops when the game closes (right
away, or 15 s after a crash). Started from the shortcut, it keeps running when you close the game, and five
minutes after the game closes it releases the model from the GPU until the game comes back. **⏻** on the
page stops it; while the game runs, its advice then stops until the game is restarted.

`Start SpireAdvisor + Companion.cmd` in the installed folder starts it with a console window instead, which
is handy for seeing what it does.

## Settings

In the game (⚙ on the box) and on the page: language (English / 中文); each panel (route plan,
card-reward reasons, the card ranking, event reasons, card-choice reasons, deck check) on or off; text size;
opacity; putting the box back in its place; and how many game logs to keep. There is no switch that could
leave you without a way back: the companion always starts with the game, and the box's header (with ⚙)
stays even with every panel off. In Chinese, card, relic, potion and event names come from your installed game
(`SlayTheSpire2.pck`, read-only) and are cached until the game updates.

**Game logs.** Every screen the mod is asked about is logged, always: one compressed file per game (about
1 MB for a whole run) in `%LOCALAPPDATA%\SpireWhatIf\logs`. The newest 10 are kept ("Game logs to keep",
1–50). They stay on your computer; they help look into a problem afterwards and feed the tests.

More in `%USERPROFILE%\.spire-whatif\app\settings.local.json` (created when you change a setting):

| Key | Default | Meaning |
|---|---|---|
| `release_model_after_min` | `5` | release the model from the GPU this long after the game closes |
| `stop_after_idle_min` | `0` | stop when neither the game nor the page has been used this long (`0` = never) |
| `preload_model` | `true` | load the model while the game runs, before the first panel |
| `listen_port`, `upstream_port`, `web_port`, `bridge_port` | `47800`, `47810`, `47801`, `47802` | ports (the bridge mod always reports to 47802) |
| `mod_dir`, `mod_python` | auto | override the SpireAdvisor folder or the mod's Python |

The companion finds the newest SpireAdvisor in the game's `mods` folder or the Steam Workshop, and the
mod's Python in `%USERPROFILE%\.spireadvisor`.

## Limits

- Measurements of the model on made-up states, not simulations. Fights, `?` rooms and relic or potion
  pickup effects are not simulated.
- Planned routes keep HP, deck and gold as they are now, so the far end of a route is the least certain.
- The card ranking scores unupgraded cards in one offer slot. Cards of other pools (colorless, other
  characters) aren't ranked.
- The deck check sorts cards into kinds from the mod's card catalog (numbers and card text) and tests a
  kind with one example card, so a few cards may be sorted imperfectly.
- A SpireAdvisor update can change its internal data format. The page then warns about an untested mod
  version and a panel may show an error until this project is updated. The advice in the game is never
  affected.
- A game update can rename the screens the bridge mod watches; the bridge then stays quiet and the deck
  check doesn't open, while everything else keeps working.

## Troubleshooting

Logs are in `%LOCALAPPDATA%\SpireWhatIf`:

- `logs\`: the game logs (see Settings)
- `companion.log`: the companion
- `modserver.log`: the mod's server
- `console.log`: start-up output
- `launch.log`: each start from the shortcut

The bridge mod writes lines starting with `[SpireAdvisorCompanionBridge]` to the game's log
(`%APPDATA%\SlayTheSpire2\logs\godot.log`).

- **The page says "bridge mod: not heard", or the companion doesn't start with the game.** Restart the
  game once after installing. Make sure SpireAdvisor and **SpireAdvisor Companion bridge** are both on in
  the game's mod list. The game's log shows what the bridge did (lines starting with
  `[SpireAdvisorCompanionBridge]`), and `launch.log` each start it asked for.
- **No overlay.** Check that **Show the overlay over the game** and the panel are on, and that the game is
  the window in front. The page's "On screen now" shows what the overlay would draw.
- **"Port 47800 is used by another program".** Something other than the mod's own server holds the port.
  Close it, then start the companion again.
- **Nothing opens.** Check `launch.log` and `console.log`. Ports 47800, 47801, 47802 and 47810 must be
  free (or change them in the settings).
- **A panel shows an error.** Check `companion.log`. After a SpireAdvisor update, see Limits.

## Uninstall

```powershell
& "$HOME\.spire-whatif\venv\Scripts\python.exe" "$HOME\.spire-whatif\app\install.py" --uninstall
```

This removes the shortcut and the bridge mod's folder (so the game no longer starts the companion). Then delete `%USERPROFILE%\.spire-whatif` (program
and Python environment) and `%LOCALAPPDATA%\SpireWhatIf` (logs and caches). Nothing else was changed.

## Development

- `companion/`: relay, mod-server launcher, recorder, bridge listener (`bridge.py`), which panel to show
  and its background work (`auto.py`), the overlay window (`overlay.py`), settings page and API, start-up
  and stop rules.
- `whatif/`: editing the mod's frames, map routes, reasons, the card ranking (`wants.py`) and the deck
  check (`concepts.py`; new cards are built the way the game encodes them, and the tests check this
  against every recorded card).
- `bridge/`: the bridge mod (`SpireAdvisorCompanionBridge.cs` and its manifest) and `build.py`, which
  compiles it against your installed game and installs or removes it.
- `launch.py`: what the shortcut runs (opens the page, starting the companion if needed).
- `install.py`: copies the program, installs the bridge mod and makes the shortcut.
- `tools/make_icon.py`: draws `companion/icon.ico`.

Run from the checkout with a console: `python -B -m companion` (`--no-browser`, `--no-overlay`,
`--record`, `--listen/--upstream/--web/--bridge <port>`, `--stop-after-idle <minutes>`). Edits to
`whatif/` take effect on the next screen without a restart. The shortcut runs the installed copy, so run
`install.py` after changes.

Tests run on recorded screens: the newest game logs, and recordings made with `--record` (all traffic,
uncompressed, in `recordings/`, which is git-ignored because it holds your game states). Screens not
recorded yet are skipped.

```powershell
& "$HOME\.spire-whatif\venv\Scripts\python.exe" -B -m pytest -q -p no:cacheprovider tests
& "$HOME\.spire-whatif\venv\Scripts\python.exe" -B -m whatif.inspect "$env:LOCALAPPDATA\SpireWhatIf\logs\<file>.sarec.gz"   # list decisions
```

## Credits

- [SpireAdvisor](https://github.com/YuuLuo/spire-advisor) by YuuLuo (MIT). This project uses the mod's
  code from your installation at run time and includes a port of part of it; see
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- Slay the Spire 2 by Mega Crit.

## License

[MIT](LICENSE). The parts derived from SpireAdvisor keep its MIT notice; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## 中文简介

SpireAdvisor Companion 是《杀戮尖塔 2》SpireAdvisor 模组的伴侣程序：用模组自己的模型，在游戏画面上方的浮层里说明模型**为什么**这样选。

- **路线规划**：打开地图时，显示本幕地图、模型到 Boss 的计划路线、先走其他节点时的路线（途经的精英、休息、商店、问号数量），以及模型为什么这样走（例如“你有 233 金币可以花”）。
- **卡牌奖励**：用文字说明模型为什么选这张而不是其他的：“你的牌组缺能量牌，这张正好补上”“和你的化废为宝配合”“你的生命值偏低（41/75）”“适合对付本幕首领”“有助于应对地图上剩下的精英”，今后该往哪个方向构筑（“牌组里小刀牌越多，它越强”），以及其他选项为什么输（“带来充能球牌，而这副牌现在最不想要这个”）。另外还有每张牌在你角色所有可能出现的卡牌中对这副牌的排名，以及这副牌最想要和最不想要的牌的种类。
- **事件**：模型为什么选这个选项（生命、金币、某张牌或遗物、首领）。
- **选择卡牌**（战斗外的删除、升级、变化、选牌……）：同样说明每张牌的理由。
- **理由怎么来的**：每条理由都是测出来的：在当前画面的副本里只改一样东西（你的一组牌或遗物、药水、生命、金币、多两张某类牌、换成本幕其他首领、把剩下的精英换成普通怪），再让模型判断一次。只有明显改变选择的才会写出来；卡牌奖励中还必须改变这张牌相对跳过的评分，并且比其他奖励牌更受影响。初始牌和初始遗物（打击、防御……）、它们的升级版以及只在拾取时生效的遗物不会被列为理由。浮层里不显示概率或百分比：SpireAdvisor 已经显示了。
- **牌组检查**：打开牌组时，显示这副牌依赖什么、模型还想加入或删掉什么，每一项都是改动牌组后让模型重新打分得到的。
- **游戏内设置**：点浮层上的 **⚙**，设置直接显示在浮层里：语言、每个面板的开关（关闭的面板不会计算）、文字大小、不透明度、把浮层放回原位、保留的游戏日志数。浮层可以**拖动**到任意位置并会记住（双击顶部回到原位）。浮层顶部始终显示伴侣程序的名称、版本和状态（SpireAdvisor 版本、模型是否在加载或已在 GPU 上、出现的问题），即使没有面板也会显示；点 **⚙** 打开设置，再点一次 **⚙** 返回。浮层不会抢走游戏的焦点，只在游戏处于前台时显示。
- **游戏日志**：始终记录模组被询问的每个画面，每局一个压缩文件（整局约 1 MB），保存在 `%LOCALAPPDATA%\SpireWhatIf\logs`，默认保留最新 10 个（可设 1–50）。只保存在本机。
- **桥接模组**：`install.py` 会在游戏的 `mods` 文件夹里装一个我们自己的小模组 `SpireAdvisorCompanionBridge`（单独的文件夹，不改动 SpireAdvisor，不影响游戏玩法）。它像 SpireAdvisor 启动自己的服务器那样，**随游戏在后台启动伴侣程序**（游戏关闭时伴侣程序也会停止），并把“哪些界面打开着”发给本机的伴侣程序。它只在 SpireAdvisor 加载时工作：清单里声明依赖 SpireAdvisor，没有 SpireAdvisor 时游戏不会加载它。安装后请重启一次游戏。
- **网页**：双击桌面上的 **SpireAdvisor Companion** 或打开 http://127.0.0.1:47801/，可以看到同样的设置和当前面板（桌面快捷方式也可以不开游戏单独启动伴侣程序）。游戏和伴侣程序谁先启动都可以，伴侣程序不会打开游戏。
- 不修改 SpireAdvisor 模组和它的模型，游戏内建议完全不变。这些理由是对模型的测量，不是已被证明的策略。

安装：按上面的 Install 步骤操作（需要 Windows、已运行过一次的 SpireAdvisor、Python 3.11+；建议使用 NVIDIA 显卡）。运行 `install.py` 后重启一次游戏，之后正常启动游戏即可，伴侣程序会自动启动。设置页可切换为中文，卡牌等名称使用游戏官方译名。
