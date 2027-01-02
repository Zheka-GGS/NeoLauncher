# NeoLauncher

[![Validate and Build NeoLauncher](https://github.com/Zheka-GGS/NeoLauncher/actions/workflows/build.yml/badge.svg)](https://github.com/Zheka-GGS/NeoLauncher/actions/workflows/build.yml)

NeoLauncher is a Minecraft launcher with a modern dark interface inspired by popular mod catalog websites (Modrinth, Tracker) and modern launchers. It works without a license account (offline profile) and supports mods, modpacks, skins and automatic Java installation.

## Interface

A square dark interface with neon cyan, magenta and lime accents (no rounded corners). Pages are in the top navigation:

- **Library** — instances as tiles; the side panel has Play/Stop, mod management, folder, copy, rename, delete.
- **Browse** — one Modrinth/CurseForge catalog for mods, modpacks, resource packs and shaders, with details, gallery and install target.
- **Account** — offline username and skin.
- **Settings** — game, Java, launcher, updates and storage.
- **Achievements** and **Log**.

## Features

- Minecraft installation: Vanilla, Fabric, Forge, NeoForge, Quilt, with a choice of loader version
- Isolated instances (own mods, saves, configs), rename, duplicate, delete
- Per-instance content manager: enable/disable, remove, filter, change version, check for and apply mod updates (Modrinth)
- Missing dependency check (before launch and on demand) with one-click install from Modrinth; version ranges are not checked
- Download list: pick several mods and versions, install them together
- Config editor with search, syntax check (JSON, TOML), and a backup of the original
- Create your own `.mrpack` modpack from an instance
- Worlds (backup, delete), screenshots, config files and the game log per instance
- Modrinth and CurseForge search filtered by the instance version and loader; dependencies installed automatically
- `.mrpack` modpacks with a version picker and checksum verification
- Automatic Java download (Adoptium 8/17/21/25, Windows) or your own `java.exe`
- JVM presets, RAM and window size per launcher or per instance
- World backups before launch, only when the worlds changed
- Offline profile and per-instance skins via CustomSkinLoader
- Crash hints from the crash report and game log
- Achievements, background music, launcher update check

## Requirements

- Python 3.11 or newer
- Windows (primary target, but the code is cross-platform)

## Installation

1. Download the project files into one folder.
2. Install dependencies:

```
pip install -r requirements.txt
```

3. Start the launcher:

```
python main.py
```

## Project structure

```
main.py            — entry point
ui/                — interface: window, library, instance, browse, account, settings, achievements, style
app_config.py      — config.json (validated, saved atomically)
launcher_core.py   — Minecraft installation and launch
instance_manager.py — instances, worlds, backups
content.py         — installed mods/resource packs/shaders and their updates
mod_manager.py     — Modrinth and CurseForge
modpack_manager.py — .mrpack modpacks
java_install.py    — Adoptium JDK download
skin_manager.py    — skins and CustomSkinLoader
crash_analyzer.py  — crash hints
achievements.py    — stats and achievements
audio_manager.py   — music and sounds
tasks.py           — background tasks
tests/             — unit and GUI smoke tests
```

## Dependencies

```
PyQt6>=6.7.0
minecraft-launcher-lib>=8.0
requests>=2.31
Pillow>=10.0
```

## Build a single EXE

### PyInstaller build

Run [build.bat](/C:/Users/Admin/Desktop/Programming/telegram/game/build.bat).

The script creates a build virtual environment, installs dependencies and Nuitka,
then produces `dist/NeoLauncher.exe`.

All resources (icons, music) are bundled into one executable. Config, logs and cache
are written next to the exe at runtime.

```
python -m PyInstaller --onefile --windowed --name NeoLauncher --add-data "icons;icons" --add-data "music;music" main.py
```

The result is `dist/NeoLauncher.exe` (single file, no extra folders needed).

## GitHub Actions

Every push to `main` or `master`, pull request and version tag automatically
validates Python syntax and runs the unit tests. Non-PR builds package the
Windows executable, verify that it exists and exceeds 10 MB, generate a SHA-256
checksum and upload `NeoLauncher-Windows-x64` as an artifact. Tags such as
`v2.0.0` also publish the EXE and checksum in a GitHub release.

## Note

Mods are third-party executable code. Install only mods and modpacks you trust. NeoLauncher is not responsible for the content of downloaded files.