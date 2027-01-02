"""Dependency check dialog: shows problems and installs what is missing."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMessageBox

import content
import mod_check
from ui.widgets import confirm


def before_launch(window, profile: dict) -> None:
    key = profile["id"]
    directory = window.profile_dir(profile)

    def done(report) -> None:
        window.preparing.discard(key)
        window.games_changed.emit()
        if report.clean:
            window.toggle_game(profile, checked=True)
        else:
            show(window, profile, report, lambda: window.toggle_game(profile, checked=True))

    def failed(message: str) -> None:
        window.log(f"Dependency check failed: {message}")
        done(mod_check.Report())

    window.preparing.add(key)
    window.status(f"Checking mods of {profile['name']}…")
    window.games_changed.emit()
    window.tasks.submit(lambda: mod_check.analyze(directory, profile["loader"]), done, failed)


def check(window, profile: dict, after=None) -> None:
    """Manual check from the instance window."""
    directory = window.profile_dir(profile)

    def done(report) -> None:
        if report.clean:
            QMessageBox.information(window, "Dependencies", "No missing dependencies or conflicts found.")
        else:
            show(window, profile, report, after=after)

    window.tasks.submit(lambda: mod_check.analyze(directory, profile["loader"]), done, window.error)


def show(window, profile: dict, report, launch=None, after=None) -> None:
    box = QMessageBox(window)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(f"Mod problems · {profile['name']}")
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(report.describe()[:3000])
    fix = None
    if report.missing or report.disabled:
        fix = box.addButton("Install / enable missing", QMessageBox.ButtonRole.AcceptRole)
    anyway = box.addButton("Launch anyway", QMessageBox.ButtonRole.ActionRole) if launch else None
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    if anyway is not None and box.clickedButton() is anyway:
        launch()
    elif fix is not None and box.clickedButton() is fix:
        repair(window, profile, report, launch, after)


def repair(window, profile: dict, report, launch=None, after=None) -> None:
    if not window.require_stopped(profile):
        return
    directory = window.profile_dir(profile)
    for item, _users in report.disabled.values():
        try:
            content.set_enabled(item, True)
            window.log(f"Enabled {item.title}.")
        except OSError as exc:
            window.log(f"Could not enable {item.title}: {exc}")

    def finished() -> None:
        window.content_changed(directory)
        if after:
            after()

    def recheck() -> None:
        finished()
        if launch:
            before_launch(window, profile)

    if not report.missing:
        recheck()
        return

    def installed(failures: list[str]) -> None:
        if failures:
            finished()
            window.error("Some mods could not be installed:\n" + "\n".join(failures))
        else:
            recheck()

    def found(result) -> None:
        projects, unresolved = result
        if unresolved:
            window.log("Not found on Modrinth: " + ", ".join(unresolved))
        if not projects:
            finished()
            window.error("These mods were not found on Modrinth, add them by hand:\n" + ", ".join(unresolved))
            return
        text = "Install these mods?\n\n" + "\n".join(p["title"] for p in projects)
        if unresolved:
            text += "\n\nNot found: " + ", ".join(unresolved)
        if not confirm(window, "Missing mods", text):
            finished()
            return

        def progress(current: int, total: int) -> None:
            window.report_progress("Installing missing mods", current, total)

        window.run_task(
            "Installing missing mods",
            lambda: mod_check.install(directory, projects, profile["game_version"], profile["loader"], progress),
            installed, profile["id"])

    window.run_task("Looking up missing mods", lambda: mod_check.resolve(directory, report), found, profile["id"])
