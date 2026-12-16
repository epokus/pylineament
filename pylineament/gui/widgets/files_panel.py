"""List of opened DEMs: a checkbox per file (checked files are shown on the map and processed),
a delete button per row, and Add files / Clean up buttons. The selected row is the active file
(raster information, tile grid and preview)."""

import os

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                             QStyle, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
                             QWidget)

PATH_ROLE = Qt.UserRole


class FilesPanel(QWidget):
    add_requested = pyqtSignal()
    current_changed = pyqtSignal(str)     # path of the active file ('' when the list is empty)
    checked_changed = pyqtSignal()        # a file was checked, unchecked, added or removed
    removed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['File', 'Size (px)', ''])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(110)
        self.table.setMaximumHeight(190)
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemSelectionChanged.connect(self._selection_changed)

        self.add_button = QPushButton('Add files…')
        self.add_button.setIcon(self.style().standardIcon(QStyle.SP_DialogOpenButton))
        self.add_button.setToolTip('Add one or more DEMs to the list (Ctrl+O)')
        self.add_button.clicked.connect(self.add_requested)
        self.clean_button = QPushButton('Clean up')
        self.clean_button.setIcon(self.style().standardIcon(QStyle.SP_DialogResetButton))
        self.clean_button.setToolTip('Remove all files from the list (the files on disk are kept)')
        self.clean_button.clicked.connect(self.clear)
        self.count = QLabel('')

        row = QHBoxLayout()
        row.addWidget(self.add_button)
        row.addWidget(self.clean_button)
        row.addStretch()
        row.addWidget(self.count)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.table)
        lay.addLayout(row)
        self._current = ''
        self._update_count()

    # ----------------------------------------------------------------- content
    def paths(self):
        return [self.table.item(r, 0).data(PATH_ROLE) for r in range(self.table.rowCount())]

    def checked_paths(self):
        return [self.table.item(r, 0).data(PATH_ROLE) for r in range(self.table.rowCount())
                if self.table.item(r, 0).checkState() == Qt.Checked]

    def current(self):
        return self._current

    def contains(self, path):
        return self._row(path) is not None

    def add(self, path, size_text='', checked=True):
        """Append a file (ignored if it is already in the list). Returns True if added."""
        if self.contains(path):
            return False
        r = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(r)
        item = QTableWidgetItem(os.path.basename(path))
        item.setData(PATH_ROLE, path)
        item.setToolTip(path)
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self.table.setItem(r, 0, item)
        size = QTableWidgetItem(size_text)
        size.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self.table.setItem(r, 1, size)
        delete = QToolButton()
        delete.setText('✕')
        delete.setAutoRaise(True)
        delete.setToolTip(f'Remove {os.path.basename(path)} from the list')
        delete.clicked.connect(lambda _=False, p=path: self.remove(p))
        self.table.setCellWidget(r, 2, delete)
        self.table.blockSignals(False)
        self._update_count()
        self.checked_changed.emit()
        return True

    def set_current(self, path):
        r = self._row(path)
        if r is not None:
            self.table.selectRow(r)

    def set_checked(self, path, on):
        r = self._row(path)
        if r is not None:
            self.table.item(r, 0).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def remove(self, path):
        r = self._row(path)
        if r is None:
            return
        was_current = path == self._current
        sm = self.table.selectionModel()
        self.table.blockSignals(True)
        sm.blockSignals(True)                  # the active file is chosen below, not by Qt
        self.table.removeRow(r)
        new = ''
        if was_current and self.table.rowCount():
            r2 = min(r, self.table.rowCount() - 1)
            self.table.selectRow(r2)
            new = self.table.item(r2, 0).data(PATH_ROLE)
        sm.blockSignals(False)
        self.table.blockSignals(False)
        self.table.viewport().update()
        self.removed.emit(path)
        self._update_count()
        if was_current:
            self._current = new
            self.current_changed.emit(new)
        self.checked_changed.emit()

    def clear(self):
        for p in self.paths():
            self.removed.emit(p)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.blockSignals(False)
        self._current = ''
        self._update_count()
        self.current_changed.emit('')
        self.checked_changed.emit()

    def set_locked(self, locked):
        """No changes to the list while an extraction is running."""
        self.add_button.setEnabled(not locked)
        self.clean_button.setEnabled(not locked)
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        flags = flags if locked else flags | Qt.ItemIsUserCheckable
        self.table.blockSignals(True)          # flag changes must not count as check changes
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item.flags() != flags:
                item.setFlags(flags)
            w = self.table.cellWidget(r, 2)
            if w is not None:
                w.setEnabled(not locked)
        self.table.blockSignals(False)
        if not locked:
            n = self.table.rowCount()
            self.clean_button.setEnabled(n > 0)

    # ---------------------------------------------------------------- internal
    def _row(self, path):
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(PATH_ROLE) == path:
                return r
        return None

    def _item_changed(self, item):
        if item.column() == 0:
            self._update_count()
            self.checked_changed.emit()

    def _selection_changed(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        path = self.table.item(rows[0].row(), 0).data(PATH_ROLE)
        if path != self._current:
            self._current = path
            self.current_changed.emit(path)

    def _update_count(self):
        n, k = self.table.rowCount(), len(self.checked_paths()) if self.table.rowCount() else 0
        self.count.setText(f'{k} of {n} checked' if n else 'no files')
        self.clean_button.setEnabled(n > 0)
