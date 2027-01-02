"""Config editor of one instance: file list, search, syntax check and safe saving."""

from __future__ import annotations

import os
from pathlib import Path

from PyQt6.QtCore import QRegularExpression, Qt
from PyQt6.QtGui import (
    QColor,
    QKeySequence,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

import config_files
from ui import style
from ui.widgets import button, confirm, label


class Highlighter(QSyntaxHighlighter):
    RULES = (
        (r"\b(true|false|null)\b", style.MAGENTA),
        (r"(?<![\w.])-?\d+(\.\d+)?", style.AMBER),
        (r"\"(\\.|[^\"\\])*\"", style.LIME),
        (r"^\s*\[.*\]\s*$", style.CYAN),
        (r"(\"[^\"]*\"|^\s*[\w.\-]+)(?=\s*[:=])", style.CYAN),
        (r"^\s*(#|//).*$", style.MUTED),
    )

    def __init__(self, document) -> None:
        super().__init__(document)
        self.rules = []
        for pattern, color in self.RULES:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            self.rules.append((QRegularExpression(pattern), fmt))

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in self.rules:
            matches = pattern.globalMatch(text)
            while matches.hasNext():
                match = matches.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), fmt)


class ConfigEditor(QWidget):
    def __init__(self, window, directory: Path) -> None:
        super().__init__()
        self.window_ = window
        self.directory = directory
        self.path: Path | None = None
        self.newline = "\n"
        self.encoding = "utf-8"

        layout = QVBoxLayout(self)
        splitter = QSplitter()
        left = QWidget()
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter files")
        column.addWidget(self.filter)
        self.files = QListWidget()
        column.addWidget(self.files)
        splitter.addWidget(left)
        self.editor = QPlainTextEdit()
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.editor.setReadOnly(True)
        self.highlighter = Highlighter(self.editor.document())
        splitter.addWidget(self.editor)
        splitter.setSizes([280, 620])
        layout.addWidget(splitter, 1)

        row = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find in file (Ctrl+F, Enter for next)")
        self.find.setFixedWidth(260)
        self.find.returnPressed.connect(self.find_next)
        row.addWidget(self.find)
        self.note = label("", "muted")
        row.addWidget(self.note, 1)
        row.addWidget(button("Reload", self.reload))
        row.addWidget(button("Restore backup", self.restore))
        row.addWidget(button("Save (Ctrl+S)", self.save, "primary"))
        layout.addLayout(row)

        for keys, slot in ((QKeySequence.StandardKey.Save, self.save),
                           (QKeySequence.StandardKey.Find, self.find.setFocus)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)
        self.files.addItems(config_files.list_configs(directory))
        self.filter.textChanged.connect(self._apply_filter)
        self.files.currentTextChanged.connect(self.open_file)

    def _apply_filter(self, text: str) -> None:
        needle = text.strip().lower()
        for row in range(self.files.count()):
            item = self.files.item(row)
            item.setHidden(needle not in item.text().lower())

    @property
    def modified(self) -> bool:
        return self.path is not None and self.editor.document().isModified()

    def confirm_discard(self) -> bool:
        if not self.modified:
            return True
        if not confirm(self, "Unsaved changes", f"Discard the changes in {self.path.name}?"):
            return False
        self.editor.document().setModified(False)
        return True

    def open_file(self, name: str) -> None:
        if not name:
            return
        target = self.directory / name
        if target == self.path:
            return
        if not self.confirm_discard():
            # Put the selection back on the file being edited.
            current = self.path.relative_to(self.directory).as_posix()
            self.files.blockSignals(True)
            for row in range(self.files.count()):
                if self.files.item(row).text() == current:
                    self.files.setCurrentRow(row)
            self.files.blockSignals(False)
            return
        self._load(target)

    def _load(self, target: Path) -> None:
        self.path = None
        try:
            text, self.newline, self.encoding = config_files.read(target)
        except (OSError, UnicodeDecodeError) as exc:
            self.editor.setReadOnly(True)
            self.editor.setPlainText(f"Cannot open this file: {exc}")
            return
        self.editor.setPlainText(text)
        self.editor.setReadOnly(False)
        self.editor.document().setModified(False)
        self.path = target
        self.note.setText(target.name)

    def reload(self) -> None:
        if self.path and self.confirm_discard():
            self._load(self.path)

    def find_next(self) -> None:
        needle = self.find.text()
        if needle and not self.editor.find(needle):
            self.editor.moveCursor(QTextCursor.MoveOperation.Start)
            if not self.editor.find(needle):
                self.note.setText("Not found")

    def save(self) -> None:
        if self.path is None:
            return
        text = self.editor.toPlainText()
        problem = config_files.syntax_error(self.path.name, text)
        if problem and not confirm(self, "Syntax error", f"{problem}\n\nSave anyway?"):
            return
        try:
            config_files.write(self.path, text, self.newline, self.encoding)
        except OSError as exc:
            self.window_.error(str(exc))
            return
        self.editor.document().setModified(False)
        self.note.setText(f"Saved {self.path.name}")
        self.window_.log(f"Saved {self.path.name}")

    def restore(self) -> None:
        if self.path is None:
            return
        backup = config_files.backup_path(self.path)
        if not backup.is_file():
            self.note.setText("There is no backup yet: one is made on the first save.")
            return
        if confirm(self, "Restore", f"Replace {self.path.name} with the copy made before the first save?"):
            try:
                os.replace(backup, self.path)
            except OSError as exc:
                self.window_.error(str(exc))
                return
            self.editor.document().setModified(False)
            self._load(self.path)
