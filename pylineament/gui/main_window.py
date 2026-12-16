import json
import os
import time

import numpy as np

from PyQt5.QtCore import QSettings, Qt, QTimer, QUrl
from PyQt5.QtGui import QDesktopServices, QIcon, QKeySequence, QPixmap
from PyQt5.QtWidgets import (QAction, QApplication, QCheckBox, QDockWidget, QFileDialog, QFormLayout,
                             QFrame, QGroupBox, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                             QProgressBar, QPushButton, QScrollArea, QSizePolicy, QStyle,
                             QTabWidget, QToolButton, QVBoxLayout, QWidget)

from . import pipeline
from .._version import __version__
from .jobs import ExtractionRunner, PreviewRunner
from .updates import RELEASES_PAGE, UpdateChecker
from .params import Params
from .raster import RasterInfo
from .style import merge_style
from .widgets.files_panel import FilesPanel
from .widgets.help_view import HelpView
from .widgets.log_panel import LogPanel
from .widgets.map_view import MapView
from .widgets.param_panel import PREVIEW_PARAMS, ParamPanel
from .widgets.preview_view import PreviewView
from .widgets.results_panel import ResultsPanel
from .widgets.style_panel import StylePanel

RASTER_FILTER = 'Rasters (*.tif *.tiff *.jpg *.jpeg *.png);;GeoTIFF (*.tif *.tiff);;All files (*)'
RASTER_EXT = ('.tif', '.tiff', '.jpg', '.jpeg', '.png')
MAX_RECENT = 8
ICON = os.path.join(os.path.dirname(__file__), 'icon.ico')
LOGO = os.path.join(os.path.dirname(__file__), 'sedstrat_logo.png')


class MainWindow(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle('Pylineament – geological lineament extraction')
        if os.path.exists(ICON):
            self.setWindowIcon(QIcon(ICON))
        self.setAcceptDrops(True)
        self.settings = settings or QSettings('pylineament', 'pylineament-gui')

        self.raster = None          # active file (raster info, tile grid, preview)
        self.rasters = {}           # path -> RasterInfo of every file in the list
        self.file_results = {}      # path -> dict(res=..., out_path=..., params=...)
        self.tiles = []
        self.tile = None
        self.result = None
        self.out_path = None
        self._run_started = 0.0

        self.preview_runner = PreviewRunner(self)
        self.preview_runner.started.connect(lambda _s: self.preview.set_busy('computing preview…'))
        self._shown_key = None     # (tile, preview parameters) of the displayed preview
        self._request_keys = {}    # preview request id -> key
        self.preview_runner.finished.connect(self._preview_done)
        self.preview_runner.failed.connect(self._preview_failed)

        self.runner = ExtractionRunner(self)
        self.runner.stage.connect(lambda s: self.log.log(s))
        self.runner.file_started.connect(self._run_file_started)
        self.runner.progress.connect(self._run_progress)
        self.runner.finished.connect(self._run_finished)
        self.runner.failed.connect(self._run_failed)
        self.runner.cancelled.connect(self._run_cancelled)

        self._preview_timer = QTimer(self, singleShot=True, interval=500)
        self._preview_timer.timeout.connect(self.request_preview)
        self.preview_runner.failed.connect(lambda *_: self._update_stale())

        self._build_ui()
        self._build_actions()
        self._restore_settings()
        self._sync_edge()
        self._update_actions()

    # ================================================================== UI
    def _build_ui(self):
        # left: file list + raster info + parameters
        self.files = FilesPanel()
        self.files.add_requested.connect(self.open_dialog)
        self.files.current_changed.connect(self._activate)
        self.files.checked_changed.connect(self._checked_changed)
        self.files.removed.connect(self._file_removed)
        self.files_box = QGroupBox('Files')
        QVBoxLayout(self.files_box).addWidget(self.files)

        self.info_box = QGroupBox('Raster')
        self.info_form = QFormLayout(self.info_box)
        self.info_labels = {}
        for key in ['File', 'Size', 'CRS', 'Pixel size', 'Extent', 'NoData']:
            lab = QLabel('–')
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.info_form.addRow(key, lab)
            self.info_labels[key] = lab

        self.params_panel = ParamPanel()
        self.params_panel.changed.connect(self._param_changed)
        self.params_panel.save_requested.connect(self.save_params)
        self.params_panel.load_requested.connect(self.load_params)
        pbox = QGroupBox('Parameters')
        QVBoxLayout(pbox).addWidget(self.params_panel)

        self.export_separately = QCheckBox('Export SHP file separately')
        self.export_separately.setChecked(True)
        self.export_separately.setToolTip(
            'Checked: one shapefile per DEM, written to a folder you choose.\n'
            'Unchecked: the lineaments of all checked DEMs in one shapefile, with a "source" '
            'column (the DEMs must share one coordinate system).')

        self.run_button = QPushButton('Run extraction…')
        self.run_button.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))
        self.run_button.setMinimumHeight(34)
        self.run_button.clicked.connect(self.run_extraction)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(self.files_box)
        ll.addWidget(self.info_box)
        ll.addWidget(pbox)
        ll.addWidget(self.export_separately)
        ll.addWidget(self.run_button)
        ll.addStretch()
        self.style_panel = StylePanel()
        self.style_panel.changed.connect(self._style_changed)
        self.style_panel.range_requested.connect(self._topo_range)

        self.side_tabs = QTabWidget()
        for widget, title in ((left, 'Setup'), (self.style_panel, 'Style')):
            scroll = QScrollArea()
            scroll.setWidget(widget)
            scroll.setWidgetResizable(True)
            self.side_tabs.addTab(scroll, title)
        self.side_tabs.setMinimumWidth(390)
        side = QDockWidget('Controls', self)
        side.setObjectName('setup_dock')
        side.setWidget(self.side_tabs)
        side.setTitleBarWidget(QWidget())
        side.setFeatures(QDockWidget.NoDockWidgetFeatures)
        self.addDockWidget(Qt.LeftDockWidgetArea, side)

        # centre: tabs
        self.map = MapView()
        self.map.tile_clicked.connect(self._map_clicked)
        self.map.tile_double_clicked.connect(self._map_double_clicked)
        self.map.hovered.connect(self._hover)
        self.preview = PreviewView()
        self.preview.tile_requested.connect(self._preview_tile_spin)
        self.preview.preview_requested.connect(self.request_preview)
        self.preview.auto.toggled.connect(self._auto_preview_toggled)
        self.preview.plot.hovered.connect(self._hover)
        self.results = ResultsPanel()
        self.results.export_csv_requested.connect(self.export_csv)
        self.results.log_message.connect(lambda m, level: self.log.log(m, level))
        self.tabs = QTabWidget()
        self.tabs.addTab(self.map, 'Overview')
        self.tabs.addTab(self.preview, 'Tile preview')
        self.tabs.addTab(self.results, 'Results')
        self.help = HelpView()
        self.tabs.addTab(self.help, 'How to use')
        self.update_bar = self._build_update_bar()
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.update_bar)
        cl.addWidget(self.tabs)
        self.setCentralWidget(central)

        # bottom: log
        self.log = LogPanel()
        self.log_dock = QDockWidget('Log', self)
        self.log_dock.setObjectName('log_dock')
        self.log_dock.setWidget(self.log)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.log_dock)
        self.resizeDocks([self.log_dock], [150], Qt.Vertical)

        # status bar
        self.cursor_label = QLabel('')
        self.status_label = QLabel('Ready')
        self.status_label.setMinimumWidth(320)
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(220)
        self.progress.setFormat('%v / %m steps')
        self.progress.setVisible(False)
        self.eta_label = QLabel('')
        sb = self.statusBar()
        sb.addWidget(self.cursor_label, 1)
        sb.addPermanentWidget(self.status_label)
        sb.addPermanentWidget(self.progress)
        sb.addPermanentWidget(self.eta_label)

    def _build_actions(self):
        st = self.style()
        a = self.act_open = QAction(st.standardIcon(QStyle.SP_DialogOpenButton), '&Open DEMs…', self)
        a.setShortcut(QKeySequence.Open)
        a.triggered.connect(self.open_dialog)
        a = self.act_preview = QAction(st.standardIcon(QStyle.SP_BrowserReload), '&Preview tile', self)
        a.setShortcut('F5')
        a.triggered.connect(self.request_preview)
        a = self.act_run = QAction(st.standardIcon(QStyle.SP_MediaPlay), '&Run extraction…', self)
        a.setShortcut('Ctrl+R')
        a.triggered.connect(self.run_extraction)
        a = self.act_cancel = QAction(st.standardIcon(QStyle.SP_MediaStop), '&Cancel run', self)
        a.setShortcut('Esc')
        a.triggered.connect(self.cancel_run)
        a = self.act_export = QAction('Export lineaments as &CSV…', self)
        a.triggered.connect(self.export_csv)
        a = self.act_help = QAction(st.standardIcon(QStyle.SP_DialogHelpButton), '&Help', self)
        a.setShortcut('F1')
        a.setToolTip('How to use Pylineament (F1)')
        a.triggered.connect(self.show_help)
        a = self.act_quit = QAction('&Quit', self)
        a.setShortcut(QKeySequence.Quit)
        a.triggered.connect(self.close)

        m = self.menuBar().addMenu('&File')
        m.addAction(self.act_open)
        self.recent_menu = m.addMenu('Open &recent')
        m.addSeparator()
        m.addAction(self.act_export)
        m.addSeparator()
        m.addAction(self.act_quit)

        m = self.menuBar().addMenu('&Parameters')
        m.addAction('&Reset to defaults', lambda: self.params_panel.set_params(Params(), emit=True))
        m.addAction('&Load…', self.load_params)
        m.addAction('&Save…', self.save_params)
        m.addAction('&Copy as Python', self.copy_python)

        m = self.menuBar().addMenu('&Run')
        for a in (self.act_preview, self.act_run, self.act_cancel):
            m.addAction(a)

        m = self.menuBar().addMenu('&View')
        m.addAction(self.log_dock.toggleViewAction())

        m = self.menuBar().addMenu('&Help')
        m.addAction(self.act_help)
        m.addSeparator()
        self.act_check_updates = m.addAction('Check for &updates…',
                                             lambda: self.check_updates(manual=True))
        self.act_auto_update = m.addAction('Check for updates at &startup')
        self.act_auto_update.setCheckable(True)
        self.act_auto_update.setChecked(self.settings.value('check_updates', True, type=bool))
        self.act_auto_update.toggled.connect(lambda on: self.settings.setValue('check_updates', on))
        m.addSeparator()
        m.addAction('&About', self.about)

        tb = self.addToolBar('Main')
        tb.setObjectName('main_toolbar')
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        for a in (self.act_open, self.act_preview, self.act_run, self.act_cancel):
            tb.addAction(a)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        tb.addAction(self.act_help)

    def _update_actions(self):
        has = self.raster is not None
        running = self.runner.running
        n = len(self.files.checked_paths())
        self.act_preview.setEnabled(has)
        self.act_run.setEnabled(n > 0 and not running)
        self.run_button.setEnabled(n > 0 and not running)
        self.run_button.setText('Run extraction…' if n <= 1 else f'Run extraction ({n} files)…')
        self.act_cancel.setEnabled(running)
        self.act_open.setEnabled(not running)
        self.recent_menu.setEnabled(not running)
        self.act_export.setEnabled(self.result is not None and len(self.result['lines']) > 0)
        self.params_panel.set_locked(running)
        self.files.set_locked(running)
        self.export_separately.setEnabled(not running and n > 1)

    # ============================================================ settings
    def _restore_settings(self):
        geo = self.settings.value('geometry')
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1400, 900)
        state = self.settings.value('state')
        if state is not None:
            self.restoreState(state)
        try:
            d = self.settings.value('params')
            if d:
                self.params_panel.set_params(Params.from_dict(dict(d)))
        except Exception:
            pass
        try:
            style = json.loads(self.settings.value('style') or '{}')
        except (TypeError, ValueError):
            style = {}
        self.style_panel.set_style(merge_style(style), emit=True)
        self.export_separately.setChecked(self.settings.value('export_separately', 'true') in
                                          (True, 'true'))
        self._refresh_recent()

    def _save_settings(self):
        self.settings.setValue('geometry', self.saveGeometry())
        self.settings.setValue('state', self.saveState())
        self.settings.setValue('params', self.params_panel.params().to_dict())
        self.settings.setValue('style', json.dumps(self.style_panel.current_style()))
        self.settings.setValue('export_separately', self.export_separately.isChecked())

    def _style_changed(self, style):
        self.map.apply_style(style)
        self.preview.apply_style(style)
        self.settings.setValue('style', json.dumps(style))

    def _recent(self):
        v = self.settings.value('recent') or []
        return [v] if isinstance(v, str) else list(v)

    def _refresh_recent(self):
        self.recent_menu.clear()
        files = [f for f in self._recent() if os.path.exists(f)]
        for f in files:
            self.recent_menu.addAction(f, lambda f=f: self.open_raster(f))
        self.recent_menu.setEnabled(bool(files))

    def _last_dir(self):
        return self.settings.value('last_dir') or os.path.expanduser('~')

    # ================================================================ open
    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Open DEMs', self._last_dir(), RASTER_FILTER)
        if paths:
            self.add_files(paths)

    def open_raster(self, path):
        """Add one file to the list and make it the active file."""
        self.add_files([path], activate=os.path.abspath(path))

    def add_files(self, paths, activate=None):
        """Add files to the list (checked). The first new file (or `activate`) becomes active."""
        if self.runner.running:
            return
        added, errors = [], []
        was_empty = not self.rasters
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for path in paths:
                path = os.path.abspath(path)
                if path in self.rasters:
                    continue
                try:
                    raster = RasterInfo(path)
                except Exception as e:  # noqa: BLE001 - reported to the user
                    errors.append((path, e))
                    continue
                self.rasters[path] = raster
                self.files.add(path, f'{raster.width} × {raster.height}')
                added.append(path)
                self.log.log(f'Added {raster.path} ({raster.width} x {raster.height} px, '
                             f'{raster.crs_label()})', 'ok')
                if not raster.georeferenced:
                    self.log.log(f'{raster.name} is not georeferenced: coordinates are pixels '
                                 '(y = -row).', 'warn')
        finally:
            QApplication.restoreOverrideCursor()
        for path, e in errors:
            self.log.log(f'Could not open {path}: {e}', 'error')
        if errors:
            QMessageBox.critical(self, 'Open DEM', 'Could not open\n\n' + '\n\n'.join(
                f'{p}\n{e}' for p, e in errors))
        if added:
            self.settings.setValue('last_dir', os.path.dirname(added[-1]))
            recent = added[::-1] + [f for f in self._recent() if f not in added]
            self.settings.setValue('recent', recent[:MAX_RECENT])
            self._refresh_recent()
        target = activate if activate in self.rasters else (added[0] if added else None)
        if target is not None:
            self.files.set_checked(target, True)
            if target == self.files.current():
                self._activate(target)
            else:
                self.files.set_current(target)
            self.tabs.setCurrentWidget(self.map)
        if was_empty and len(added) > 1:
            self._topo_range('auto')   # palette range over all the files opened together
        self._update_actions()

    def _activate(self, path):
        """Show the file in the Raster box, tile grid and preview; show its result if it has one."""
        raster = self.rasters.get(path) if path else None
        self.raster = raster
        self._shown_key = None
        self.preview.clear()
        self.preview.unit = ' m' if raster is not None and raster.georeferenced else ''
        stored = self.file_results.get(path) if path else None
        self.result = stored['res'] if stored else None
        self.out_path = stored['out_path'] if stored else None
        if stored:
            self.results.set_result(stored['res'], raster, stored['params'], stored['out_path'])
        else:
            self.results.clear()
        if raster is None:
            for lab in self.info_labels.values():
                lab.setText('–')
            self.tiles, self.tile = [], None
            self.map.set_raster(None)
            self.preview.set_tiles([])
            self._update_actions()
            self._update_stale()
            return
        for k, v in raster.summary().items():
            self.info_labels[k].setText(v)
        self.map.set_raster(raster)
        if len(self.rasters) == 1 or not self.files.checked_paths():
            self._topo_range('auto')
        self._update_tiles(keep_center=False)
        self._update_actions()
        # no extraction on load: the user starts the first preview (or turns on Auto preview)
        self._update_stale()

    def _checked_changed(self):
        checked = [self.rasters[p] for p in self.files.checked_paths() if p in self.rasters]
        self.map.set_rasters(checked)
        crs = {r.crs_label() for r in checked}
        if len(crs) > 1:
            self.log.log('The checked files have different coordinate systems ('
                         + ', '.join(sorted(crs)) + '); they do not line up on the map and '
                         'cannot be merged into one shapefile.', 'warn')
        self._show_result_lines()
        self._update_actions()

    def _file_removed(self, path):
        self.rasters.pop(path, None)
        self.file_results.pop(path, None)

    def _show_result_lines(self):
        """Extracted lineaments of every checked file that has a result."""
        import pandas as pd
        parts = [self.file_results[p]['res']['lines'] for p in self.files.checked_paths()
                 if p in self.file_results and len(self.file_results[p]['res']['lines'])]
        if parts:
            self.map.set_lines(pd.concat(parts, ignore_index=True))
        else:
            self.map.clear_lines()

    def _topo_range(self, mode):
        """Elevation palette range from the DEM: 'auto' = 2-98 %, 'full' = min-max."""
        if self.raster is None:
            return
        shown = [self.rasters[p] for p in self.files.checked_paths() if p in self.rasters]
        arrays = [r.display for r in shown] or [self.raster.display]
        v = np.concatenate([a[np.isfinite(a)] for a in arrays])
        if v.size == 0:
            return
        lo, hi = np.percentile(v, [2, 98]) if mode == 'auto' else (v.min(), v.max())
        if hi <= lo:
            hi = lo + 1.0
        self.style_panel.set_topo_range(round(float(lo), 2), round(float(hi), 2))

    # =============================================================== tiles
    def _update_tiles(self, keep_center=True):
        if self.raster is None:
            return
        size = self.params_panel.params().split_size
        center = None
        if keep_center and self.tile is not None:
            x, y, w, h = self.raster.tile_rect(self.tile)
            center = (x + w / 2, y + h / 2)
        self.tiles = self.raster.tiles(size)
        self.map.set_tiles(self.tiles)
        self.preview.set_tiles(self.tiles)
        if center is None:
            x, y, w, h = self.raster.map_rect()
            center = (x + w / 2, y + h / 2)
        self._select_tile(self.raster.tile_at(self.tiles, *center) or self.tiles[0], preview=False)

    def _select_tile(self, tile, preview=True):
        self.tile = tile
        self.map.set_selected(tile)
        self.preview.set_tile(tile.n)
        self._show_tile_image(tile)
        if preview:
            self._schedule_preview(immediate=True)
        self._update_stale()

    def _show_tile_image(self, tile):
        """Tile preview: the last preview of this tile if there is one, else the tile's DEM."""
        last = self.preview.last_result
        if last is not None and last['tile'] == tile:
            if self.preview.result is not last:
                self.preview.show_result(last, self.params_panel.params().z_multip)
            return
        p = self.params_panel.params()
        try:
            dem, _extent, rect, south = pipeline.tile_image(self.raster.path, tile, p.downscale,
                                                            self.preview_runner.workdir)
        except Exception as e:  # unreadable window: keep the previous image
            self.log.log(f'Could not read tile {tile.n}: {e}', 'warn')
            return
        self.preview.show_tile(tile, dem, rect, south)

    def _map_clicked(self, x, y):
        """Single click: select the tile (the preview tab is opened by a double click)."""
        if self.raster is None:
            return
        t = self.raster.tile_at(self.tiles, x, y)
        if t is not None and t != self.tile:
            self._select_tile(t)

    def _map_double_clicked(self, x, y):
        if self.raster is None:
            return
        t = self.raster.tile_at(self.tiles, x, y)
        if t is not None:
            if t != self.tile:
                self._select_tile(t)
            self.tabs.setCurrentWidget(self.preview)

    def _preview_tile_spin(self, n):
        if 0 <= n < len(self.tiles):
            self._select_tile(self.tiles[n])

    def _hover(self, x, y):
        if self.raster is None:
            return
        v = self.raster.value_at(x, y)
        t = self.raster.tile_at(self.tiles, x, y)
        txt = f'x = {x:.6g}   y = {y:.6g}'
        if v is not None:
            txt += f'   z = {v:.6g}'
        if t is not None:
            txt += f'   tile {t.n}'
        self.cursor_label.setText(txt)

    # ============================================================ params
    def _param_changed(self, name):
        self._sync_edge()
        if self.raster is None:
            return
        if name in ('downscale', '*') and self.tile is not None and self.preview.result is None:
            self._show_tile_image(self.tile)  # tile image at the new resample factor
        if name in ('split_size', '*'):
            self._update_tiles()
        if name in PREVIEW_PARAMS or name == '*':
            self._schedule_preview()
        self._update_stale()

    def _sync_edge(self):
        p = self.params_panel.params()
        self.preview.set_edge(p.edge_method, p.edge_cutoff, p.z_multip)
        self.map.set_edge(p.edge_method, p.edge_cutoff, p.z_multip)
        limit = (p.elev_bottom, p.elev_top) if p.elev_limit else None
        self.preview.set_elev_limit(limit)
        self.map.set_elev_limit(limit)

    def save_params(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Save parameters', self._last_dir(),
                                              'Parameters (*.json)')
        if path:
            self.params_panel.params().save(path)
            self.log.log(f'Parameters saved to {path}')

    def load_params(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Load parameters', self._last_dir(),
                                              'Parameters (*.json)')
        if not path:
            return
        try:
            p = Params.load(path)
        except Exception as e:
            QMessageBox.warning(self, 'Load parameters', f'Invalid parameter file:\n{e}')
            return
        self.params_panel.set_params(p, emit=True)
        self.log.log(f'Parameters loaded from {path}')

    def copy_python(self):
        src = self.raster.path if self.raster else 'dem.tif'
        code = self.params_panel.params().to_python(src, self.out_path)
        QApplication.clipboard().setText(code)
        self.log.log('Copied to clipboard:\n' + code)

    # =========================================================== preview
    def _schedule_preview(self, immediate=False):
        if self.raster is None or not self.preview.auto.isChecked():
            return
        self.preview.set_busy('parameters changed…')
        self._preview_timer.start(50 if immediate else 500)

    def _auto_preview_toggled(self, on):
        if on and self._shown_key != self._preview_key():
            self._schedule_preview(immediate=True)
        self._update_stale()

    def request_preview(self):
        if self.raster is None or self.tile is None:
            return
        self._preview_timer.stop()
        seq = self.preview_runner.request(self.raster.path, self.tile,
                                          self.params_panel.params().to_dict())
        self._request_keys[seq] = self._preview_key()
        self.status_label.setText(f'Previewing tile {self.tile.n}…')
        self._update_stale()

    def _preview_key(self):
        p = self.params_panel.params().to_dict()
        return (self.tile.n if self.tile else None, tuple(p[k] for k in sorted(PREVIEW_PARAMS)))

    def _update_stale(self):
        """Remind the user when the displayed preview no longer matches tile + parameters."""
        result = self.preview.result
        stale = result is not None and self._shown_key != self._preview_key()
        pending = self.preview_runner.busy or self._preview_timer.isActive()
        if self.raster is None:
            kind = None
        elif result is None:
            kind = 'none'
        elif self.tile is not None and result['tile'].n != self.tile.n:
            kind = 'tile'
        else:
            kind = 'stale' if stale else None
        self.preview.set_banner(kind, pending, shown=result['tile'].n if result else None,
                                current=self.tile.n if self.tile else None)
        self.map.set_preview_stale(stale)
        self.tabs.setTabText(self.tabs.indexOf(self.preview),
                             'Tile preview ●' if stale else 'Tile preview')
        self.act_preview.setText('&Refresh preview (out of date)' if stale else '&Preview tile')

    def _preview_done(self, _seq, result):
        self.preview.set_busy('')
        self._shown_key = self._request_keys.pop(_seq, None) or self._preview_key()
        self._request_keys = {k: v for k, v in self._request_keys.items() if k > _seq}
        if self.tile is not None and result['tile'] != self.tile:
            # another tile was selected meanwhile: keep the result for when it is selected again
            self.preview.last_result = result
            self._update_stale()
            return
        self.preview.show_result(result, self.params_panel.params().z_multip)
        self.map.set_preview_lines(result['final_lines'])
        self._update_stale()
        if result['n_final'] == 0:
            self.log.log(f"Preview tile {result['tile'].n}: no line extracted, try fine-tuning "
                         'the parameters.', 'warn')
        self.status_label.setText(f"Preview tile {result['tile'].n}: {result['n_final']} lines, "
                                  f"{result['seconds']:.1f} s")

    def _preview_failed(self, _seq, error):
        self.preview.set_busy('preview failed – see log')
        self.status_label.setText('Preview failed')
        self.log.log('Preview failed:\n' + error, 'error')

    # =============================================================== run
    def run_extraction(self):
        """Extract the lineaments of every checked file."""
        if self.runner.running:
            return
        paths = [p for p in self.files.checked_paths() if p in self.rasters]
        if not paths:
            return
        params = self.params_panel.params()
        separate = len(paths) == 1 or self.export_separately.isChecked()
        jobs, merged_out, merged_crs = [], None, None

        if len(paths) == 1:
            r = self.rasters[paths[0]]
            stem = os.path.splitext(r.name)[0]
            default = os.path.join(os.path.dirname(r.path), f'{stem}_lineaments.shp')
            path, _ = QFileDialog.getSaveFileName(self, 'Save lineaments as', default,
                                                  'Shapefile (*.shp)')
            if not path:
                return
            if not path.lower().endswith('.shp'):
                path += '.shp'
            jobs.append(dict(src=r.path, out_path=path, crs_wkt=r.crs_wkt))
        elif separate:
            folder = QFileDialog.getExistingDirectory(
                self, f'Folder for the {len(paths)} shapefiles', os.path.dirname(paths[0]))
            if not folder:
                return
            for p in paths:
                r = self.rasters[p]
                out = os.path.join(folder, f'{os.path.splitext(r.name)[0]}_lineaments.shp')
                jobs.append(dict(src=r.path, out_path=out, crs_wkt=r.crs_wkt))
            outs = [j['out_path'] for j in jobs]
            if len(set(o.lower() for o in outs)) < len(outs):
                QMessageBox.warning(self, 'Run extraction', 'Two checked files have the same name, '
                                    'so their shapefiles would overwrite each other. Rename one or '
                                    'uncheck it.')
                return
            exist = [o for o in outs if os.path.exists(o)]
            if exist and QMessageBox.question(
                    self, 'Run extraction', f'{len(exist)} shapefile(s) already exist in\n{folder}'
                    '\n\nOverwrite them?') != QMessageBox.Yes:
                return
        else:
            crs = {self.rasters[p].crs_label() for p in paths}
            if len(crs) > 1:
                QMessageBox.warning(self, 'Run extraction', 'The checked files have different '
                                    'coordinate systems (' + ', '.join(sorted(crs)) + ').\n\n'
                                    'Tick "Export SHP file separately", or check only files with '
                                    'the same coordinate system.')
                return
            default = os.path.join(os.path.dirname(paths[0]), 'merged_lineaments.shp')
            merged_out, _ = QFileDialog.getSaveFileName(self, 'Save the merged lineaments as',
                                                        default, 'Shapefile (*.shp)')
            if not merged_out:
                return
            if not merged_out.lower().endswith('.shp'):
                merged_out += '.shp'
            merged_crs = self.rasters[paths[0]].crs_wkt
            for p in paths:
                jobs.append(dict(src=p, out_path=None, crs_wkt=self.rasters[p].crs_wkt))

        if params.keep_intermediate:
            for j in jobs:
                stem = os.path.splitext(os.path.basename(j['src']))[0]
                j['keep_dir'] = (os.path.splitext(j['out_path'])[0] + '_intermediate' if j['out_path']
                                 else os.path.join(os.path.splitext(merged_out)[0] + '_intermediate',
                                                   stem))
            busy = [j['keep_dir'] for j in jobs if os.path.isdir(j['keep_dir'])
                    and os.listdir(j['keep_dir'])]
            if busy:
                QMessageBox.warning(self, 'Run extraction',
                                    'The folder for intermediate files is not empty:\n'
                                    + '\n'.join(busy) + '\n\nChoose another output name or empty '
                                    'the folder.')
                return

        self.result = None
        self.out_path = jobs[0]['out_path'] or merged_out
        for p in paths:
            self.file_results.pop(p, None)
        self.map.clear_lines()
        self.results.clear()
        self._run_started = time.perf_counter()
        self._run_jobs = jobs
        self._run_params = params
        self._run_merged = merged_out
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.eta_label.setText('')
        self.status_label.setText('Running…')
        target = merged_out or (jobs[0]['out_path'] if len(jobs) == 1
                                else os.path.dirname(jobs[0]['out_path']))
        self.log.log(f'Run started: {len(jobs)} file(s) → {target}\n'
                     + params.to_python(jobs[0]['src'], jobs[0]['out_path'] or merged_out), 'ok')
        self.runner.start_batch(jobs, params.to_dict(), merged_out, merged_crs)
        self._update_actions()

    def _run_file_started(self, i, n, path):
        self._file_index, self._file_count = i, n
        self._file_started = time.perf_counter()
        if n > 1:
            self.log.log(f'File {i + 1} of {n}: {path}', 'ok')
            self.status_label.setText(f'Running file {i + 1} of {n}: {os.path.basename(path)}')

    def cancel_run(self):
        if self.runner.running:
            self.runner.cancel()
            self.status_label.setText('Cancelling…')
            self.log.log('Cancelling…', 'warn')

    def _run_progress(self, done, total, tile_result):
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        if tile_result is not None:
            if not tile_result['ok']:
                self.log.log(f"Tile {tile_result['tile']} failed:\n{tile_result['error']}", 'error')
            elif tile_result['error']:
                self.log.log(f"Tile {tile_result['tile']}: {tile_result['error']}", 'warn')
        if done:
            n = getattr(self, '_file_count', 1)
            i = getattr(self, '_file_index', 0)
            el = time.perf_counter() - self._run_started
            file_el = time.perf_counter() - getattr(self, '_file_started', self._run_started)
            # remaining tiles of this file, plus the other files at the average time per file
            eta = file_el / done * (total - done)
            if n > 1:
                per_file = (el - file_el) / i if i else file_el / done * total
                eta += per_file * (n - i - 1)
            self.eta_label.setText(f'{_fmt(el)} elapsed, ETA {_fmt(eta)}')

    def _run_finished(self, batch):
        self.progress.setVisible(False)
        self.eta_label.setText('')
        params = self._run_params
        merged = batch.get('merged_out')
        ok = [f for f in batch['files'] if f['ok']]
        bad = [f for f in batch['files'] if not f['ok']]

        param_files = ({os.path.splitext(merged)[0] + '_params.json'} if merged else
                       {os.path.splitext(f['out_path'])[0] + '_params.json' for f in ok})
        for pf in sorted(param_files):
            try:
                params.save(pf)
            except OSError as e:
                self.log.log(f'Could not write {pf}: {e}', 'warn')

        total = 0
        for f in ok:
            out = merged or f['out_path']
            self.file_results[f['src']] = dict(res=f, out_path=out, params=params)
            failed = [t for t in f['tiles'] if not t['ok']]
            total += len(f['lines'])
            self.log.log(f"{os.path.basename(f['src'])}: {len(f['lines'])} lineaments, "
                         f"{len(f['tiles'])} tiles{f', {len(failed)} failed' if failed else ''}, "
                         f"{f['seconds']:.1f} s" + ('' if merged else f" → {out}"),
                         'warn' if failed else 'ok')
            if f.get('workdir'):
                self.log.log(f"Intermediate files kept in {f['workdir']}")
        for f in bad:
            self.log.log(f"{os.path.basename(f['src'])} failed:\n{f['error']}", 'error')
        self.log.log(f"Run finished: {total} lineaments from {len(ok)} of {len(batch['files'])} "
                     f"file(s), {batch['seconds']:.1f} s. Parameters saved to "
                     + ', '.join(sorted(param_files)), 'warn' if bad else 'ok')
        self.status_label.setText(f'{total} lineaments extracted'
                                  + (f' from {len(ok)} files' if len(batch['files']) > 1 else ''))

        # show the active file's result (or the first file of the run)
        if self.raster is not None and self.raster.path in self.file_results:
            self._activate_result(self.raster.path)
        elif ok:
            self.files.set_current(ok[0]['src'])
        self._show_result_lines()
        self.tabs.setCurrentWidget(self.results)
        self._update_actions()
        if bad:
            QMessageBox.warning(self, 'Run extraction', f'{len(bad)} of {len(batch["files"])} '
                                'file(s) failed:\n\n' + '\n'.join(os.path.basename(f['src'])
                                                                  for f in bad)
                                + '\n\nSee the log for details.')
        QApplication.alert(self)

    def _activate_result(self, path):
        stored = self.file_results[path]
        self.result = stored['res']
        self.out_path = stored['out_path']
        self.results.set_result(stored['res'], self.rasters[path], stored['params'],
                                stored['out_path'])

    def _run_failed(self, error):
        self.progress.setVisible(False)
        self.eta_label.setText('')
        self.status_label.setText('Run failed')
        self.log.log('Run failed:\n' + error, 'error')
        self._update_actions()
        QMessageBox.critical(self, 'Run extraction', 'The extraction failed.\n\n'
                             + error.strip().splitlines()[-1] + '\n\nSee the log for details.')

    def _run_cancelled(self):
        self.progress.setVisible(False)
        self.eta_label.setText('')
        self.status_label.setText('Run cancelled')
        self.log.log('Run cancelled; workers stopped and temporary files removed.', 'warn')
        self._update_actions()

    def export_csv(self):
        if not self.result or len(self.result['lines']) == 0:
            return
        default = os.path.splitext(self.out_path or 'lineaments.shp')[0]
        if self.raster is not None and self._run_merged_for(self.raster.path):
            default += '_' + os.path.splitext(self.raster.name)[0]   # merged run: one CSV per file
        default += '.csv'
        path, _ = QFileDialog.getSaveFileName(self, 'Export CSV', default, 'CSV (*.csv)')
        if path:
            self.result['lines'].to_csv(path, index=False)
            self.log.log(f'Exported {len(self.result["lines"])} lineaments to {path}', 'ok')

    def _run_merged_for(self, path):
        stored = self.file_results.get(path)
        return bool(stored and stored['out_path'] and stored['res'].get('out_path') is None)

    # ============================================================== misc
    def show_help(self):
        self.tabs.setCurrentWidget(self.help)
        self.help.scrollToAnchor('top')

    def about(self):
        self.about_box().exec_()

    # ============================================================ updates
    def _build_update_bar(self):
        bar = QFrame()
        bar.setObjectName('update_bar')
        bar.setStyleSheet('#update_bar { background: #e3f2fd; border-bottom: 1px solid #64b5f6; }'
                          '#update_bar QLabel { color: #0d47a1; }')
        self.update_text = QLabel()
        self.update_text.setTextFormat(Qt.RichText)
        self.update_download = QPushButton('Download')
        self.update_download.setIcon(self.style().standardIcon(QStyle.SP_ArrowDown))
        self.update_download.clicked.connect(lambda: self._open_url(self._release['download']
                                                                    or self._release['page']))
        notes = QPushButton('Release notes')
        notes.clicked.connect(lambda: self._open_url(self._release['page']))
        skip = QPushButton('Skip this version')
        skip.setToolTip('Do not show this version again at startup (Help > Check for updates… '
                        'still finds it)')
        skip.clicked.connect(self._skip_release)
        close = QToolButton()
        close.setText('✕')
        close.setAutoRaise(True)
        close.setToolTip('Hide until the next start')
        close.clicked.connect(lambda: bar.setVisible(False))
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(8, 4, 4, 4)
        lay.addWidget(self.update_text, 1)
        for w in (self.update_download, notes, skip, close):
            lay.addWidget(w)
        bar.setVisible(False)
        self._release = None
        self.update_checker = UpdateChecker(self)
        self.update_checker.available.connect(self._update_available)
        self.update_checker.up_to_date.connect(self._update_none)
        self.update_checker.failed.connect(self._update_failed)
        return bar

    def check_updates(self, manual=False):
        """Ask GitHub for the latest release. At startup only if enabled in the Help menu."""
        if not manual and (not self.act_auto_update.isChecked()
                           or os.environ.get('PYLINEAMENT_NO_UPDATE_CHECK')):
            return
        if manual:
            self.status_label.setText('Checking for updates…')
        self.update_checker.check(manual)

    def _update_available(self, rel, manual):
        if not manual and rel['version'] == self.settings.value('skip_version', '', type=str):
            return
        self._release = rel
        date = f" ({rel['published']})" if rel['published'] else ''
        self.update_text.setText(
            f"<b>Pylineament {rel['version']}</b> is available{date}. You have {__version__}. "
            f"<a href=\"{rel['page']}\">What's new</a>")
        self.update_text.setOpenExternalLinks(True)
        self.update_download.setToolTip(rel['download'] or rel['page'])
        self.update_bar.setVisible(True)
        self.log.log(f"Pylineament {rel['version']} is available: {rel['page']}", 'ok')
        if manual:
            self.status_label.setText(f"Pylineament {rel['version']} is available")

    def _update_none(self, rel, manual):
        if manual:
            self.status_label.setText('Pylineament is up to date')
            QMessageBox.information(self, 'Check for updates',
                                    f'Pylineament {__version__} is the latest version.')

    def _update_failed(self, error, manual):
        if manual:
            self.status_label.setText('Update check failed')
            QMessageBox.warning(self, 'Check for updates',
                                f'Could not reach GitHub:\n{error}\n\nReleases are listed at\n'
                                f'{RELEASES_PAGE}')

    def _skip_release(self):
        if self._release:
            self.settings.setValue('skip_version', self._release['version'])
        self.update_bar.setVisible(False)

    def _open_url(self, url):
        QDesktopServices.openUrl(QUrl(url))

    def about_box(self):
        v = __version__
        box = QMessageBox(self)
        box.setWindowTitle('About Pylineament')
        box.setTextFormat(Qt.RichText)
        box.setText(f'<h3>Pylineament {v}</h3>'
                    'Geological lineament extraction from digital elevation models.<br><br>'
                    'Developed at <b>Sedstrat-lab</b> – '
                    '<a href="https://sedstrat-lab.com">sedstrat-lab.com</a><br>'
                    'Open source (MIT licence) – '
                    '<a href="https://github.com/epokus/pylineament">github.com/epokus/pylineament</a>')
        logo = QPixmap(LOGO)
        if not logo.isNull():
            box.setIconPixmap(logo.scaledToWidth(180, Qt.SmoothTransformation))
        return box

    def dragEnterEvent(self, e):
        urls = e.mimeData().urls()
        if (any(u.isLocalFile() and u.toLocalFile().lower().endswith(RASTER_EXT) for u in urls)
                and not self.runner.running):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()
                 if u.isLocalFile() and u.toLocalFile().lower().endswith(RASTER_EXT)]
        self.add_files(paths)

    def closeEvent(self, e):
        if self.runner.running:
            ans = QMessageBox.question(self, 'Quit', 'An extraction is running. Cancel it and quit?')
            if ans != QMessageBox.Yes:
                e.ignore()
                return
            self.runner.cancel()
            self.runner.wait(15)
        self.preview_runner.shutdown()
        self._save_settings()
        e.accept()


def _fmt(s):
    s = int(round(s))
    return f'{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}' if s >= 3600 else f'{s // 60}:{s % 60:02d}'
