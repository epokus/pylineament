import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import QRectF, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..style import default_style
from .common import (MapPlot, colorize, display_hillshade, make_pen, palette_lut, palette_pixmap,
                     path_item, rects_path, segments_path)

MAX_LABELS = 400


class MapView(QWidget):
    """Overview: background of every shown (checked) raster, tile grid and selected tile of the
    active raster, preview lines and extracted lines."""

    tile_clicked = pyqtSignal(float, float)
    hovered = pyqtSignal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.raster = None      # active raster (tile grid, selection)
        self.rasters = []       # rasters drawn as background (the checked files)
        self._images = {}       # path -> ImageItem
        self._labels = []
        self._bg_cache = {}
        self._topo = default_style()['topo']

        self.background = QComboBox()
        self.background.addItems(['Hillshade', 'Elevation', 'Elevation + hillshade'])
        self.background.setCurrentText('Elevation + hillshade')
        self.background.setToolTip('Palette, elevation range and hillshade opacity are set in the '
                                   'Style tab (Topography).')
        self.background.currentIndexChanged.connect(self._draw_background)
        self.legend_bar = QLabel()
        self.legend_text = QLabel()
        self.legend = QWidget()
        ll = QHBoxLayout(self.legend)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.legend_bar)
        ll.addWidget(self.legend_text)
        self.legend.setVisible(False)
        self.show_grid = QCheckBox('Tile grid')
        self.show_grid.setChecked(True)
        self.show_grid.toggled.connect(self._toggle_grid)
        self.show_preview = QCheckBox('Show preview lines')
        self.show_preview.setChecked(True)
        self.show_preview.setToolTip('Final lines of the last tile preview')
        self.show_preview.toggled.connect(self._update_visibility)
        self.show_lines = QCheckBox('Extracted lineaments')
        self.show_lines.setChecked(True)
        self.show_lines.setToolTip('Result of the last full extraction')
        self.show_lines.toggled.connect(self._update_visibility)
        self.info = QLabel('')
        self.stale = QLabel('⚠ preview lines out of date')
        self.stale.setToolTip('Parameters changed since the last tile preview. Refresh the '
                              'preview (F5) to update the preview lines.')
        self.stale.setStyleSheet('color: #c77700; font-weight: bold;')
        self.stale.setVisible(False)

        bar = QHBoxLayout()
        bar.addWidget(QLabel('Background'))
        bar.addWidget(self.background)
        bar.addWidget(self.legend)
        bar.addSpacing(12)
        bar.addWidget(self.show_grid)
        bar.addWidget(self.show_preview)
        bar.addWidget(self.show_lines)
        bar.addSpacing(12)
        bar.addWidget(self.stale)
        bar.addStretch()
        bar.addWidget(self.info)

        self.plot = MapPlot()
        self.plot.clicked.connect(self.tile_clicked)
        self.plot.hovered.connect(self.hovered)
        self.grid = path_item(1)
        self.selected = path_item(4)
        self.lines = path_item(2)
        self.preview_lines = path_item(3)
        for it in (self.grid, self.selected, self.lines, self.preview_lines):
            self.plot.addItem(it, ignoreBounds=True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(bar)
        lay.addWidget(self.plot)

        self.placeholder = pg.TextItem('Open a DEM (File > Open, Ctrl+O, or drop a file here).\n'
                                       'New here? See the How to use tab (F1).',
                                       color='#c8c8c8', anchor=(0.5, 0.5))
        self.plot.addItem(self.placeholder, ignoreBounds=True)
        self.apply_style(default_style())

    # ------------------------------------------------------------------ raster
    def set_raster(self, raster):
        """Make raster the active one (tile grid and selection are drawn on it)."""
        self.raster = raster
        self._update_placeholder()
        self.clear_preview_lines()
        if raster is None:
            self.grid.setPath(rects_path([]))
            self.selected.setPath(rects_path([]))
            self.set_tiles([])
        self._draw_background()

    def set_rasters(self, rasters, fit=True):
        """Rasters drawn as background (the checked files)."""
        old = {r.path for r in self.rasters}
        self.rasters = list(rasters)
        new = {r.path for r in self.rasters}
        for path in old - new:
            item = self._images.pop(path, None)
            if item is not None:
                self.plot.removeItem(item)
            self._bg_cache.pop(path, None)
        self._update_placeholder()
        first = self.rasters[0] if self.rasters else self.raster
        self.plot.set_geographic(None)
        if first is not None and first.is_geographic:
            x, y, w, h = first.map_rect()
            self.plot.set_geographic(y + h / 2)
        self._draw_background()
        if fit and (new - old or not old):
            self.fit()

    def fit(self):
        rects = [r.map_rect() for r in self.rasters] or ([self.raster.map_rect()] if self.raster else [])
        if not rects:
            return
        x0 = min(x for x, y, w, h in rects)
        y0 = min(y for x, y, w, h in rects)
        x1 = max(x + w for x, y, w, h in rects)
        y1 = max(y + h for x, y, w, h in rects)
        self.plot.setRange(xRange=(x0, x1), yRange=(y0, y1), padding=0.03)

    def _update_placeholder(self):
        empty = not self.rasters and self.raster is None
        if empty and self.placeholder.scene() is None:
            self.plot.addItem(self.placeholder, ignoreBounds=True)
        elif not empty and self.placeholder.scene() is not None:
            self.plot.removeItem(self.placeholder)

    def _hillshade(self, r):
        key = (r.path, 'hs')
        if key not in self._bg_cache:
            self._bg_cache[key] = display_hillshade(r.display, 315, 45, 1.0)
        return self._bg_cache[key]

    def _image_item(self, path):
        item = self._images.get(path)
        if item is None:
            item = pg.ImageItem()
            item.setZValue(-10)
            self.plot.addItem(item)
            self._images[path] = item
        return item

    def _draw_background(self):
        self.plot.image.clear()
        mode = self.background.currentText()
        elevation = mode != 'Hillshade'
        self.legend.setVisible(elevation and bool(self.rasters))
        t = self._topo
        lut = palette_lut(t['palette'], t['reverse'])
        for r in self.rasters:
            item = self._image_item(r.path)
            if not elevation:
                data, levels = self._hillshade(r), (0.0, 255.0)
                item.setImage(np.ascontiguousarray(data[::-1]), autoLevels=False, levels=levels)
                item.setLookupTable(None)
            else:
                shade = self._hillshade(r) if mode == 'Elevation + hillshade' else None
                rgba = colorize(r.display, t['vmin'], t['vmax'], lut, shade, t['hs_opacity'])
                item.setLookupTable(None)
                item.setImage(np.ascontiguousarray(rgba[::-1]), autoLevels=False, levels=(0, 255))
            item.setRect(QRectF(*r.map_rect()))
        if elevation and self.rasters:
            unit = 'm' if self.rasters[0].georeferenced else ''
            self.legend_bar.setPixmap(palette_pixmap(t['palette'], t['reverse'], 120, 12))
            self.legend_text.setText(f"{t['vmin']:.6g} – {t['vmax']:.6g} {unit}")
        self.plot.viewport().update()

    # ------------------------------------------------------------------- grid
    def set_tiles(self, tiles):
        for lab in self._labels:
            self.plot.removeItem(lab)
        self._labels = []
        rects = [self.raster.tile_rect(t) for t in tiles] if self.raster is not None else []
        self.grid.setPath(rects_path(rects))
        if len(tiles) <= MAX_LABELS:
            for t, (x, y, w, h) in zip(tiles, rects):
                lab = pg.TextItem(str(t.n), color='#ffd400', anchor=(0.5, 0.5),
                                  fill=pg.mkBrush(0, 0, 0, 110))
                lab.setFont(QFont('Segoe UI', 10, QFont.Bold))
                lab.setPos(x + w / 2, y + h / 2)
                lab.setZValue(1)
                lab.setVisible(self.show_grid.isChecked())
                self.plot.addItem(lab, ignoreBounds=True)
                self._labels.append(lab)
        self.info.setText(f'{len(tiles)} tiles' if tiles else '')

    def _toggle_grid(self, on):
        self.grid.setVisible(on)
        for lab in self._labels:
            lab.setVisible(on)
        self.plot.viewport().update()

    def set_selected(self, tile):
        self.selected.setPath(rects_path([self.raster.tile_rect(tile)]
                                         if tile and self.raster is not None else []))

    # ------------------------------------------------------------------ lines
    def set_lines(self, lines):
        self.lines.setPath(_lines_path(lines))
        self._update_visibility()

    def clear_lines(self):
        self.lines.setPath(segments_path([], [], [], []))
        self.plot.viewport().update()

    def set_preview_lines(self, lines):
        self.preview_lines.setPath(_lines_path(lines))
        self._update_visibility()

    def clear_preview_lines(self):
        self.preview_lines.setPath(segments_path([], [], [], []))
        self.plot.viewport().update()

    def set_preview_stale(self, stale):
        self.stale.setVisible(stale)

    def _update_visibility(self):
        self.lines.setVisible(self.show_lines.isChecked())
        self.preview_lines.setVisible(self.show_preview.isChecked())
        self.plot.viewport().update()

    # ------------------------------------------------------------------ style
    def apply_style(self, style):
        self.grid.setPen(make_pen(style['grid']))
        self.selected.setPen(make_pen(style['selected']))
        self.lines.setPen(make_pen(style['result']))
        self.preview_lines.setPen(make_pen(style['preview_overview']))
        if style['topo'] != self._topo:
            self._topo = dict(style['topo'])
            self._draw_background()
        self.plot.viewport().update()


def _lines_path(lines):
    return segments_path(lines['min_x'].values, lines['min_y'].values,
                         lines['max_x'].values, lines['max_y'].values)
