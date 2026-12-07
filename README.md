# SpireAdvisor What-If

A companion for the [SpireAdvisor](https://github.com/YuuLuo/spire-advisor) mod for **Slay the Spire 2**.
SpireAdvisor tells you the AI's pick; this shows you **why**, and **what happens if you pick something
else**, using the mod's own model, on a local web page next to the game.

- **Compare options:** for a card reward, shop, campfire, rewards screen, card removal or the map, it builds
  the game state *after* each option and asks the model for the win chance of each one. Every row says how
  far it is from the best option and which cards, relics, potions, HP or gold make the difference.
- **Why?:** for any option on any screen, combat included, the few things that push the model towards
  or away from it compared with the best alternative, plus a short reason.
- **Map routes:** for each next node, the path the model would take from there to the boss, with its
  elites, rests, shops and `?` rooms.
- English or 中文. Chinese names are the game's own translations.

It never changes the mod or the game. Your in-game advice stays exactly the same.

> Not affiliated with Mega Crit or the SpireAdvisor author. The numbers are the model's estimates of
> made-up game states, not simulations; differences under about 1–2 points are noise.

## How it works

```
Game + SpireAdvisor ──TCP 47800──► companion relay ──► the mod's own server (port 47810)
                                    (forwards every byte unchanged; keeps a copy of each decision)
Browser ◄── http://127.0.0.1:47801 ── companion page; Compare / Why? run on the GPU only when you click
```

The mod connects to an advisor server on port 47800. The companion starts the mod's own server
(unmodified, with the mod's own Python) on a side port and relays the traffic, keeping a copy of each
decision. Compare and Why? edit those decisions into made-up states and score them with the same
model the mod uses, loaded from your installed mod. Start the game without the companion and the mod
works exactly as before.

## Requirements

- Windows 10 or 11.
- Slay the Spire 2 with the SpireAdvisor mod (tested with **1.7.4**). Start the game once with the mod
  and wait until its advisor panel connects, so the mod has set up its own Python.
- Python 3.11 or newer (tested with 3.12), separate from the mod's Python.
- An NVIDIA GPU is recommended: on an RTX 4060 Laptop GPU a click takes about 0.2–0.4 s (map routes up
  to about 2 s). Without one it runs on the CPU, more slowly.
- About 3 GB of disk space for PyTorch.

## Install

In PowerShell:

```powershell
git clone https://github.com/qingshanlanshan/spire-advisor-whatif.git
cd spire-advisor-whatif
py -3.12 -m venv "$HOME\.spire-whatif\venv"
```

(`py` comes with the python.org installer; with another Python 3.11+, run its `python.exe -m venv` instead.
Keep the environment at `%USERPROFILE%\.spire-whatif\venv`: the shortcut and the `.cmd` file use it.)

Install PyTorch for your GPU into that environment. Pick the command for your CUDA version at
[pytorch.org](https://pytorch.org/get-started/locally/) (Pip). The tested build is:

```powershell
& "$HOME\.spire-whatif\venv\Scripts\python.exe" -m pip install "torch==2.15.0+cu132" -f https://download.pytorch.org/whl/cu132
```

Then the rest, and the desktop shortcut:

```powershell
& "$HOME\.spire-whatif\venv\Scripts\python.exe" -m pip install -r requirements.txt
& "$HOME\.spire-whatif\venv\Scripts\python.exe" install.py
```

`install.py` copies the program to `%USERPROFILE%\.spire-whatif\app` and puts **SpireAdvisor What-If**
on your desktop. Right-click the shortcut to pin it to the taskbar or Start. Run `install.py` again after
updating (`git pull`); your settings in the installed copy are kept.

## Use

1. Double-click **SpireAdvisor What-If**. The page opens in your browser at once and the model loads
   onto the GPU (about 10 s; on later starts, the model you used last).
2. The companion starts the mod's server, then the game through Steam. If the game is already running,
   the page asks you to close it first, and everything starts as soon as it is closed.
3. Play as usual. The page follows the current decision and shows the mod's options with the model's
   probabilities.
   - **Compare options** on these screens:

     | Screen | What is compared |
     |---|---|
     | Card reward | every card and Skip |
     | Rewards / treasure | gold, relic, potion vs Proceed (a card pack only opens the card reward) |
     | Shop | each card, relic, potion (gold paid), card removal (its best card), Leave |
     | Campfire | Rest (+30% max HP) and Smith (best card to upgrade); other options are listed without numbers |
     | Card removal / upgrade | each card you can pick |
     | Map | for each next node: win chance standing there, the model's path to the boss, its elites / rests / shops / `?` |

     Each option is scored on the map screen right after the room, with only its effect applied. A
     summary on top sets the model's own pick against the highest win chance.
   - **Why?** next to any option compares it with the best other option: in win-chance points out of
     combat, otherwise in the model's action score. It lists what drives the difference most, then a
     short reason.

**Model's pick vs win chance.** The pick is the model's direct judgement of the screen (its policy). The
win chances are its estimates of the made-up states after each option (its value estimate). The two can
rank the weaker options differently; gaps under 1–2 points don't overrule the pick.

**When it stops.** The companion has no window. While the game is running, the game's advisor is never
cut off.

- Close the last page tab (a reload doesn't count) or press **⏻**: the model is released from the GPU.
  If the game isn't running, the companion stops. If it is, the relay and the mod's server keep serving
  it, and double-clicking the shortcut again brings the page and the model back.
- The game closes: everything stops 15 s later.
- The game hasn't been running for 5 minutes (for example, you never started it): everything stops. The
  page counts down.

`Start SpireAdvisor + Companion.cmd` in the installed folder starts it with a console window instead, which
is handy for seeing what it does.

## Settings

⚙ on the page: language (English / 中文) and recording traffic for tests. In Chinese, card, relic,
potion and event names come from your installed game (`SlayTheSpire2.pck`, read-only) and are cached
until the game updates.

More in `%USERPROFILE%\.spire-whatif\app\settings.local.json` (created when you change a setting):

| Key | Default | Meaning |
|---|---|---|
| `launch_game` | `true` | start the game through Steam after the companion is up |
| `exit_with_game` | `true` | stop 15 s after the game closes |
| `stop_when_page_closed` | `true` | release the model when the last tab closes (and stop if the game isn't running) |
| `stop_after_game_idle_min` | `5` | stop when the game hasn't been running this long (`0` = never) |
| `preload_model` | `true` | load the model at start and when the game switches model (no GPU work until a click) |
| `listen_port`, `upstream_port`, `web_port` | `47800`, `47810`, `47801` | ports |
| `mod_dir`, `mod_python` | auto | override the SpireAdvisor folder or the mod's Python |

The companion finds the newest SpireAdvisor in the game's `mods` folder or the Steam Workshop, and the
mod's Python in `%USERPROFILE%\.spireadvisor`.

## Limits

- Estimates of made-up states, not simulations. Fights, `?` rooms and relic or potion pickup effects are
  not simulated; combat gets Why? only.
- Map paths keep HP, deck and gold as they are now; a node reached by several paths is scored as if
  reached by one of them.
- A SpireAdvisor update can change its internal data format. The page then warns about an untested mod
  version, and Compare or Why? may fail until this project is updated. The advice in the game is never
  affected.

## Troubleshooting

Logs are in `%LOCALAPPDATA%\SpireWhatIf`:

- `companion.log`: the companion
- `modserver.log`: the mod's server
- `console.log`: start-up output
- `launch.log`: each start from the shortcut

- **The page keeps saying "Close the game".** The game is running with the mod's own server on port
  47800. Close it; the companion takes over and reopens it.
- **Nothing opens.** Check `launch.log` and `console.log`. Ports 47800, 47801 and 47810 must be free (or
  change them in the settings).
- **Compare / Why? shows an error.** Check `companion.log`. After a SpireAdvisor update, see Limits.

## Uninstall

```powershell
& "$HOME\.spire-whatif\venv\Scripts\python.exe" "$HOME\.spire-whatif\app\install.py" --uninstall
```

This removes the shortcut. Then delete `%USERPROFILE%\.spire-whatif` (program and Python environment)
and `%LOCALAPPDATA%\SpireWhatIf` (logs and caches). Nothing else was changed.

## Development

- `companion/`: relay, mod-server launcher, recorder, web page and API, start-up and stop rules.
- `whatif/`: editing the mod's frames, building each option's state, map routes, factors, reasons.
- `launch.py`: what the shortcut runs (opens the page, starting the companion if needed).
- `install.py`: copies the program and makes the shortcut.
- `tools/make_icon.py`: draws `companion/icon.ico`.

Run from the checkout with a console: `python -B -m companion` (`--no-game`, `--no-browser`, `--record`,
`--listen/--upstream/--web <port>`, `--stop-after-idle <minutes>`). Edits to `whatif/` take effect on the
next click without a restart. The shortcut runs the installed copy, so run `install.py` after changes.

Tests run on recorded screens. Turn on recording in ⚙ (or start with `--record`) and play a few
screens. `recordings/` is git-ignored because it holds your game states. Screens not recorded yet are
skipped.

```powershell
& "$HOME\.spire-whatif\venv\Scripts\python.exe" -B -m pytest -q -p no:cacheprovider tests
& "$HOME\.spire-whatif\venv\Scripts\python.exe" -B -m whatif.inspect recordings\<file>.sarec   # list decisions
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

SpireAdvisor What-If 是《杀戮尖塔 2》SpireAdvisor 模组的伴侣程序：在本地网页上用模组自己的模型回答
“如果选另一个会怎样”。

- **比较选项**：卡牌奖励、商店、篝火、奖励、删牌和地图，算出每个选项之后的胜率，并说明差距来自哪些牌、遗物、药水、生命或金币。
- **为什么？**：任何界面（包括战斗）都能查看影响模型判断的主要因素和简短理由。
- 不修改模组和游戏，游戏内建议完全不变。

安装：按上面的 Install 步骤操作（需要 Windows、已运行过一次的 SpireAdvisor、Python 3.11+；建议使用 NVIDIA 显卡）。
运行 `install.py` 后，双击桌面上的 **SpireAdvisor What-If** 即可。页面右上角 ⚙ 可切换为中文，卡牌等名称使用游戏官方译名。
