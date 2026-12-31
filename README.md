# NeoLauncher

[![Validate and Build NeoLauncher](https://github.com/Zheka-GGS/NeoLauncher/actions/workflows/build.yml/badge.svg)](https://github.com/Zheka-GGS/NeoLauncher/actions/workflows/build.yml)

NeoLauncher is a Minecraft launcher with a modern dark interface inspired by popular mod catalog websites (Modrinth, Tracker) and modern launchers. It works without a license account (offline profile) and supports mods, modpacks, skins and automatic Java installation.

## Interface

- **Compact cyberpunk layout:** dark panels, cyan/magenta accents and an icon-only navigation rail.
- **Neon compact layout:** cyan/magenta accents, icon-only rail navigation and reduced decorative labels.
- Top header with breadcrumbs (NeoLauncher / current page), dynamic title and status pill.
- Content in web containers with padding, card grids, hero section, quick actions.
- Single high-contrast dark theme with a global QSS stylesheet: hover states, modern scrollbars and instant console toggle.
- Animated splash screen while the launcher boots.
- Mod icons are cached in memory only (nothing is written to disk).

## Features

- Minecraft installation (Vanilla, Fabric, Forge, NeoForge, Quilt)
- **Profiles (KLauncher-style):** skin preview (head + texture), Classic/Slim model, profile renaming, loader filters, account and username management, storage info
- Offline mode: custom nickname and stable offline UUID
- Mod catalog from Modrinth (search, server-side category filtering, infinite scroll)
- Modpack installation in .mrpack format (with checksum verification)
- **Mod/Modpack detail page inside the launcher** (TLauncher-style): description, gallery, versions, install button — click any card
- Java manager: automatic Java 17/21 download via Adoptium
- Launcher self-update check on GitHub
- **Achievement system with real conditions:** 22 achievements, 4 tiers (bronze/silver/gold/diamond), progress bars; impossible to get for free — only through stats (launches, hours played, installed mods, skins, Java, loaders, active days)
- Asynchronous work: network requests (versions, icons) never block the UI; micro-freezes eliminated
- Clean install (Reinstall) and junk cleanup (logs/crashes/screenshots, cache, .part/.tmp/.staging)
- Security: HTTPS only, SHA-1/SHA-512 verification, protection against external links in archives, symlink/junction validation

## Requirements

- Python 3.10 or newer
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

## Usage

- **Home** — profile selection and Play button, stats, quick actions.
- **Profiles** — account and skin panel (head, texture, Classic/Slim model, apply skin), username, storage; create instances, filters (All/Vanilla/Fabric/Forge/NeoForge/Quilt/Modpacks), rename, delete, clean.
- **Mods & Modpacks** — identical catalog pages: vertical cards, search, sort, infinite scroll, auto-preload, detail page. Project types: Mods / Shaders / Resource Packs / Data Packs (installed to the right folders, dependencies auto-downloaded). Source: **Modrinth** and **CurseForge** (needs `curseforge_api_key` in config.json).
- **Async HTTP** — mod search and icon downloads use **httpx** (with requests fallback) inside a ThreadPoolExecutor; hashing runs in worker threads, so scrolling the catalog never freezes the UI.
- **Music ducking** — background music auto-pauses when Minecraft launches and resumes when the game closes (no C418 overlap).
- **Crash analysis** — on a crash the launcher parses the newest crash-report / latest.log and shows a clear Ukrainian hint (out of memory, wrong Java version, incompatible mod, missing dependency).
- **Duplicate profile** — clone an instance before experimenting; **auto-backup of saves** (.zip) before every launch (`auto_backup_saves` in config.json).
- **JVM presets** — Default / Balanced / Aikar's Flags / Low-End PC / Generational ZGC, no manual flags needed.
- **Optimization checkbox** on profile creation — auto-installs Sodium + Lithium (Fabric/Quilt) or Embeddium (Forge/NeoForge).
- **.mrpack** support (plain ZIP + modrinth.index.json) and **PNG skin upload** with 2D/3D preview + offline CustomSkinLoader.
- **Java** — auto-download Temurin **Java 8 / 17 / 21** via Adoptium, or use your own java.exe.
- **Settings** — in-launcher config editor: username, game dir, RAM, Java path, CurseForge API key, music/SFX toggles, auto-backup; **Clean Junk Now** (fast PC cleanup) and **Uninstall NeoLauncher** (removes all mods/instances/Minecraft first, then self-deletes).
- **Per-profile skins** — each instance stores its own skin (2D texture + head preview, Classic/Slim) via CustomSkinLoader in the instance folder.
- **Mods enable/disable** — installed mods list shows Enabled/Disabled badges with one-click toggle (`.jar` ↔ `.jar.disabled`).
- Launch params: game dir, window resolution, JVM args, dev console.
- Visible styled scrollbars everywhere; version picker lists all available Minecraft versions.
- Animated splash screen with Nether Wastes background while the launcher boots.
- Mod icons are cached in memory only (nothing is written to disk).
- Optimized: async storage/version fetches, cached renders, debounced tab switches, INFO-level logging.
- **Audio** — background music loops from `music/background` (Haggstrom by C418); a teleport sound plays on every tab switch (easter egg). Toggle via `background_music` / `easter_egg_sound` in config.json.
- **Java** — install Java 17 or 21 automatically or set your own java.exe path.
- **Updates** — check for a new NeoLauncher version on GitHub.
- **Achievements** — 22 achievements with bronze/silver/gold/diamond tiers; each has a real condition and progress bar, unlocked only through stats.

## Project structure

```
main.py          — entry point + global theme (QSS)
gui.py           — interface (PyQt6, modern dark style)
achievements.py  — stats and achievement engine (unlock conditions)
mod_detail.py    — mod/modpack page in the launcher (TLauncher-style, async)
audio_manager.py — background music loop + teleport easter-egg sound
launcher_core.py — Minecraft installation and launch
mod_manager.py   — mod handling (Modrinth)
modpack_manager.py — modpack handling (.mrpack)
skin_manager.py  — skins and CustomSkinLoader
instance_manager.py — profile management (rename, registry, cleanup)
config.json      — settings + stats (created automatically)
requirements.txt — dependencies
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