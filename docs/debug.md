# Debug in RayLink co-op

[Русский](debug.ru.md)

Debug works like `sv_cheats 1` in CS: the server (the host) turns it on, and then every player gets the debug menu. The server carries out every action from the menu, so the world stays the same for everyone.

**You need a build with debug:** build 41.4 or newer (Stable), or Dev 41.1 or newer. The whole group must be on the same build.

## How to turn it on

Only the host (or a dedicated server's window) can turn debug on. Other players cannot.

| Way | What to do |
|---|---|
| Launcher checkbox | Settings → "Debug when hosting" (launcher 0.3.23 or newer). When you host through a lobby, the game starts with debug on. |
| Launch key | Start the host's game with the `-dbg` key. |
| Host console | Open the console (`~`) and type `coop_debug on`. To turn it off: `coop_debug off`. To see the state: `coop_debug`. |
| Dedicated server | Type `coop_debug on` in the server window. |
| F7 window of the host | The host's debug window has an On / Off button in its header — the same command. |

If the host hosts with the in-game button without a lobby, the launcher does not add the key — use `coop_debug on`.

Turning debug on marks the world's save as made with debug, as in plain Anomaly.

## The F7 menu

Press **F7** in a co-op game. A glass panel opens for every player, the host included, to the right of the crosshair: the game,
the crosshair and the target stay in sight, the mouse cursor is free, and you can keep walking (a setting).

- **Move** it by the title bar, **resize** it by any edge or the corner (least 640 x 420); everything inside lays itself out
  again, on 4:3, 16:10, 16:9 and 21:9. It never leaves the screen.
- **View** (top right): opacity 60-100 %, blur under the panel (light / medium / strong; on DX9 R2, DX10 and DX11 renderers,
  the static-light renderer shows tinted glass only), density (compact / normal / large), walking while the window is open,
  questions before destructive actions, reset place and size. Kept on this computer only (`axr_options.ltx`, section
  `[coop_debug_ui]`), together with the last page, filters and favourites.
- **Debug off** - only "Overview" and "Help": you can look, you cannot change anything.
- **Debug on** - all pages open. The host (or the dedicated server's owner) has the On / Off button in the title bar.

| Page | What is there |
|---|---|
| Overview | Cards: the target under your crosshair (name, id, faction, rank, attitude to you, squad, smart terrain) and its items; your position (level, coordinates, vertices) and "record"; the nearest object; players (nick, level, up or down, ping); time, time speed, weather, emission and psi-storm. Buttons "Can it see me?" and "Server info". |
| Items | Every spawnable item, already listed with its inventory icon: All, Starred, Weapons, Ammo, Outfits, Artefacts, Meds & food, Addons, Other. Search by name or section (several words, Russian too), sort A-Z or by section. Pick a line, then count (1 / 2 / 5 / 10 / 20), where (inventory / crosshair / near me), Spawn. |
| NPC | Stalker squads, mutant squads, stalkers, mutants, anomalies, objects; spawned at the crosshair or near you. |
| Levels | Every level by its name; "Go to the level" (the server's rules of moving decide, story levels together). |
| Favourites | What you starred in Items, NPC and Levels ("Favourite" in the details pane). |
| Target | For the object under the crosshair: kill, wound, refresh a trader's goods, delete, clear the inventory; attitude to you; goodwill to you or to its squad; its squad's faction (picked from the list); make its squad your companions. |
| Me | God mode, unlimited ammo, invisible to AI, no hunger, thirst or sleep, no weapon-part wear; money +10k / +100k / +1M; teleport to the crosshair point or to any player; basic kit, test squad. |
| World | +1 / 3 / 6 / 12 hours, set the hour, time speed x1-x50, 6 weather presets, emission and psi-storm, respawns on/off, delete common squads, open routes, articles and notes, give or take an info portion. |
| Help | What every page offers, the window and the console syntax. |

At the bottom is the feed of the server's answers with the time: green done, amber waiting, red refused; the newest refusal is
shown in full with the server's reason. Dangerous actions (delete, clear inventory, delete squads, info portions) ask first
(unless you turned that off in View).

## The details pane and your character

If you can only inspect the world, the host can enter `coop_debug on` in the console. This enables actions for **everyone in the session**. Enter `coop_debug off` after testing. Use matching engine and script versions on all machines, including the server.

### Items

1. Choose an item and select **Inventory**. **Add-ons** appears when the active game configuration offers compatible options.
2. Expand the pane and search by name or section. Click the button with the count below the search field to cycle through categories. Use the wheel over the pane to scroll its list.
3. Click a row to select it. A `+` marks a selected option. Click again to remove it. Each category allows one choice. The list updates to show compatible options.
4. Click **Give with add-ons**. The quantity set in the main pane applies, up to 20 per request. Check the server feed and your inventory.

**Back** or Esc collapses the pane and retains the selection for this item. **Reset** clears all choices. Changing items or destinations clears the configuration. Ordinary spawning near you or at the crosshair still works.

### Levels

Select a map and click **Destination**. Wait for the server to return the list. Search by label, type, internal name or coordinates. Choose a spot and click **Travel to point**. Available points depend on the map and game data. For ordinary travel, click **Reset** and **Go to the level**.

On the current map only your character moves. The session's usual travel rules apply between maps. For group travel the host starts the trip and the others confirm as usual. Wait for arrival. If the ground is unsafe or the spot is occupied, choose another point.

### Me

Click **Character** to scroll to the personal controls. Choose a faction and click **Join selected faction** to join. You can also adjust the selected faction's goodwill towards you without joining.

Reputation, rank and goodwill have separate numeric fields. Use −100 and +100 or enter an integer and click **Set value**. Clicking a rank or reputation band immediately sets a value in that band. Thresholds come from the current game. Scroll down for controls that do not fit in the window.

## Who gets what

| Action | Runs on | Affects |
|---|---|---|
| Time, weather, emission, psi-storm, respawns, routes, articles, info portions, deleting squads | the server | the whole world, every player |
| Money, items to the inventory, basic kit, teleport, level change | the server | only the player who asked |
| God mode, unlimited ammo, invisible to AI | the server | only the player who turned it on |
| No hunger, thirst or sleep; no weapon-part wear | the server keeps the switch, the player's own game applies it | only the player who turned it on |
| Spawning items, NPCs, monsters, anomalies, a test squad | the server, at the point the player chose | everyone sees them |
| Target actions (kill, delete, relations, …) | the server or the target's map server | everyone |

Every change to the world is announced in the chat: who did what.

## Server console

On the host and on a dedicated server:

```
coop_dbg <command> [@player] [key=value ...]
coop_dbg help
coop_dbg help <command>
```

`@player` is a nick (`@Bob`) or a number (`@2`). Without `@player` the command applies to the operator. Every command except `help` needs debug on.

Examples:

```
coop_dbg spawn_item @Bob sec=wpn_ak74 n=1 at=inv
coop_dbg spawn_object @Bob sec=<NPC or monster section> at=near
coop_dbg money @Bob a=50000
coop_dbg god @Bob on=1
coop_dbg tp_to_player @Bob p=@Alice
coop_dbg time_add h=6
coop_dbg time_to h=12 m=0
coop_dbg weather w=<weather>
coop_dbg surge on=1
```

| Command | Arguments | What it does |
|---|---|---|
| `time_add` | `d= h= m=` | move the clock forward |
| `time_to` | `h= [m=]` | forward to that hour |
| `time_factor` | `f=` | game time speed |
| `weather` | `w=` | weather |
| `surge`, `psi` | `on=1/0` | emission, psi-storm |
| `respawns` | `on=1/0` | smart terrain respawns |
| `unlock_routes` | — | open every route |
| `unlock_ency` | `what=articles/notes` | open articles or notes |
| `release_common_squads` | — | delete the common squads |
| `info` | `k=give/take i=` | give or take a world info portion |
| `god`, `ammo`, `invis` | `on=1/0` | god mode, unlimited ammo, invisible to AI |
| `no_needs`, `no_part_wear` | `on=1/0` | no hunger, thirst or sleep; your shots do not wear the parts of your weapon |
| `money` | `a=` | money (up to ±1,000,000 at once) |
| `basic_kit` | — | the 15 basic items |
| `tp` | `x= y= z=` | teleport on your level |
| `tp_to_player` | `p=` | teleport to a player |
| `level` | `name=` | change level |
| `spawn_item` | `sec= [n=1..20] [at=inv/point/near]` | items |
| `spawn_object` | `sec= [at=point/near/smart] [sm=]` | NPC, squad, vehicle, anomaly |
| `test_squad` | `[n=3]` | a squad of your faction at the nearest smart terrain |
| `kill`, `wound`, `release`, `inv_clear`, `trade_refresh`, `companion` | `t=<id>` | object actions |
| `relation` | `t= [t2=] r=friend/neutral/enemy` | relation |
| `goodwill`, `squad_goodwill` | `t= [t2=] g=-5000..5000` | goodwill |
| `faction` | `t= c=` | a squad's faction |
| `obj_info`, `can_see` | `t=` | what the server knows; whether an NPC sees the player |
| `lua` | `<code>` | run Lua on the server (server console only) |

## If it does not work

| Answer | Meaning |
|---|---|
| `debug is off` | Debug is off on the server — the host types `coop_debug on`. |
| `rate limited` | Too often. Wait a second. |
| `too_far` | The spawn point is more than 200 m from you. |
| `other_level` | The target is on another map. |
| `no_player` | No player with that nick or number. |
| `not in the world` | You have not entered the world yet. |

In single player F7 opens the usual Anomaly debug menu, as before.

## Diagnose a dedicated world that stalls during startup

From the repository root, set `$Stand` to an idle DX11 test copy with `fsgame_server.ltx`.
The probe removes the previous server log, starts a hidden host with debug enabled and requests a save on exit.
Use a disposable world.

To inspect what Lua sees when the engine reports a missing actor, run this in PowerShell.

```powershell
.\tools\ded_probe.ps1 -GameDir $Stand -World new -WaitFor 'g_actor is null' -Lua 'printf("PROBE actor=%s", type(db and db.actor))'
```

Check that `waited for 'g_actor is null'` reports `True`, then find the `PROBE actor=` result in the log.
If the wait times out, the script still sends the command to a running host. In that case the result
describes the state at timeout. Use `-World last` to reproduce a problem loading a test save.

## Measure the frame rate and the cost of scripts

These tools work in any game: single player, Coop and Server, on the process where you type the command. They are off until you turn them on.

| Command | What it does |
|---|---|
| `perf_overlay 1` | One line in a corner: frames per second, mean frame time and "1% low" (the frame rate of the slowest 1 % of frames), over the last 5 seconds. `perf_overlay 2` adds the 99th percentile, the slowest frame, the count of spikes (frames at least twice the median), the game's memory and the GPU: the frame's GPU time, video memory in use and the budget, and the four slowest render passes (DX11: the passes' own markers; DX12: the renderer's pass list). `perf_overlay 0` turns it off. |
| `perf_overlay_pos 0..3` | The corner: 0 top left (the default), 1 top right, 2 bottom left, 3 bottom right. |
| `coop_lua_profile start [ms]` | Samples the running Lua function every 1..100 ms (1 by default). `coop_lua_profile print [rows]` writes the heaviest script files and functions to the log, each script file with where the game's file system took it from (`archive <file>` or `folder <path>`), `stop` stops sampling, `clear` forgets the counts. |
| `frame_pacing_smooth 1` | Frame pacing smoothing: a frame that is ready early waits until the interval most recent frames need has passed, so short and long frames stop alternating. It costs a little average frame rate and never holds the game below 20 frames a second. Off (0) by default. |

A second or more without a drawn frame (a load, a minimised window) starts the overlay's window anew; the log tells such stretches separately.

**Local console port.** Start the game with `-console_port` (port 47390) or `-console_port <port>` (1024–65535), and a tool on the same PC can connect to `127.0.0.1:<port>` over TCP and send console lines, one per line. The game runs them at the next frame as typed lines and writes each to the log as `~ console port: <line>`. The first line of every connection must be the port's token: it is made anew at every start and written to `<log file without .log>.console_port_token` beside the game's log (the log says `* console port token in <file>`, never the token itself); the file is deleted when the game closes. Without the token, or on anything that looks like HTTP (`GET `, `POST `, `Host:` and the like), the game answers `! closed: ...` and drops the connection; a connection that sends no token within 5 s gets `! closed: no token` and is dropped, freeing the port. Read the file and send its contents as the first line; the game answers `ok`. Every line after it gets an answer: `ok` when it is queued, `! refused: ...` when it is too long (over 1024 bytes), has a control byte or the queue is full. The port listens only on 127.0.0.1; there is no setting that opens it to the network. Without the key nothing listens.

**Hangs.** If the main thread finishes no frame for `hang_watchdog_sec` seconds (60 by default, 0 turns it off), the game writes `<program>_hang_<date-time>.mdmp` and `<program>_hang_<date-time>.stack.txt` into the logs folder, logs `! [hang] ...` (before the dump is written), then a second line with the dump's name, and closes. Long blocking work does not count for up to two minutes from its start: loading a level or a save (each load stage starts the two minutes again), writing a save, tearing a level down, a level change, the world that a joining player receives being saved or written, the first check of the game files, a window switch. A restart of the video device (`vid_restart`), dragging the window, a menu of the window, a message box, a debugger and a crash in progress do not count; a paused game and a minimised window keep their frames. A frozen process (a debugger, a suspend, a paused virtual machine) or a PC that slept or hibernated does not count either: the watchdog sees that its own clock stood and starts counting again. Every process has it: client, host, world server and map servers.

**Crash stack report.** A crash also writes `<program>_crash_<date-time>.stack.txt` next to the crash dump: the frames of the crashed thread as `module+offset`, with the function and source line when the program's `.pdb` files lie next to it. Module paths are cut to file names. Send it with the dump and the log.

**PresentMon captures.** `python -I tools/presentmon_summary.py summary capture.csv [--app xrEngine.exe]` summarises a capture with the same definitions as the overlay; `compare before.csv after.csv` compares two.
