# SpireAdvisor Companion

A companion for the [SpireAdvisor](https://github.com/YuuLuo/spire-advisor) mod for **Slay the Spire 2**.
SpireAdvisor tells you the AI's pick; the companion shows **why**, in a panel drawn over the game, using
the mod's own model.

- **Route plan:** when you open the map, the act map with the route the model plans from here to the
  boss, the route after each other next node (elites / rests / shops / `?` on the way), and why the model
  goes that way (e.g. "You have 233 gold to spend"). The rooms you can go to next are numbered 1, 2, 3 from
  left to right on the map, and the rows use the same numbers ("Room 2 · Elite"). Below it, your run's **top three strengths and
  weaknesses** in win-chance points ("Bulk Up+ +6.5", "Short on card draw −2.5", "Missing HP (41/75)"),
  whether the deck is **ready for this act's elites**, and for a next room that is a fight, what such
  fights have cost you this act ("Elites this act so far: 15 HP lost on average (3 fights); the model
  expected 18").
- **Card rewards:** why the model takes this card over the others, in words: "Your deck is short on energy
  cards; this fills that gap", "Works with your Trash to Treasure", "Your HP is low (41/75)", "Good
  against this act's boss, Vantom", "Helps with the elites still on the map", what to build towards
  ("Gets better as you add more Shiv cards"), and why the others lose ("Brings orb cards, which this deck
  wants least right now"). Also each card's rank among every card a reward can offer your character
  ("#12 of 86 for this deck") and which kinds of cards the deck wants most and least.
- **Events:** why the model picks the option it does (your HP, gold, a card or relic, the boss). An
  Ancient's relic choices are shown by their relics ("Touch of Orobas (Cracked Core → Infused Core)",
  "Blood-Soaked Rose + Enthralled"), not as three "Relic Option"s.
- **Upgrades:** the top three cards to upgrade, best first, each with what the upgrade changes ("Upgrade:
  Block 3 → 5, loses Exhaust") and why the model wants it ("Works with your Trash to Treasure", "Your deck
  has few block cards, so a stronger one counts for more"), and whether the pick is clearly ahead or a close
  call.
- **Other card choices** outside combat (remove, transform, choose a card, ...): the same reasons, for each
  card.
- **Win-chance bars:** on card rewards, upgrades, removals and an Ancient's relics, a bar for each choice:
  how much it changes the model's win chance against Skip (or changing nothing), green to the right for a
  gain and red to the left for a loss, with the points ("+2.1 points"). The win chance itself isn't shown:
  SpireAdvisor already shows it.
- **Fights:** the HP the model predicts the whole fight will cost, as predicted when it began and now (from
  how it's going), and what it has actually cost so far. Afterwards the card reward and the map say what the last fight cost and what was expected.
- **Deck check:** when you open your deck, what the deck relies on and what the model would like added
  or removed, each measured by changing the deck and asking the model again.
- Every panel and every extra (strengths, readiness, fight HP, bars, ...) is its own switch. English or 中文
  (Chinese names are the game's own translations).

It never changes the SpireAdvisor mod or its models, and your in-game advice stays exactly the same.

> Not affiliated with Mega Crit or the SpireAdvisor author. The reasons are measurements of the model on
> made-up game states, not simulations or proven strategy.

## How it works

```
Game + SpireAdvisor ──TCP 47800──► companion relay ──► the mod's own server (port 47810)
                                    (forwards every byte unchanged; keeps a copy of each decision)
Game + our mod ◄──UDP 47802──► companion   ("the deck view / the map is open"; the box to draw, clicks on it)
Companion ──► the box, drawn in the game by our mod, and a settings page at http://127.0.0.1:47801
```

- **Relay.** The mod connects to an advisor server on port 47800. The companion starts the mod's own
  server (unmodified, with the mod's own Python) on a side port and relays the traffic, keeping a copy
  of each decision. The panels edit those decisions into made-up states and score them with the same
  model the mod uses, loaded from your installed mod. SpireAdvisor 1.9 checks the port with a "hello" before
  it uses a server it didn't start, and wants an answer at once; while the mod's server is still loading,
  the relay answers that check itself, so SpireAdvisor waits for the companion instead of moving its own
  server to another port.
- **One folder in the game's mods.** Everything is in `<game>\mods\SpireAdvisorCompanion`: the companion's
  code and a tiny mod of ours, **SpireAdvisor Companion** (`SpireAdvisorCompanion.dll`). The mod does two
  things:
  - It **starts the companion with the game**, the way SpireAdvisor starts its own server: in the
    background, with no window, using SpireAdvisor's own Python (read-only: nothing is installed into it),
    or the companion's own if you made one (see Install). The companion stops when the game closes.
  - It tells the companion which screens are open. The game doesn't tell SpireAdvisor when you open your
    deck or the map by hand.
  - It **draws the companion's box in the game**, with the game's own UI toolkit (Godot), the way
    SpireAdvisor draws its panel. The companion says what to show; the mod sends back your clicks.

  It is active only when SpireAdvisor is: its manifest depends on SpireAdvisor, so the game loads it right
  after SpireAdvisor and not at all without it, and it checks again when it starts. It doesn't change the
  game (`affects_gameplay: false`) and never touches SpireAdvisor's folder.
- **The box.** A see-through box in the game, above its screens. Clicks, drags and the mouse wheel over it
  go to the box, not to the game. **Drag it** anywhere; it stays there (double-click its top to put it
  back). A panel taller than the box **scrolls with the mouse wheel** over it (the header stays; a thin bar on
  the right shows where you are). If our mod can't draw it (the game's log says why), the companion draws
  the same box as a window of its own over the game instead, if its Python has Tk (see Install). Its
  header is always there, even with nothing else to show: the companion's name and version, and
  its state (SpireAdvisor's version, the model loading or on the GPU, any problem). **⚙** on the header
  shows the settings in the box; **⚙** again goes back. No pick odds or win chance: SpireAdvisor already
  shows them, so the box says why, and how much each choice changes the win chance.
- **Any start order.** The game and the companion start in any order, and the companion never opens the
  game. If the game was first, its mod is already running its own server on port 47800: the companion
  stops that one server (it checks the command line and stops nothing else) and listens in its place.
  The mod reconnects within a moment. You can close and reopen the game as often as you like.

Start the game without the companion and the mod works exactly as before.

## Requirements

- Windows 10 or 11. Run the game in fullscreen or windowed; the overlay follows the game window.
- Slay the Spire 2 with the SpireAdvisor mod from [its GitHub releases](https://github.com/YuuLuo/spire-advisor/releases): made for **1.9.0** (the game's
  v0.115.0); 1.7.4 works too. In its zip, open the `mod` folder and copy the `SpireAdvisor` folder in it into
  the game's `mods` folder, so that you get `<game>\mods\SpireAdvisor\`.
- SpireAdvisor's [model file](https://github.com/YuuLuo/spirenet/releases) (`.pt`) for each character you play, in the folder that **Open Models
  Folder** in SpireAdvisor's panel opens.
- Optional, for the companion's own Python (see below): Python 3.10 or newer from
  [python.org](https://www.python.org/downloads/), and an NVIDIA graphics card for the faster build.

## Install

There are two ways; pick one.

- **One download from GitHub** (below): one folder for the game's `mods`. The game starts the companion.
- **The box from the Steam Workshop, plus the add-on from GitHub** (further below). The Workshop doesn't let
  a mod start programs, so there the box and the companion that fills it come separately.

### One download from GitHub

1. Download `SpireAdvisorCompanion-<version>.zip` from the
   [Releases](https://github.com/qingshanlanshan/spire-advisor-companion/releases) page.
2. Unzip it into the game's `mods` folder, next to `SpireAdvisor`, so that you get
   `<game>\mods\SpireAdvisorCompanion\`. (In Steam: right-click Slay the Spire 2, **Manage**, **Browse
   local files**.)
3. Start the game. SpireAdvisor and **SpireAdvisor Companion** should both be on in the game's mod list.

That's all: from then on, starting the game starts the companion. It uses SpireAdvisor's own model and
SpireAdvisor's own Python. The very first time, SpireAdvisor sets up its Python while the game starts, and
the companion waits for it.

**Upgrade:** close the game, delete the folder and unzip the new version. Your settings are kept: they are in
`%LOCALAPPDATA%\SpireAdvisorCompanion`, not in the folder.

**Uninstall:** close the game and delete the folder. Or run `uninstall.cmd` in it, which can also delete the
companion's settings and logs. SpireAdvisor is not touched either way.

### The Workshop box and the add-on

1. Install SpireAdvisor from GitHub and its model files (see Requirements above), and subscribe to
   **SpireAdvisor Companion** on the Steam Workshop. Start the game once, so SpireAdvisor sets up its Python,
   then close it.
2. Download `SpireAdvisorCompanion-Addon-<version>.zip` from the
   [Releases](https://github.com/qingshanlanshan/spire-advisor-companion/releases) page, unzip it anywhere and
   run **`Install add-on.cmd`**. It copies the add-on to `%USERPROFILE%\.spire-advisor-companion\addon` and
   adds **SpireAdvisor Companion** to the Start menu.
3. It asks whether the companion should start by itself whenever the game starts. Yes (the default): a small
   helper starts with Windows; while the game is closed it only checks every few seconds whether the game is
   running. Once the box in the game says hello, it starts the companion, which stops when the game closes,
   as with the one-folder download. No: start **SpireAdvisor Companion** from the Start menu before or while
   you play.

Until the companion runs, the box says where to get the add-on, with a button that opens the download page;
**Hide** puts it away for this game, **Don't show this again** for good. **Upgrade:** run `Install add-on.cmd`
from the new zip (close the game first). **Uninstall:** run `Uninstall add-on.cmd` in the add-on's folder,
and unsubscribe from the box on the Workshop.

Don't use both ways at once: the game loads only one **SpireAdvisor Companion**, the newer version, or the
folder in `mods` when both are the same version.

**Optional: the companion's own Python.** SpireAdvisor's Python runs the model on the processor. Run
`setup-python.cmd` in the folder (or the add-on's folder) to give the companion its own Python in
`%USERPROFILE%\.spire-advisor-companion\venv`: with an NVIDIA graphics card it runs the model on the card,
about twice as fast (a download of about 3 GB; `setup-python.cmd -Cpu` for the processor only). It also has
Tk, for the window the companion falls back to if our mod can't draw the box in the game. The companion uses
it from the next game start. Delete that folder to go back to SpireAdvisor's Python.

**From the source** (to try changes, or to make the zip): with any Python 3.10 or newer and the game
installed (the mod is compiled against the game's own files with the C# compiler that comes with Windows):

```powershell
git clone https://github.com/qingshanlanshan/spire-advisor-companion.git
cd spire-advisor-companion
py install.py
```

`install.py` builds the folder straight into the game's `mods` (close the game first); `install.py --zip
dist` makes the release zip instead, and `install.py --uninstall` takes the folder out. The game is looked
for in every Steam library, on any drive. If it isn't found, give its folder, the one with
`SlayTheSpire2.exe`; it is remembered:

```powershell
py install.py --game-dir "D:\Games\Slay the Spire 2"
```

**Updating from an earlier version** (a desktop shortcut, a `SpireAdvisorCompanionBridge` folder in the
game's mods, or a `.spire-whatif` folder): close the game and run `py install.py` once. It takes out the old
mod folder and the shortcut, renames `%USERPROFILE%\.spire-whatif` to `.spire-advisor-companion` (it is then
used as the companion's own Python), and your settings are carried over the next time the companion starts.

## Use

1. Start the game as usual. With SpireAdvisor on, the bridge mod starts the companion in the background
   and it takes over the advisor's port before SpireAdvisor's own server comes up, so the game's advice
   goes through the companion from the start. The model loads onto the GPU while the game starts.
2. To change settings, click **⚙** on the box: they open in the box, in the game (click **⚙** again to
   go back). The same settings are on the companion's page, http://127.0.0.1:47801/, while the game runs
   (**Open the companion's page in the browser** in the box's settings opens it). If the game was started first without the
   companion, the page shows "taking over from the game's own advisor server" for a moment.
3. Play as usual. The overlay appears on the right of the game (drag it wherever you like):

   | When | Panel |
   |---|---|
   | You choose your next room, or open the map | **Route plan** (opened during a fight: the plan from your last map choice, marked with its floor) |
   | You choose your next room, or open the map | (also) your run's strengths and weaknesses, readiness for the elites, HP that fights like the next rooms have cost |
   | A card reward | **Card reward**: the model's pick and reasons, each card's rank for your deck, what the deck wants, a win-chance bar per card |
   | An event | **Event**: each option, and why the model picks the one it does |
   | Upgrading a card (campfire, events) | **Upgrade a card**: the top three, what each upgrade changes, why, and a win-chance bar each |
   | A fight | **Fight**: expected HP loss at the start and now, and HP lost so far |
   | Choosing cards outside combat (remove, transform, ...) | **Card choice**: each card, and why |
   | You open your deck | **Deck check**: what the deck relies on and what the model would like |

   Nothing shows in shops and at campfires, or when an event has only one way on.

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
when they do. Other options get a line only when something real holds them back. On an upgrade screen each
of the top three cards gets its own reasons, measured the same way; a change that takes a card off the screen
(your Holograms, when a Hologram could be upgraded) is read on the cards both screens still have.

**Win-chance bars** come from the model's P(win) head. Each bar is the win chance after a choice minus the
win chance after Skip (on other screens: after changing nothing), where "after" means the map right after
leaving the room with that choice made (the card added or upgraded, the relic taken), so it leaves out
what happens in the room itself. A relic's pickup effect is added when it can be (the Cursed Pearl's 333
gold, a relic's extra max HP, the curse or card an option names, a starter swap). When it is random (Small
Capsule's relic, Sand Castle's upgrades), the bar is the average over every possible result, or a fixed
sample of 48 when there are more than 128, and says how many. When you choose upgrades (Yummy Cookie's 4,
Pomander's 1), it upgrades the cards whose upgrade alone raises the model's win chance most, and names them.
When it is another choice or comes from a pool we can't read (a choice of rare cards, random curses), the option gets no bar and says so, since the model
would otherwise judge the relic without what it gives. All bars of a panel share
one scale. Differences under about a point are noise.

**Strengths, weaknesses and readiness** are measured on the map the same way as reasons: a card group,
relic, potion or your gold taken away (a strength when that costs points; a weakness when the run would do
better without it), your HP set to full ("Missing HP"), two more cards of one kind ("Short on card draw"),
the act's boss swapped for the others ("Hard matchup"), and the elites left on the map made normal fights.
If that lowers the win chance, the deck is ready for them (it wants their relics); if it raises it, it
isn't. Each is measured alone, so the points don't add up. It takes about a second on the GPU, with the
route plan.

**Fight HP.** Every reply SpireAdvisor gives in a fight carries the model's predicted HP after the fight;
the companion reads it from the traffic, so this costs nothing. The first one is the expectation at the
start, the latest one the expectation now. A fight can't be predicted before it starts (the monsters and
your draws aren't known), so a next room that is a fight gets the average of what fights of that kind
(normal, elite, boss) have cost you in this act, or, early in the act, in the same act of your logged runs
with the same character. On recorded runs the prediction was off by about 6% of max HP on average, and too
pessimistic on bosses.

**Route plan.** There are no win chances on the map: the next room itself (the fight, the event) can't be
simulated, and it is most of the difference. The model's pick already weighs the room; the planned
routes keep HP, deck and gold as they are now.

**Card ranking.** Every Common, Uncommon and Rare card of your character is put into this reward in turn
(in place of the first offer) and scored against Skip with the same head that makes the mod's advice; a
real offer rebuilt this way scores within a fraction of a point of the original. It is the model's
preference for this deck right now, not a tier list.

**When it runs.** Panels are computed when their screen comes up, on the GPU; a panel that is turned off
is never computed. The companion has no window. Started by the game, it stops when the game closes (right
away, or 15 s after a crash). Started on its own (below), it keeps running when you close the game, and five
minutes after the game closes it releases the model from the GPU until the game comes back. **⏻** on the
page stops it; while the game runs, its advice then stops until the game is restarted.

`Start SpireAdvisor + Companion.cmd` in the folder starts it without the game and with a console window,
which is handy for seeing what it does; the game uses it when it starts.

## Settings

In the game (⚙ on the box) and on the page: language (English / 中文); each panel (route plan,
card-reward reasons, the card ranking, event reasons, card-choice reasons, deck check, fight HP) on or off;
each extra on its own (strengths and weaknesses, readiness for the elites, HP lost in fights like the next
rooms, win-chance bars; all on by default); text size;
opacity; putting the box back in its place; and how many game logs to keep. There is no switch that could
leave you without a way back: the companion always starts with the game, and the box's header (with ⚙)
stays even with every panel off. In Chinese, card, relic, potion and event names come from your installed game
(`SlayTheSpire2.pck`, read-only) and are cached until the game updates.

**Game logs.** Every screen the mod is asked about is logged, always: one compressed file per game (about
1 MB for a whole run) in `%LOCALAPPDATA%\SpireAdvisorCompanion\logs`. The newest 10 are kept ("Game logs to keep",
1–50). They stay on your computer; they help look into a problem afterwards and feed the tests.

More in `%LOCALAPPDATA%\SpireAdvisorCompanion\settings.local.json` (created when you change a setting):

| Key | Default | Meaning |
|---|---|---|
| `release_model_after_min` | `5` | release the model from the GPU this long after the game closes |
| `stop_after_idle_min` | `0` | stop when neither the game nor the page has been used this long (`0` = never) |
| `preload_model` | `true` | load the model while the game runs, before the first panel |
| `listen_port`, `upstream_port`, `web_port`, `bridge_port` | `47800`, `47810`, `47801`, `47802` | ports (the bridge mod always reports to 47802) |
| `mod_dir`, `mod_python` | auto | override the SpireAdvisor folder or the mod's Python |

The companion finds SpireAdvisor in the game's `mods` folder, and the mod's Python in
`%USERPROFILE%\.spireadvisor`.

## Limits

- Measurements of the model on made-up states, not simulations. Fights and `?` rooms are not simulated.
  Of what a relic does on pickup, gold, max HP, healing, the cards an option names, random relics,
  upgrades and cards, and upgrades you choose are added. A relic that gives a choice of cards or
  enchantments, or something random from a pool we can't read (random curses, potions), gets no bar. A random relic's rarity uses the wiki's general odds (50% Common,
  33% Uncommon, 17% Rare); the game doesn't show them. The HP a next fight will cost is the average of past fights of that
  kind, not a prediction for that fight.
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

Logs are in `%LOCALAPPDATA%\SpireAdvisorCompanion`:

- `logs\`: the game logs (see Settings)
- `companion.log`: the companion
- `modserver.log`: the mod's server
- `console.log`: start-up output
- `launch.log`: each start the game asked for, and which Python it used

Our mod writes lines starting with `[SpireAdvisorCompanion]` to the game's log
(`%APPDATA%\SlayTheSpire2\logs\godot.log`).

- **The companion doesn't start with the game.** Make sure SpireAdvisor and **SpireAdvisor Companion** are
  both on in the game's mod list, and that the folder is `<game>\mods\SpireAdvisorCompanion` (not one level
  deeper, as some unzip tools make it). The game's log shows what our mod did, and `launch.log` why a Python
  wasn't used. If SpireAdvisor's Python can't run the companion, a message says so: run `setup-python.cmd`.
- **The page works but there is no box in the game.** The game's log says why our mod couldn't draw it
  (lines starting with `[SpireAdvisorCompanion]`); the companion then draws it as a window instead, which
  needs a Python with Tk (`setup-python.cmd`). Also check that the panel is on in the settings. The page's
  "On screen now" shows what the box would draw.
- **"Port 47800 is used by another program".** Something other than the mod's own server holds the port.
  Close it, then start the game again.
- **Nothing opens.** Check `launch.log` and `console.log`. Ports 47800, 47801, 47802 and 47810 must be
  free (or change them in the settings).
- **A panel shows an error.** Check `companion.log`. After a SpireAdvisor update, see Limits.

## Development

- `companion/`: relay, mod-server launcher, recorder, bridge listener (`bridge.py`), which panel to show
  and its background work (`auto.py`), what the box shows (`overlay.py`, which also draws the fallback
  window) and sending it to our mod (`gamebox.py`), settings page and API, start-up and stop rules.
- `whatif/`: editing the mod's frames, map routes, reasons, the card ranking (`wants.py`) and the deck
  check (`concepts.py`; new cards are built the way the game encodes them, and the tests check this
  against every recorded card).
- `bridge/`: our mod (`SpireAdvisorCompanion.cs`; `Box.cs` draws the box in the game; `MiniJson.cs`;
  `Notice.cs`, the Workshop build's note about the add-on; the manifest) and `build.py`, which compiles it
  against your installed game, in two builds: for the GitHub folder, and with `--box` for the Workshop
  (`BOX` defined: it leaves out everything that starts the companion). `build.scan` checks a dll for what Mega
  Crit's review turns down.
- `launch.py`: what our mod runs when the game starts: it picks the Python (the companion's own, else
  SpireAdvisor's, each checked to import PyTorch and numpy) and starts the companion. With `--watch` it is the
  add-on's helper, which does that for the Workshop's box. Standard library only.
- `addon.py`, `Install add-on.cmd`, `Uninstall add-on.cmd`: the add-on's installer (its folder, the start
  with Windows, the Start menu entry).
- `install.py`: builds the drop-in folder into the game's mods, the two release zips (`--zip dist`: the
  folder, and the add-on), or the Steam Workshop upload folder (below).
- `workshop/`: the Workshop page: `workshop.template.json`, the English and Chinese descriptions (Steam's
  BBCode), `changenote.txt` for the next upload, and `images/cover.png`.
- `setup-python.cmd`/`.ps1`, `uninstall.cmd`: shipped in the folder for players.
- `tools/make_icon.py`: draws `companion/icon.ico`; `tools/make_workshop_cover.py` draws the Workshop
  picture (needs Pillow).

Run from the checkout with a console: `python -B -m companion` (`--no-browser`, `--no-overlay`,
`--record`, `--listen/--upstream/--web/--bridge <port>`, `--stop-after-idle <minutes>`), with a Python that
has PyTorch and numpy. Edits to `whatif/` take effect on the next screen without a restart. The game runs the
copy in its mods folder, so run `install.py` after changes (with the game closed).

**Steam Workshop:** `python install.py --workshop workshop\upload` puts together the folder Mega Crit's
[uploader](https://github.com/megacrit/sts2-mod-uploader) takes:
- `content`: the box only: the Workshop build of our mod, its manifest (which says it needs the add-on) and
  the licence. No Python: Mega Crit's review takes only C# and GDScript, and no starting of programs.
- `workshop.json`: from the template, both descriptions and the change note. It lists no required items:
  SpireAdvisor comes from its GitHub releases. It is private until you change that on Steam.
- `image.png`: the cover.

With Steam running, `ModUploader.exe upload -w workshop\upload`, then `ModUploader.exe status -w
workshop\upload` to see whether it passed Mega Crit's review. Keep the `mod_id.txt` and
`uploaded_content.txt` the uploader writes into the folder: later uploads and status checks need them. New
Workshop items must meet [Mega Crit's rules](https://megacrit.com/sts2-mod-rules/). The first upload, the
whole folder with the Python companion, was turned down under rule 2 (no starting of programs); that is why
the Workshop item is the box only, like other Workshop mods that work with a program on the same PC
(Modelib, Spire Link).

Tests run on recorded screens: the newest game logs, and recordings made with `--record` (all traffic,
uncompressed, in `%LOCALAPPDATA%\SpireAdvisorCompanion\recordings`, kept on your computer because they hold
your game states). Screens not recorded yet are skipped. They need PyTorch, numpy and pytest
(`requirements.txt`):

```powershell
& "$HOME\.spire-advisor-companion\venv\Scripts\python.exe" -B -m pytest -q -p no:cacheprovider tests
& "$HOME\.spire-advisor-companion\venv\Scripts\python.exe" -B -m whatif.inspect "$env:LOCALAPPDATA\SpireAdvisorCompanion\logs\<file>.sarec.gz"   # list decisions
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

- **路线规划**：打开地图时，显示本幕地图、模型到 Boss 的计划路线、先走其他节点时的路线（途经的精英、休息、商店、问号数量），以及模型为什么这样走（例如“你有 233 金币可以花”）。下一步能去的房间在地图上从左到右编号 1、2、3，下面各行用同样的编号（“房间 2 · 精英”）。下方还有这局的**三大优势和三大弱点**（以胜率 % 计，如“暴涨+ +6.5”“缺过牌 −2.5”“生命不满（41/75）”）、是否**准备好面对本幕的精英**，以及下一个房间是战斗时，本幕这类战斗平均让你损失了多少生命（“本幕到目前为止的精英：平均损失 15 点生命（3 场），模型预计 18”）。
- **卡牌奖励**：用文字说明模型为什么选这张而不是其他的：“你的牌组缺能量牌，这张正好补上”“和你的化废为宝配合”“你的生命值偏低（41/75）”“适合对付本幕首领”“有助于应对地图上剩下的精英”，今后该往哪个方向构筑（“牌组里小刀牌越多，它越强”），以及其他选项为什么输（“带来充能球牌，而这副牌现在最不想要这个”）。另外还有每张牌在你角色所有可能出现的卡牌中对这副牌的排名，以及这副牌最想要和最不想要的牌的种类。
- **事件**：模型为什么选这个选项（生命、金币、某张牌或遗物、首领）。
- **事件**中古神（Ancient）的遗物选项按遗物名显示（如“欧洛巴斯之触（破损核心 → 注能核心）”“血染玫瑰 + 执迷”），不再是三个“遗物选项”。
- **升级卡牌**：列出最值得升级的三张牌，每张说明升级改变了什么（“升级后：格挡 3 → 5，去掉消耗”）和模型为什么想升级它（“和你的化废为宝配合”“你的牌组格挡牌不多，所以强化这张更有用”），以及首选是明显领先还是不相上下。
- **其他选择卡牌**（战斗外的删除、变化、选牌……）：同样说明每张牌的理由。
- **胜率条**：在卡牌奖励、升级、删牌和古神遗物上，每个选择一根条：相对于跳过（或不做改变）它让模型估计的胜率变化多少，增加为绿色向右，减少为红色向左，并标出数值（“+2.1%”）。不显示胜率本身：SpireAdvisor 已经显示了。遗物的拾取效果能构造时会加上（诅咒珍珠的 333 金币、增加的最大生命、选项写明的诅咒或卡牌、初始遗物的替换）；拾取效果是随机的时（小型扭蛋的随机遗物、沙堡的随机升级），条形是所有可能结果的平均（超过 128 种时取固定的 48 种样本），并注明种数；要自己选升级时（美味饼干的 4 张、橙型香盒的 1 张），升级单独升级后让模型胜率涨得最多的牌，并写出是哪几张；随机遗物的稀有度按维基的一般概率（普通 50%、罕见 33%、稀有 17%）。拾取效果是其他选择或来自无法读取的池时（从几张稀有牌中选一张、随机诅咒），这个选项不显示条形并注明原因。不到约 1% 可视为噪声。
- **战斗**：模型预计整场战斗会损失多少生命（开战时的预计和现在根据战况的预计），以及到目前为止实际损失了多少。战斗结束后，卡牌奖励和地图上会显示上一场战斗的实际损失和预计损失。战斗前无法预测（怪物和抽牌未知），所以下一个房间的数字是本幕这类战斗（普通、精英、首领）的平均值；本幕还没有时，用你记录的同角色对局中同一幕的平均值。
- **理由怎么来的**：每条理由都是测出来的：在当前画面的副本里只改一样东西（你的一组牌或遗物、药水、生命、金币、多两张某类牌、换成本幕其他首领、把剩下的精英换成普通怪），再让模型判断一次。只有明显改变选择的才会写出来；卡牌奖励中还必须改变这张牌相对跳过的评分，并且比其他奖励牌更受影响。初始牌和初始遗物（打击、防御……）、它们的升级版以及只在拾取时生效的遗物不会被列为理由。浮层里不显示选择概率和胜率：SpireAdvisor 已经显示了。
- **牌组检查**：打开牌组时，显示这副牌依赖什么、模型还想加入或删掉什么，每一项都是改动牌组后让模型重新打分得到的。
- **游戏内设置**：点浮层上的 **⚙**，设置直接显示在浮层里：语言、每个面板的开关（关闭的面板不会计算）、每项附加内容各自的开关（优势和弱点、是否准备好面对精英、下一个房间这类战斗的生命损失、战斗中的生命损失、胜率条；默认都打开）、文字大小、不透明度、把浮层放回原位、保留的游戏日志数。浮层可以**拖动**到任意位置并会记住（双击顶部回到原位）。面板比浮层高时，把鼠标放在浮层上**用滚轮滚动**（顶部保持不动，右侧细条显示位置）；浮层上的点击、拖动和滚轮不会传给游戏。浮层顶部始终显示伴侣程序的名称、版本和状态（SpireAdvisor 版本、模型是否在加载或已在 GPU 上、出现的问题），即使没有面板也会显示；点 **⚙** 打开设置，再点一次 **⚙** 返回。浮层由我们的模组用游戏自己的界面工具（Godot）画在游戏里，和 SpireAdvisor 画它的面板一样；模组画不了时（游戏日志里会写明原因），伴侣程序改用自己的窗口画同样的浮层（需要带 Tk 的 Python，见下文）。
- **游戏日志**：始终记录模组被询问的每个画面，每局一个压缩文件（整局约 1 MB），保存在 `%LOCALAPPDATA%\SpireAdvisorCompanion\logs`，默认保留最新 10 个（可设 1–50）。只保存在本机。
- **一个文件夹**：所有东西都在游戏 `mods` 里的 `SpireAdvisorCompanion` 文件夹中：伴侣程序的代码和我们自己的小模组 **SpireAdvisor Companion**（不改动 SpireAdvisor，不影响游戏玩法）。这个模组像 SpireAdvisor 启动自己的服务器那样，**随游戏在后台启动伴侣程序**（游戏关闭时伴侣程序也会停止），使用 SpireAdvisor 自己的 Python（只读，不往里装任何东西），并把“哪些界面打开着”发给本机的伴侣程序。它只在 SpireAdvisor 加载时工作：清单里声明依赖 SpireAdvisor，没有 SpireAdvisor 时游戏不会加载它。
- **网页**：游戏运行时打开 http://127.0.0.1:47801/（浮层设置里的“在浏览器中打开伴侣程序页面”也能打开），可以看到同样的设置和当前面板。伴侣程序不会打开游戏。
- 不修改 SpireAdvisor 模组和它的模型，游戏内建议完全不变。这些理由是对模型的测量，不是已被证明的策略。

需要 SpireAdvisor 1.9.0（游戏 v0.115.0），1.7.4 也可以：从[它的 GitHub 发布页面](https://github.com/YuuLuo/spire-advisor/releases)下载 zip，打开其中的 `mod` 文件夹，把里面的 `SpireAdvisor` 文件夹复制到游戏的 `mods` 文件夹（得到 `<游戏>\mods\SpireAdvisor\`）；再下载所玩角色的[模型文件](https://github.com/YuuLuo/spirenet/releases)（`.pt`），放进 SpireAdvisor 面板上“打开模型目录”打开的文件夹。

伴侣程序有两种安装方式，选一种：

**Steam 创意工坊的浮层 + GitHub 的附加程序**：创意工坊不允许模组启动其他程序，所以浮层和填充浮层的伴侣程序分开提供。先按上面的说明装好 SpireAdvisor，订阅创意工坊的 **SpireAdvisor Companion**，启动一次游戏让 SpireAdvisor 装好 Python；然后从 [Releases](https://github.com/qingshanlanshan/spire-advisor-companion/releases) 下载 `SpireAdvisorCompanion-Addon-<版本>.zip`，解压到任意位置，运行 **`Install add-on.cmd`**（复制到 `%USERPROFILE%\.spire-advisor-companion\addon`，并在开始菜单添加 **SpireAdvisor Companion**）。询问是否随游戏自动启动时选“是”：一个小助手随 Windows 启动，游戏关闭时只是每隔几秒看一下游戏是否在运行；游戏里的浮层打招呼后，它启动伴侣程序，游戏关闭时伴侣程序也会退出。选“否”的话，玩之前从开始菜单启动。伴侣程序运行之前，浮层会提示去哪里下载附加程序（“隐藏”只在本次游戏隐藏，“不再显示”永久关闭）。升级：关闭游戏，从新的 zip 运行 `Install add-on.cmd`。卸载：运行附加程序文件夹里的 `Uninstall add-on.cmd`，并在创意工坊取消订阅。两种方式不要同时用：游戏只会加载一个 SpireAdvisor Companion（版本较新的那个；版本相同时用 `mods` 里的文件夹）。

**GitHub 一次下载**：从 [Releases](https://github.com/qingshanlanshan/spire-advisor-companion/releases) 下载 `SpireAdvisorCompanion-<版本>.zip`，解压到游戏的 `mods` 文件夹（和 `SpireAdvisor` 并列，得到 `<游戏>\mods\SpireAdvisorCompanion\`），然后正常启动游戏，伴侣程序会自动启动。**升级**：关闭游戏，删除文件夹，解压新版本（设置保存在 `%LOCALAPPDATA%\SpireAdvisorCompanion`，不会丢失）。**卸载**：关闭游戏后删除文件夹，或运行其中的 `uninstall.cmd`（可同时删除设置和日志）。

可选：SpireAdvisor 的 Python 只用处理器运行模型。运行文件夹里的 `setup-python.cmd` 可以给伴侣程序装一个自己的 Python（需要 python.org 的 Python 3.10+）：有 NVIDIA 显卡时用显卡运行模型，大约快一倍（约 3 GB 下载）；它还带 Tk，模组画不了浮层时可以用窗口代替。删除 `%USERPROFILE%\.spire-advisor-companion` 即可回到 SpireAdvisor 的 Python。设置页可切换为中文，卡牌等名称使用游戏官方译名。
