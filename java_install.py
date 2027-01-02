"""Download a Temurin JDK from Adoptium into the launcher's java folder."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import requests

import mod_manager

VERSIONS = ("8", "17", "21", "25")


def install_java(version: str, game_dir: str | Path, progress=None) -> Path:
    if os.name != "nt":
        raise RuntimeError("Automatic JDK download is available on Windows. Set the Java path manually.")
    if version not in VERSIONS:
        raise ValueError(f"Unsupported Java version: {version}")
    response = requests.get(
        f"https://api.adoptium.net/v3/assets/latest/{version}/hotspot",
        params={"architecture": "x64", "image_type": "jdk", "os": "windows"},
        headers={"User-Agent": mod_manager.USER_AGENT},
        timeout=30,
    )
    response.raise_for_status()
    assets = response.json()
    package = assets[0].get("binary", {}).get("package", {}) if assets else {}
    if not package.get("link"):
        raise RuntimeError(f"Adoptium has no Java {version} download.")
    java_dir = Path(game_dir).expanduser().resolve() / "java"
    java_dir.mkdir(parents=True, exist_ok=True)
    archive_path = java_dir / f"openjdk-{version}-windows-x64.zip"

    def report(current: int, total: int) -> None:
        if progress:
            progress(f"Downloading Java {version}", current, total)

    hashes = {"sha256": package["checksum"]} if package.get("checksum") else None
    mod_manager.download_file(package["link"], archive_path, hashes, progress=report)
    target = java_dir / f"openjdk-{version}-windows-x64"
    target.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive_path) as archive:
            root = target.resolve()
            for member in archive.infolist():
                if root not in (root / member.filename).resolve().parents:
                    raise RuntimeError("Unsafe path inside the Java archive.")
            archive.extractall(target)
    finally:
        archive_path.unlink(missing_ok=True)
    found = sorted(target.rglob("bin/java.exe"), key=lambda p: p.stat().st_mtime)
    if not found:
        raise RuntimeError("The downloaded archive has no bin/java.exe.")
    return found[-1]
