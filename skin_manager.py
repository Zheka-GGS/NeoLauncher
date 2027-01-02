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
    source_path = Path(source).expanduser()
    junction_check = getattr(source_path, "is_junction", None)
    if source_path.is_symlink() or (callable(junction_check) and junction_check()):
        raise ValueError("Skin file must not be a symbolic link.")
    if not source_path.is_file():
        raise ValueError("Skin file does not exist.")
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


def _base_game_version(version: str) -> str:
    text = str(version or "").strip()
    match = re.match(r"(\d+\.\d+(?:\.\d+)?)", text)
    if match:
        return match.group(1)
    match = re.search(r"-(\d+\.\d+(?:\.\d+)?)\s*$", text)
    return match.group(1) if match else text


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
    game_version = _base_game_version(game_version)
    loader_api = {"fabric": "fabric", "forge": "forge", "neoforge": "neoforge", "quilt": "quilt"}.get(
        str(loader or "").strip().lower()
    )
    if loader_api is None:
        raise RuntimeError(
            "CustomSkinLoader requires a Fabric, Forge, NeoForge or Quilt profile. "
            "First install and select such a profile."
        )
    validate_skin(source)
    root = Path(game_dir).expanduser().resolve()
    mods_dir = mods_directory(root)

    try:
        versions_response = requests.get(
            f"{API}/project/customskinloader/version",
            params={
                "game_versions": json.dumps([game_version]),
                "loaders": json.dumps([loader_api]),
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
        mod_path_junction = getattr(mod_path, "is_junction", None)
        if mod_path.is_symlink() or (callable(mod_path_junction) and mod_path_junction()):
            raise RuntimeError("Existing CustomSkinLoader file is a symlink.")
        if mod_path.exists() and not hashes_match(mod_path, mod_file.get("hashes", {})):
            mod_path.unlink()
        if not mod_path.exists():
            download_file(mod_file["url"], mod_path, mod_file.get("hashes"))
        # Two copies of the loader stop the game from starting.
        for other in mods_dir.iterdir():
            name = other.name.lower()
            if (other.name != mod_filename and name.startswith("customskinloader")
                    and name.endswith((".jar", ".jar.disabled")) and other.is_file()):
                other.unlink()
    except requests.RequestException as exc:
        logger.warning("CustomSkinLoader download failed (%s); installing local skin files only.", exc)
    except RuntimeError as exc:
        if "corrupted" in str(exc) or "symlink" in str(exc):
            raise
        logger.warning("CustomSkinLoader unavailable (%s); installing local skin files only.", exc)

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
        raise ValueError("Invalid username for skin.")
    return skins_directory(game_dir) / f"{username}.png"


def make_3d_preview(source: str | Path, size: int = 256) -> Image.Image:
    validate_skin(source)
    with Image.open(source).convert("RGBA") as opened:
        skin = opened.copy()
    modern = skin.height == 64
    cell = max(2, size // 36)

    def region(box: tuple[int, int, int, int]) -> Image.Image:
        return skin.crop(box)

    def scaled(tex: Image.Image, units_w: int, units_h: int) -> Image.Image:
        return tex.resize((max(1, units_w * cell), max(1, units_h * cell)), Image.Resampling.NEAREST)

    def shade(tex: Image.Image, alpha: int = 60) -> Image.Image:
        veil = Image.new("RGBA", tex.size, (0, 0, 0, alpha))
        return Image.alpha_composite(tex.convert("RGBA"), veil)

    def paste_quad(canvas: Image.Image, tex: Image.Image, corners) -> None:
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = corners
        left = int(min(x0, x1, x2, x3))
        top = int(min(y0, y1, y2, y3))
        right = int(max(x0, x1, x2, x3)) + 1
        bottom = int(max(y0, y1, y2, y3)) + 1
        width, height = right - left, bottom - top
        if width <= 0 or height <= 0:
            return
        tw, th = tex.size
        exx, exy = (x1 - x0) / tw, (y1 - y0) / tw
        eyx, eyy = (x3 - x0) / th, (y3 - y0) / th
        det = exx * eyy - exy * eyx
        if abs(det) < 1e-9:
            return
        inv00, inv01 = eyy / det, -eyx / det
        inv10, inv11 = -exy / det, exx / det
        dx0, dy0 = left - x0, top - y0
        data = (inv00, inv01, inv00 * dx0 + inv01 * dy0,
                inv10, inv11, inv10 * dx0 + inv11 * dy0)
        tile = tex.transform((width, height), Image.Transform.AFFINE, data,
                             resample=Image.Resampling.NEAREST)
        mask = Image.new("L", (width, height), 0)
        draw = ImageDraw.Draw(mask)
        draw.polygon([(x0 - left, y0 - top), (x1 - left, y1 - top),
                      (x2 - left, y2 - top), (x3 - left, y3 - top)], fill=255)
        layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        layer.paste(tile, (0, 0), mask)
        canvas.alpha_composite(layer, (left, top))

    flip = Image.Transpose.FLIP_LEFT_RIGHT
    arm_r_front = region((36, 52, 40, 64)) if modern else region((44, 20, 48, 32)).transpose(flip)
    arm_r_side = region((40, 52, 44, 64)) if modern else region((48, 20, 52, 32))
    leg_r_front = region((20, 52, 24, 64)) if modern else region((4, 20, 8, 32)).transpose(flip)
    leg_r_side = region((24, 52, 28, 64)) if modern else region((8, 20, 12, 32))

    fig_w, fig_h = 19 * cell, 36 * cell
    canvas = Image.new("RGBA", (max(size, fig_w), max(size, fig_h)), (0, 0, 0, 0))
    ox = (canvas.width - fig_w) // 2
    oy = (canvas.height - 34 * cell) // 2 - 2 * cell

    def part(front: Image.Image, side: Image.Image, ux: int, uy: int, wu: int, hu: int) -> None:
        x, y = ox + ux * cell, oy + uy * cell
        canvas.alpha_composite(scaled(front, wu, hu), (x, y))
        strip_w = max(cell, wu * cell // 4)
        strip = shade(side.resize((strip_w, hu * cell), Image.Resampling.NEAREST))
        canvas.alpha_composite(strip, (x + wu * cell - strip_w, y))

    part(region((4, 20, 8, 32)), region((8, 20, 12, 32)), 4, 24, 4, 12)
    part(leg_r_front, leg_r_side, 8, 24, 4, 12)
    part(region((44, 20, 48, 32)), region((48, 20, 52, 32)), 0, 12, 4, 12)
    part(region((20, 20, 28, 32)), region((28, 20, 32, 32)), 4, 12, 8, 12)
    part(arm_r_front, arm_r_side, 12, 12, 4, 12)
    if modern:
        part(region((4, 36, 8, 48)), region((8, 36, 12, 48)), 4, 24, 4, 12)
        part(region((44, 36, 48, 48)), region((48, 36, 52, 48)), 0, 12, 4, 12)
        part(region((20, 36, 28, 48)), region((28, 36, 32, 48)), 4, 12, 8, 12)

    fx, fy = ox + 4 * cell, oy + 4 * cell
    fw, fh = 8 * cell, 8 * cell
    depth_x, depth_y = 3 * cell, -2 * cell
    paste_quad(canvas, shade(scaled(region((16, 8, 24, 16)), 8, 8)),
               [(fx + fw, fy), (fx + fw + depth_x, fy + depth_y),
                (fx + fw + depth_x, fy + fh + depth_y), (fx + fw, fy + fh)])
    paste_quad(canvas, scaled(region((8, 0, 16, 8)), 8, 8),
               [(fx + depth_x, fy + depth_y), (fx + fw + depth_x, fy + depth_y),
                (fx + fw, fy), (fx, fy)])
    canvas.alpha_composite(scaled(region((8, 8, 16, 16)), 8, 8), (fx, fy))
    if modern:
        paste_quad(canvas, shade(scaled(region((48, 8, 56, 16)), 8, 8)),
                   [(fx + fw, fy), (fx + fw + depth_x, fy + depth_y),
                    (fx + fw + depth_x, fy + fh + depth_y), (fx + fw, fy + fh)])
        paste_quad(canvas, scaled(region((40, 0, 48, 8)), 8, 8),
                   [(fx + depth_x, fy + depth_y), (fx + fw + depth_x, fy + depth_y),
                    (fx + fw, fy), (fx, fy)])
        canvas.alpha_composite(scaled(region((40, 8, 48, 16)), 8, 8), (fx, fy))
    return canvas.crop((0, 0, size, size)) if canvas.size != (size, size) else canvas
