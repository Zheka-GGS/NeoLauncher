"""Background music loop + teleport easter-egg sound (QtMultimedia).

Music files are read from music/background (looped in alphabetical order).
The teleport sound is read from music/system/teleport.mp3 and played on tab
switches. Everything fails silently if QtMultimedia or files are unavailable.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer

import paths

logger = logging.getLogger("audio")

APP_DIR = paths.app_dir()
MUSIC_DIR = APP_DIR / "music" / "background"
SYSTEM_DIR = APP_DIR / "music" / "system"

AUDIO_SUFFIXES = {".mp3", ".ogg", ".wav", ".m4a", ".flac", ".aac"}


class AudioManager:
    def __init__(self, music_volume: float = 0.30, sfx_volume: float = 0.45) -> None:
        self._player: QMediaPlayer | None = None
        self._output: QAudioOutput | None = None
        self._playlist: list[Path] = []
        self._index = 0
        self._teleport: QMediaPlayer | None = None
        self._teleport_output: QAudioOutput | None = None
        self._music_volume = min(1.0, max(0.0, float(music_volume)))
        self._sfx_volume = min(1.0, max(0.0, float(sfx_volume)))
        self.music_enabled = True
        self.sfx_enabled = True

    def start_background(self) -> None:
        if not self.music_enabled:
            return
        try:
            files = (
                sorted(p for p in MUSIC_DIR.iterdir() if p.suffix.lower() in AUDIO_SUFFIXES)
                if MUSIC_DIR.is_dir()
                else []
            )
        except OSError:
            files = []
        if not files:
            logger.info("No background music files found in %s", MUSIC_DIR)
            return
        self._playlist = files
        try:
            self._player = QMediaPlayer()
            self._output = QAudioOutput()
            self._output.setVolume(self._music_volume)
            self._player.setAudioOutput(self._output)
            self._player.setSource(QUrl.fromLocalFile(str(files[0])))
            self._player.mediaStatusChanged.connect(self._on_media_status)
            self._player.play()
            logger.info("Background music started (%d tracks)", len(files))
        except Exception as exc:
            logger.warning("Failed to start background music: %s", exc)

    def _on_media_status(self, status) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._next_track()

    def _next_track(self) -> None:
        if not self._playlist or self._player is None:
            return
        self._index = (self._index + 1) % len(self._playlist)
        try:
            self._player.setSource(QUrl.fromLocalFile(str(self._playlist[self._index])))
            self._player.play()
        except Exception as exc:
            logger.warning("Failed to switch track: %s", exc)

    def play_teleport(self) -> None:
        if not self.sfx_enabled:
            return
        path = SYSTEM_DIR / "teleport.mp3"
        if not path.is_file():
            return
        try:
            if self._teleport is None:
                self._teleport = QMediaPlayer()
                self._teleport_output = QAudioOutput()
                self._teleport_output.setVolume(self._sfx_volume)
                self._teleport.setAudioOutput(self._teleport_output)
                self._teleport.setSource(QUrl.fromLocalFile(str(path)))
            if self._teleport is not None and self._teleport.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                return
            self._teleport.play()
        except Exception as exc:
            logger.warning("Failed to play teleport sound: %s", exc)

    def pause_music(self) -> None:
        """Pause background music (e.g. while Minecraft is running)."""
        try:
            if self._player is not None:
                self._player.pause()
        except Exception as exc:
            logger.warning("Failed to pause background music: %s", exc)

    def resume_music(self) -> None:
        """Resume background music after the game closes."""
        try:
            if self._player is not None:
                self._player.play()
        except Exception as exc:
            logger.warning("Failed to resume background music: %s", exc)

    def stop(self) -> None:
        try:
            if self._player is not None:
                self._player.stop()
            if self._teleport is not None:
                self._teleport.stop()
        except Exception as exc:
            logger.warning("Failed to stop audio: %s", exc)