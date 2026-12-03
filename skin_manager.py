"""Local skin validation, preview, and CustomSkinLoader setup."""

from __future__ import annotations

import json
import logging
import re
import shutil
import uuid
from pathlib import Path

from PIL import Image, ImageDraw

from mod_manager import API, USER_AGENT, download_file, hashes_match, mods_directory


logger = logging.getLogger("skin_manager")


def validate_skin(source: str | Path) -> tuple[int, int]:
    try:
        with Image.open(source) as image:
            if image.format != "PNG":
                raise ValueError("Skin file must be PNG.")
            if image.size not in {(64, 64), (64, 32)}:
                raise ValueError("Skin size must be 64x64 or 64x32 pixels.")
            size = image.size
            image.verify()
            return size
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Failed to read PNG skin: {exc}") from exc


def make_preview(source: str | Path, size: int = 160) -> Image.Image:
    validate_skin(source)
    with Image.open(source).convert("RGBA") as skin:
        face = skin.crop((8, 8, 16, 16)).resize((size, size), Image.Resampling.NEAREST)
        if skin.height == 64:
            hat = skin.crop((40, 8, 48, 16)).resize((size, size), Image.Resampling.NEAREST)
            face.alpha_composite(hat)
        return face


def make_texture_preview(source: str | Path, scale: int = 3) -> Image.Image:
    validate_skin(source)
    with Image.open(source).convert("RGBA") as texture:
        texture = texture.resize((64 * scale, texture.height * scale), Image.Resampling.NEAREST)
    canvas = Image.new("RGBA", (64 * scale, 64 * scale), "#252b3a")
    draw = ImageDraw.Draw(canvas)
    cell = max(scale * 2, 8)
    for y in range(0, canvas.height, cell):
        for x in range(0, canvas.width, cell):
            if ((x // cell) + (y // cell)) % 2:
                draw.rectangle((x, y, x + cell - 1, y + cell - 1), fill="#303849")
    canvas.alpha_composite(texture, (0, (canvas.height - texture.height) // 2))
    return canvas


def configure_skin(
    source: str | Path,
    username: str,
    model: str,
    game_dir: str | Path,
    game_version: str,
    loader: str,
) -> Path:
    logger.info("Configuring skin: source=%s username=%s model=%s game_dir=%s version=%s loader=%s",
                source, username, model, game_dir, game_version, loader)
    import requests

    if model not in {"Classic", "Slim"}:
        raise ValueError("Unknown skin model.")
    if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", username):
        raise ValueError("Skin username must contain 3–16 Latin letters, digits, or _.")
    if loader not in {"Fabric", "Forge"}:
        raise RuntimeError("CustomSkinLoader requires a Fabric or Forge profile. First install and select such a profile.")
    validate_skin(source)
    root = Path(game_dir).expanduser().resolve()
    mods_dir = mods_directory(root)

    versions_response = requests.get(
        f"{API}/project/customskinloader/version",
        params={
            "game_versions": json.dumps([game_version]),
            "loaders": json.dumps([loader.lower()]),
        },
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    versions_response.raise_for_status()
    versions = versions_response.json()
    if not versions:
        raise RuntimeError(f"CustomSkinLoader has no compatible version for {loader} and Minecraft {game_version}.")
    version_files = versions[0].get("files", [])
    mod_file = next((item for item in version_files if item.get("primary")), version_files[0] if version_files else None)
    if not mod_file or not mod_file.get("url"):
        raise RuntimeError("Modrinth did not return a CustomSkinLoader file.")
    mod_filename = Path(mod_file["url"].split("?")[0]).name
    if not mod_filename.lower().endswith(".jar"):
        raise RuntimeError("Modrinth returned a CustomSkinLoader file that is not a JAR mod.")
    mod_path = mods_dir / mod_filename
    if mod_path.exists() and (mod_path.is_symlink() or not hashes_match(mod_path, mod_file.get("hashes", {}))):
        raise RuntimeError("Existing CustomSkinLoader file is corrupted or is a symlink. Delete it manually and retry.")
    if not mod_path.exists():
        download_file(mod_file["url"], mod_path, mod_file.get("hashes"))

    csl_dir = _ensure_child_directory(root, "CustomSkinLoader")
    local_dir = _ensure_child_directory(csl_dir, "LocalSkin")
    skins_dir = _ensure_child_directory(local_dir, "skins")
    skin_path = skins_dir / f"{username}.png"
    if skin_path.is_symlink():
        raise RuntimeError("Target skin file is a symlink.")
    skin_temporary = skins_dir / f".{username}.{uuid.uuid4().hex}.tmp"
    try:
        shutil.copyfile(source, skin_temporary)
        skin_temporary.replace(skin_path)
    finally:
        skin_temporary.unlink(missing_ok=True)

    config_path = csl_dir / "CustomSkinLoader.json"
    if config_path.is_symlink():
        raise RuntimeError("CustomSkinLoader configuration is a symlink.")
    if config_path.exists():
        try:
            config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Failed to read CustomSkinLoader configuration: {exc}") from exc
        if not isinstance(config, dict):
            raise RuntimeError("CustomSkinLoader configuration has invalid JSON format.")
    else:
        config = {"enable": True, "loadlist": []}
    loadlist = config.setdefault("loadlist", [])
    if not isinstance(loadlist, list):
        raise RuntimeError("The loadlist field in CustomSkinLoader.json must be a list.")
    loadlist = [
        entry for entry in loadlist
        if not (isinstance(entry, dict) and entry.get("name") in {"PyCraftLocalSkin", "NeoLauncherLocalSkin"})
    ]
    loadlist.insert(0, {
        "name": "NeoLauncherLocalSkin",
        "type": "Legacy",
        "checkPNG": True,
        "skin": "LocalSkin/skins/{USERNAME}.png",
        "model": "slim" if model == "Slim" else "default",
        "cape": "LocalSkin/capes/{USERNAME}.png",
        "elytra": "LocalSkin/elytras/{USERNAME}.png",
    })
    config["loadlist"] = loadlist
    config_temporary = csl_dir / f".CustomSkinLoader.{uuid.uuid4().hex}.tmp"
    try:
        config_temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        config_temporary.replace(config_path)
    finally:
        config_temporary.unlink(missing_ok=True)
    return skin_path


def _ensure_child_directory(parent: Path, name: str) -> Path:
    child = parent / name
    junction_check = getattr(child, "is_junction", None)
    if child.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError(f"Refusing to use symlink directory: {child}")
    if child.exists():
        if not child.is_dir() or child.resolve().parent != parent.resolve():
            raise RuntimeError(f"Unsafe or incorrect directory: {child}")
    else:
        child.mkdir()
    return child


def skins_directory(game_dir: str | Path) -> Path:
    root = Path(game_dir).expanduser().resolve()
    csl_dir = root / "CustomSkinLoader"
    junction_check = getattr(csl_dir, "is_junction", None)
    if csl_dir.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError("CustomSkinLoader directory is a symlink.")
    local_dir = csl_dir / "LocalSkin"
    skins_dir = local_dir / "skins"
    return skins_dir


def list_skins(game_dir: str | Path) -> list[Path]:
    """Return saved local skin PNG files (CustomSkinLoader/LocalSkin/skins)."""
    try:
        directory = skins_directory(game_dir)
    except RuntimeError:
        return []
    if not directory.is_dir():
        return []
    result = []
    for path in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
        if path.is_symlink() or not path.is_file():
            continue
        if path.suffix.lower() != ".png":
            continue
        try:
            validate_skin(path)
        except (ValueError, OSError):
            continue
        result.append(path)
    return result


def skin_path_for(username: str, game_dir: str | Path) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", username):
        raise ValueError("Некоректний нікнейм для скіна.")
    return skins_directory(game_dir) / f"{username}.png"
