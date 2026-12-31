"""Running Minecraft processes. No threads: the UI calls poll() on a timer.

Game output goes to a log file, not a pipe, so the game keeps running safely
if the launcher is closed.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

_MAX_READ = 64 * 1024


@dataclass
class Game:
    process: subprocess.Popen
    log_path: Path
    started: float
    offset: int = 0
    tail: bytes = b""
    stop_requested: float = 0.0


@dataclass(frozen=True)
class Exit:
    key: str
    return_code: int
    duration: int
    stopped_by_user: bool


class GameManager:
    def __init__(self) -> None:
        self._games: dict[str, Game] = {}

    def is_running(self, key: str) -> bool:
        return key in self._games

    def running(self) -> list[str]:
        return list(self._games)

    def start(self, key: str, command: list[str], cwd: str | Path) -> None:
        if key in self._games:
            raise RuntimeError("This instance is already running.")
        log_path = Path(cwd) / "logs" / "neolauncher-game.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.is_symlink():
            raise RuntimeError("Game log cannot be a symbolic link.")
        with log_path.open("wb") as output:
            process = subprocess.Popen(
                command,
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
        self._games[key] = Game(process, log_path, time.time())

    def stop(self, key: str) -> None:
        game = self._games.get(key)
        if game is None:
            return
        if game.stop_requested:
            game.process.kill()
        else:
            game.stop_requested = time.time()
            game.process.terminate()

    def poll(self) -> tuple[list[str], list[Exit]]:
        lines: list[str] = []
        exits: list[Exit] = []
        for key, game in list(self._games.items()):
            code = game.process.poll()
            lines.extend(self._read(game, everything=code is not None))
            if code is None:
                if game.stop_requested and time.time() - game.stop_requested > 5:
                    game.process.kill()
                continue
            del self._games[key]
            exits.append(Exit(key, code, int(time.time() - game.started), bool(game.stop_requested)))
        return lines, exits

    @staticmethod
    def _read(game: Game, everything: bool) -> list[str]:
        try:
            with game.log_path.open("rb") as source:
                source.seek(game.offset)
                data = source.read() if everything else source.read(_MAX_READ)
                game.offset = source.tell()
        except OSError:
            return []
        parts = (game.tail + data).split(b"\n")
        game.tail = b"" if everything else parts.pop()
        return [part.decode("utf-8", "replace").rstrip() for part in parts if part.strip()]
