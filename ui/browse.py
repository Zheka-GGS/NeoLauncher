"""Catalog of mods, resource packs, shaders and modpacks with a detail panel."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, QTimer
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

import content
import mod_manager
import modpack_manager
from ui.widgets import ID_ROLE, ProjectRow, button, confirm, label, panel

KINDS = (("Mods", "mod"), ("Resource packs", "resourcepack"), ("Shaders", "shader"), ("Modpacks", "modpack"))
CATEGORIES = (("All categories", "All"), ("Optimization", "optimization"), ("Utility", "utility"),
              ("Adventure", "adventure"), ("Technology", "technology"), ("Magic", "magic"),
              ("World generation", "worldgen"), ("Game mechanics", "game-mechanics"),
              ("Storage", "storage"), ("Food", "food"), ("Decoration", "decoration"), ("Library", "library"))
SORTS = (("Relevance", "relevance"), ("Downloads", "downloads"), ("Followers", "follows"),
         ("Newest", "newest"), ("Updated", "updated"))
PAGE_SIZE = 24


class BrowsePage(QWidget):
    def __init__(self, window) -> None:
        super().__init__()
        self.window_ = window
        self.hits: dict[str, dict] = {}
        self.icons: dict[str, QPixmap] = {}
        self._pending_icons: set[str] = set()
        self._installed: set[str] = set()
        self._request = 0
        self._detail_request = 0
        self._loading = False
        self._offset = 0
        self._more = False
        self._searched = False
        self.queue: dict[str, dict] = {}  # picked for installing together
        self.kind = "mod"

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        top = QHBoxLayout()
        self.kinds = QButtonGroup(self)
        for title, key in KINDS:
            tab = button(title.upper(), lambda k=key: self.set_kind(k), "nav")
            tab.setCheckable(True)
            tab.setChecked(key == "mod")
            self.kinds.addButton(tab)
            top.addWidget(tab)
        top.addStretch(1)
        self.target_label = label("Install into", "muted")
        top.addWidget(self.target_label)
        self.target = QComboBox()
        self.target.setMinimumWidth(260)
        self.target.currentIndexChanged.connect(lambda _i: self._target_changed())
        top.addWidget(self.target)
        root.addLayout(top)

        controls = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search…")
        self.query.returnPressed.connect(self.search)
        controls.addWidget(self.query, 1)
        self.category = self._combo(CATEGORIES)
        self.sort = self._combo(SORTS)
        self.source = self._combo((("Modrinth", "modrinth"), ("CurseForge", "curseforge")))
        for box in (self.category, self.sort, self.source):
            controls.addWidget(box)
        controls.addWidget(button("Search", self.search, "primary"))
        root.addLayout(controls)

        body = QHBoxLayout()
        self.results = QListWidget()
        self.results.setObjectName("grid")
        self.results.setMouseTracking(True)
        self.results.setUniformItemSizes(True)
        self.results.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.results.setItemDelegate(ProjectRow(self.hits.get, self.icon_for, self.is_installed, self.results))
        self.results.currentItemChanged.connect(lambda item, _p: self.show_detail(item))
        self.results.verticalScrollBar().valueChanged.connect(self._scrolled)
        body.addWidget(self.results, 1)

        side = panel()
        side.setFixedWidth(360)
        detail = QVBoxLayout(side)
        detail.setContentsMargins(18, 18, 18, 18)
        self.title = label("Select a project", "h2", True)
        detail.addWidget(self.title)
        self.meta = label("", "mono", True)
        detail.addWidget(self.meta)
        self.gallery = label("")
        self.gallery.setFixedHeight(170)
        self.gallery.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.gallery.hide()
        detail.addWidget(self.gallery)
        self.description = QPlainTextEdit()
        self.description.setReadOnly(True)
        detail.addWidget(self.description, 1)
        self.versions = QComboBox()
        detail.addWidget(self.versions)
        self.install_button = button("Install", self.install, "primary")
        self.install_button.setEnabled(False)
        detail.addWidget(self.install_button)
        self.queue_button = button("Add to download list", self.toggle_queued)
        self.queue_button.setEnabled(False)
        detail.addWidget(self.queue_button)
        self.queue_label = label("", "muted", True)
        detail.addWidget(self.queue_label)
        row = QHBoxLayout()
        self.queue_install = button("Install list", self.install_queue, "primary")
        row.addWidget(self.queue_install, 1)
        self.queue_clear = button("Clear", self.clear_queue)
        row.addWidget(self.queue_clear)
        detail.addLayout(row)
        body.addWidget(side)
        root.addLayout(body, 1)
        self.note = label("", "muted")
        root.addWidget(self.note)

        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.timeout.connect(self.search)
        self.query.textEdited.connect(lambda _t: self._typing.start(500))
        for box in (self.category, self.sort, self.source):
            box.currentIndexChanged.connect(lambda _i: self.search())
        window.profiles_changed.connect(self._fill_targets)
        self._queue_target = ""
        self._show_queue()
        self._fill_targets()
        self._update_controls()

    @staticmethod
    def _combo(options) -> QComboBox:
        box = QComboBox()
        for title, key in options:
            box.addItem(title, key)
        return box

    # ── target instance ───────────────────────────────────────
    def _fill_targets(self) -> None:
        current = self.target.currentData() or self.window_.selected_id
        self.target.blockSignals(True)
        self.target.clear()
        for profile in self.window_.profiles:
            self.target.addItem(
                f"{profile['name']}  ({profile['game_version']} {profile['loader']})", profile["id"])
        index = self.target.findData(current)
        self.target.setCurrentIndex(index if index >= 0 else 0)
        self.target.blockSignals(False)
        if self.queue and self.target.currentData() != self._queue_target:
            self.clear_queue()
        self._refresh_installed()

    def profile(self) -> dict | None:
        return self.window_.profile(self.target.currentData() or "")

    def _refresh_installed(self) -> None:
        profile = self.profile()
        self._installed = content.installed_projects(self.window_.profile_dir(profile)) if profile else set()
        self.results.viewport().update()

    def _target_changed(self) -> None:
        if self.queue and self.target.currentData() != self._queue_target:
            self.clear_queue()  # versions were chosen for the other instance
        self._refresh_installed()
        if self.kind != "modpack":
            self.search()

    def refresh(self) -> None:
        index = self.target.findData(self.window_.selected_id)
        if index >= 0 and index != self.target.currentIndex():
            self.target.setCurrentIndex(index)
        elif not self._searched:
            self.search()
        self._refresh_installed()

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self._update_controls()
        self.search()

    def _update_controls(self) -> None:
        pack = self.kind == "modpack"
        self.target.setVisible(not pack)
        self.target_label.setVisible(not pack)
        self.category.setVisible(self.kind == "mod")
        self.source.setVisible(self.kind == "mod")
        for widget in (self.queue_button, self.queue_label, self.queue_install, self.queue_clear):
            widget.setVisible(not pack)
        self._show_queue()

    # ── searching ─────────────────────────────────────────────
    def search(self) -> None:
        self._searched = True
        self._request += 1
        self._offset = 0
        self._more = False
        self.hits.clear()
        self.results.clear()
        self._clear_detail()
        self._fetch()

    def _fetch(self) -> None:
        kind, request, offset = self.kind, self._request, self._offset
        profile = self.profile()
        query = self.query.text().strip()
        sort = self.sort.currentData()
        source = self.source.currentData() if kind == "mod" else "modrinth"
        key = str(self.window_.config.get("curseforge_api_key", ""))
        if kind != "modpack":
            if profile is None:
                self.note.setText("Create an instance first: content is installed into an instance.")
                return
            if kind == "mod" and profile["loader"] == "Vanilla":
                self.note.setText("A Vanilla instance cannot load mods. Pick a Fabric, Forge, NeoForge or Quilt one.")
                return
        if source == "curseforge" and not key:
            self.note.setText("CurseForge needs an API key: add it in Settings.")
            return
        category = self.category.currentData()
        self._loading = True
        self.note.setText("Searching…")

        def operation():
            if kind == "modpack":
                return modpack_manager.search_modpacks(query, PAGE_SIZE, sort, offset)
            if source == "curseforge":
                return mod_manager.search_curseforge(
                    query, profile["game_version"], profile["loader"], key, PAGE_SIZE, offset)
            return mod_manager.search_mods(
                query, profile["game_version"], profile["loader"], PAGE_SIZE, offset,
                category if kind == "mod" else None, sort, kind)

        def done(hits: list[dict]) -> None:
            if request != self._request:
                return  # an older search finished late
            self._loading = False
            for hit in hits:
                project_id = str(hit.get("project_id", ""))
                if not project_id or project_id in self.hits:
                    continue
                self.hits[project_id] = hit
                item = QListWidgetItem()
                item.setData(ID_ROLE, project_id)
                item.setSizeHint(QSize(320, 84))
                self.results.addItem(item)
            self._offset = offset + len(hits)
            self._more = len(hits) >= PAGE_SIZE // 2
            self.note.setText(f"{len(self.hits)} results" if self.hits else "Nothing found. Try another query.")

        def failed(message: str) -> None:
            if request == self._request:
                self._loading = False
                self.note.setText(f"Search failed: {message}")

        self.window_.tasks.submit(operation, done, failed)

    def _scrolled(self, value: int) -> None:
        if self._more and not self._loading and value >= self.results.verticalScrollBar().maximum() - 120:
            self._fetch()

    def icon_for(self, hit: dict) -> QPixmap | None:
        project_id = str(hit.get("project_id", ""))
        if project_id in self.icons:
            return self.icons[project_id]
        url = hit.get("icon_url")
        if url and project_id not in self._pending_icons:
            self._pending_icons.add(project_id)

            def done(data: bytes) -> None:
                image = QImage.fromData(data)
                if not image.isNull():
                    self.icons[project_id] = QPixmap.fromImage(image)
                    self.results.viewport().update()

            # A failed icon stays in the pending set, so it is not retried on every repaint.
            self.window_.images.submit(
                lambda: mod_manager.fetch_project_icon_cached(project_id, url), done, lambda _m: None)
        return None

    def is_installed(self, hit: dict) -> bool:
        if self.kind == "modpack":
            return any(p.get("project_id") == hit.get("project_id") for p in self.window_.profiles)
        prefix = "cf-" if hit.get("source") == "curseforge" else ""
        return prefix + str(hit.get("project_id", "")) in self._installed

    # ── detail ────────────────────────────────────────────────
    def _clear_detail(self) -> None:
        self._detail_request += 1
        self.title.setText("Select a project")
        self.meta.setText("")
        self.description.setPlainText("")
        self.gallery.hide()
        self.versions.clear()
        self.install_button.setEnabled(False)
        self.queue_button.setEnabled(False)

    def selected_hit(self) -> dict | None:
        item = self.results.currentItem()
        return self.hits.get(item.data(ID_ROLE)) if item else None

    def show_detail(self, item) -> None:
        self._clear_detail()
        hit = self.hits.get(item.data(ID_ROLE)) if item else None
        if hit is None:
            return
        request = self._detail_request
        self.title.setText(str(hit.get("title", "?")))
        self.meta.setText(
            f"by {hit.get('author', 'unknown')}  ·  {int(hit.get('downloads', 0)):,} downloads")
        self.description.setPlainText(str(hit.get("description", "")))
        self.install_button.setEnabled(True)
        self.queue_button.setEnabled(True)
        self._show_queue()
        if hit.get("source") == "curseforge":
            return
        project_id, kind = str(hit["project_id"]), self.kind
        profile = self.profile()

        def operation():
            project = mod_manager.fetch_project(project_id)
            if kind == "modpack":
                versions = modpack_manager.list_pack_versions(project_id)
            elif profile:
                versions = mod_manager.fetch_project_versions(
                    project_id, profile["game_version"], profile["loader"] if kind == "mod" else None)
            else:
                versions = []
            return project, versions

        def done(result) -> None:
            if request != self._detail_request:
                return
            project, versions = result
            body = str(project.get("body") or "")
            self.description.setPlainText(f"{project.get('description', '')}\n\n{body}"[:6000])
            if kind != "modpack":
                self.versions.addItem("Newest compatible version", "")
            for version in versions[:80]:
                games = ", ".join(version.get("game_versions", [])[:2])
                self.versions.addItem(f"{version.get('version_number', '?')}  ({games})", version.get("id"))
            pictures = project.get("gallery") or []
            if pictures and pictures[0].get("url"):
                self._load_gallery(pictures[0]["url"], request)

        self.window_.images.submit(operation, done, lambda message: self.window_.log(message))

    def _load_gallery(self, url: str, request: int) -> None:
        def done(data: bytes) -> None:
            image = QImage.fromData(data)
            if request == self._detail_request and not image.isNull():
                self.gallery.setPixmap(QPixmap.fromImage(image).scaled(
                    322, 170, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))
                self.gallery.show()

        self.window_.images.submit(lambda: mod_manager.fetch_project_icon(url), done, lambda _m: None)

    # ── download list ─────────────────────────────────────────
    def toggle_queued(self) -> None:
        hit = self.selected_hit()
        if hit is None or self.profile() is None:
            return
        key = str(hit["project_id"])
        if self.queue.pop(key, None) is None:
            self.queue[key] = {"hit": hit, "kind": self.kind, "version": self.versions.currentData() or "",
                               "title": str(hit.get("title", key))}
            self._queue_target = self.target.currentData()
        self._show_queue()

    def clear_queue(self) -> None:
        self.queue.clear()
        self._show_queue()

    def _show_queue(self) -> None:
        hit = self.selected_hit() if hasattr(self, "results") else None
        queued = bool(hit) and str(hit["project_id"]) in self.queue
        self.queue_button.setText("Remove from download list" if queued else "Add to download list")
        names = ", ".join(entry["title"] for entry in self.queue.values())
        self.queue_label.setText(f"Download list ({len(self.queue)}): {names}" if self.queue else "")
        self.queue_install.setText(f"Install list ({len(self.queue)})")
        self.queue_install.setEnabled(bool(self.queue))
        self.queue_clear.setEnabled(bool(self.queue))

    # ── installing ────────────────────────────────────────────
    def install(self) -> None:
        hit = self.selected_hit()
        if hit is None:
            return
        title = str(hit.get("title", "project"))
        if not confirm(self, "Install", f"Install “{title}”? Mods are third-party executable code."):
            return
        if self.kind == "modpack":
            self._install_pack(hit, title)
        else:
            self._install_content(hit, title)

    def _install_pack(self, hit: dict, title: str) -> None:
        window = self.window_
        root = window.game_dir
        version_id = self.versions.currentData() or ""

        def done(pack: dict) -> None:
            window.track("modpacks_installed")
            window.reload(pack["id"])
            window.show_page("library")

        window.run_task(
            f"Installing {title}",
            lambda: modpack_manager.install_modpack(
                str(hit["project_id"]), root, window.report_progress, version_id), done)

    def install_queue(self) -> None:
        if self.queue and confirm(
                self, "Install", f"Install {len(self.queue)} item(s)? Mods are third-party executable code."):
            self._install_entries(list(self.queue.values()), self.clear_queue)

    def _install_content(self, hit: dict, title: str) -> None:
        self._install_entries([{"hit": hit, "kind": self.kind, "title": title,
                                "version": self.versions.currentData() or ""}])

    def _install_entries(self, entries: list[dict], after=None) -> None:
        window = self.window_
        profile = self.profile()
        if profile is None or not window.require_stopped(profile):
            return
        directory = window.profile_dir(profile)
        version, loader = profile["game_version"], profile["loader"]
        key = str(window.config.get("curseforge_api_key", ""))

        def operation():
            failed: list[str] = []
            installed = []
            directory.mkdir(parents=True, exist_ok=True)
            for entry in entries:
                title, project_id = entry["title"], str(entry["hit"]["project_id"])

                def progress(current: int, total: int, title=title) -> None:
                    window.report_progress(f"Downloading {title}", current, total)

                try:
                    if entry["hit"].get("source") == "curseforge":
                        path = mod_manager.install_curseforge_mod(
                            project_id, version, loader, directory, key, progress)
                        content.remove_other_versions(directory, "mod", f"cf-{project_id}", path.name)
                        content.record(directory, path.name, f"cf-{project_id}", title)
                    else:
                        mod_manager.install_mod(
                            project_id, version, loader, directory, progress, entry["kind"],
                            title=title, failed=failed, version_id=entry["version"])
                    installed.append(entry)
                except (*mod_manager.HTTP_ERRORS, OSError, ValueError, RuntimeError) as exc:
                    failed.append(f"{title}: {exc}")
            return installed, failed

        def done(result) -> None:
            installed, failed = result
            for entry in installed:
                window.log(f"Installed {entry['title']} into {profile['name']}.")
                if entry["kind"] == "mod":
                    window.track("mods_installed")
            if after:
                after()
            window.content_changed(directory)
            if failed:
                window.error("Some downloads failed:\n" + "\n".join(failed))

        title = entries[0]["title"] if len(entries) == 1 else f"{len(entries)} projects"
        window.run_task(f"Installing {title}", operation, done, profile["id"])
