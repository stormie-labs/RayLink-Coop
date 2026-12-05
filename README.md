<<<<<<< Updated upstream
<p align="right"><strong>English</strong> &nbsp; / &nbsp; <a href="README.ru.md">Русский</a></p>

<p align="center"><img src="https://raw.githubusercontent.com/stormie-labs/RayLink-Launcher/main/assets/raylink-intro.webp" width="880" alt="The RayLink mark assembles from four nodes, then the G.A.M.M.A. page of RayLink Launcher opens."></p>

<h1 align="center">RayLink Co-op</h1>

<p align="center">Co-op for <b>S.T.A.L.K.E.R. Anomaly 1.5.3</b> and <b>G.A.M.M.A.</b> on the RayLink Engine: the whole Zone, its story and its tasks, together.</p>

<p align="center">
  <a href="https://github.com/stormie-labs/RayLink-Launcher"><b>Download and install RayLink Launcher</b></a>
  &nbsp;·&nbsp; <a href="https://discord.gg/QuYN4CtJTz"><b>Discord</b></a>
</p>

<p align="center">
  <a href="https://github.com/stormie-labs/RayLink-Coop/releases/latest"><img src="https://img.shields.io/github/v/release/stormie-labs/RayLink-Coop?label=Stable&color=c8862a" alt="Latest stable build"></a>
  <a href="https://discord.gg/QuYN4CtJTz"><img src="https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white" alt="Discord"></a>
</p>

<p align="center">Windows 10 / 11 · x64 · English / Русский · Beta</p>

## Play the Zone together

<table>
  <tr>
    <td width="50%"><img src="https://raw.githubusercontent.com/stormie-labs/RayLink-Launcher/main/assets/anomaly-en.webp" alt="The Anomaly page of RayLink Launcher with the Play button and the changes of the current co-op build."></td>
    <td width="50%"><img src="https://raw.githubusercontent.com/stormie-labs/RayLink-Launcher/main/assets/gamma-en.webp" alt="The G.A.M.M.A. page of RayLink Launcher with the build's changes, the Play button, enabled mods and saves."></td>
  </tr>
</table>

- **One world for the group.** The host runs the world; friends join it with their own characters, money and inventories. The story, tasks, stashes and the A-Life of the Zone are shared.
- **Separate maps.** If the host turns it on, players can be on different levels at the same time: the host on Cordon, a friend on Garbage. Important story transitions can still be made together.
- **Wounds, camps and rescue.** A downed player can be picked up by a teammate. Death sends you back to your camp, ends the character in hardcore, or rolls the group back to the last save — the host chooses.
- **Group life.** Fast travel as a group, a shared sleep, votes on skipping time, task rewards split the way the host set, money and items passed between players.
- **Vanilla Anomaly or G.A.M.M.A.** The launcher prepares the game folder from your own installs; the host and the group play on the same files.

## Installation and updates

The launcher installs and updates RayLink for Anomaly and G.A.M.M.A. Get `RayLinkSetup.exe` and the installation guide from the [RayLink Launcher page](https://github.com/stormie-labs/RayLink-Launcher).

This repository contains the co-op scripts, configs, UI, and compatibility patches. Its release archives supply the builds used by the launcher. Choose **Stable** or **Dev** in the launcher's settings. Everyone in a session needs the same build.

## Building the kenzu fork

The companion engine checkout is `../RayLink-Engine-kenzu`; this local workspace links it as `engine/` for the
existing tools. Build its DX12 executable with `src/build_kenzu.ps1`, then run this from the co-op repository:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools/package_kenzu.ps1
```

Python 3.12+ is required (`.venv`, a managed uv Python, or `-Python <path>`). The wrapper invokes the existing
`tools/package.ps1` with its checks and FOMOD/parts layout intact. It writes the local candidate
`releases/anomaly-coop-0.73.0-dev-kenzu.zip` and the matching engine asset to
`../RayLink-Engine-kenzu/_build/release/AnomalyCoopDX11AVX.exe`. The template executable name is retained for the
official launcher; its contents are the DX12 build. Hashes are recorded beside the co-op archive. The two components
use protocol 38 and must be tested and installed together before publishing a release.

## Guides

| | |
|---|---|
| **[Game settings](docs/game-settings.md)** | what every setting of a co-op game does, its values and default |
| **[Debug](docs/debug.md)** | turning debug on as the host (`coop_debug on`), the F7 menu, the server console |

## Help

Questions, bugs and finding a group — in **[Discord](https://discord.gg/QuYN4CtJTz)**. A crash report goes out by itself from the launcher; a problem can also be sent with its **Report a problem** button.
=======
<p align="right"><strong>English</strong> &nbsp; / &nbsp; <a href="README.ru.md">Русский</a></p>

<p align="center"><img src="https://raw.githubusercontent.com/stormie-labs/RayLink-Launcher/main/assets/raylink-intro.webp" width="880" alt="The RayLink mark assembles from four nodes, then the G.A.M.M.A. page of RayLink Launcher opens."></p>

<h1 align="center">RayLink Co-op</h1>

<p align="center">Co-op for <b>S.T.A.L.K.E.R. Anomaly 1.5.3</b> and <b>G.A.M.M.A.</b> on the RayLink Engine: the whole Zone, its story and its tasks, together.</p>

<p align="center">
  <a href="https://github.com/stormie-labs/RayLink-Launcher"><b>Download and install RayLink Launcher</b></a>
  &nbsp;·&nbsp; <a href="https://discord.gg/QuYN4CtJTz"><b>Discord</b></a>
</p>

<p align="center">
  <a href="https://github.com/stormie-labs/RayLink-Coop/releases/latest"><img src="https://img.shields.io/github/v/release/stormie-labs/RayLink-Coop?label=Stable&color=c8862a" alt="Latest stable build"></a>
  <a href="https://discord.gg/QuYN4CtJTz"><img src="https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white" alt="Discord"></a>
</p>

<p align="center">Windows 10 / 11 · x64 · English / Русский · Beta</p>

## Play the Zone together

<table>
  <tr>
    <td width="50%"><img src="https://raw.githubusercontent.com/stormie-labs/RayLink-Launcher/main/assets/anomaly-en.webp" alt="The Anomaly page of RayLink Launcher with the Play button and the changes of the current co-op build."></td>
    <td width="50%"><img src="https://raw.githubusercontent.com/stormie-labs/RayLink-Launcher/main/assets/gamma-en.webp" alt="The G.A.M.M.A. page of RayLink Launcher with the build's changes, the Play button, enabled mods and saves."></td>
  </tr>
</table>

- **One world for the group.** The host runs the world; friends join it with their own characters, money and inventories. The story, tasks, stashes and the A-Life of the Zone are shared.
- **Separate maps.** If the host turns it on, players can be on different levels at the same time: the host on Cordon, a friend on Garbage. Important story transitions can still be made together.
- **Wounds, camps and rescue.** A downed player can be picked up by a teammate. Death sends you back to your camp, ends the character in hardcore, or rolls the group back to the last save — the host chooses.
- **Group life.** Fast travel as a group, a shared sleep, votes on skipping time, task rewards split the way the host set, money and items passed between players.
- **Vanilla Anomaly or G.A.M.M.A.** The launcher prepares the game folder from your own installs; the host and the group play on the same files.

## Installation and updates

The launcher installs and updates RayLink for Anomaly and G.A.M.M.A. Get `RayLinkSetup.exe` and the installation guide from the [RayLink Launcher page](https://github.com/stormie-labs/RayLink-Launcher).

This repository contains the co-op scripts, configs, UI, and compatibility patches. Its release archives supply the builds used by the launcher. Choose **Stable** or **Dev** in the launcher's settings. Everyone in a session needs the same build.

## Building the kenzu fork

The companion engine checkout is `../RayLink-Engine-kenzu`; this local workspace links it as `engine/` for the
existing tools. Build its DX12 executable with `src/build_kenzu.ps1`, then run this from the co-op repository:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools/package_kenzu.ps1
```

Python 3.12+ is required (`.venv`, a managed uv Python, or `-Python <path>`). The wrapper invokes the existing
`tools/package.ps1` with its checks and FOMOD/parts layout intact. It writes the local candidate
`releases/anomaly-coop-0.73.0-dev-kenzu.zip` and the matching engine asset to
`../RayLink-Engine-kenzu/_build/release/AnomalyCoopDX11AVX.exe`. The template executable name is retained for the
official launcher; its contents are the DX12 build. Hashes are recorded beside the co-op archive. The two components
use protocol 38 and must be tested and installed together before publishing a release.

## Guides

| | |
|---|---|
| **[Game settings](docs/game-settings.md)** | what every setting of a co-op game does, its values and default |
| **[Debug](docs/debug.md)** | turning debug on as the host (`coop_debug on`), the F7 menu, the server console |

## Help

Questions, bugs and finding a group — in **[Discord](https://discord.gg/QuYN4CtJTz)**. A crash report goes out by itself from the launcher; a problem can also be sent with its **Report a problem** button.
>>>>>>> Stashed changes
