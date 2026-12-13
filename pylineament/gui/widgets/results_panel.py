import json
import os
import threading

import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices, QPainterPath, QPolygonF
from PyQt5.QtCore import QPointF
from PyQt5.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDoubleSpinBox,
                             QFormLayout, QGroupBox, QHBoxLayout,
                             QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget, QGraphicsPathItem)

from ..pipeline import line_stats
from ...scaling import mle_at, refit, scaling_summary

ROSE_BIN = 10  # degrees


SCALING_PLOTS = ['Cumulative length–frequency', 'Density distribution', 'Maximum likelihood',
                 'Box counting', 'Two-point correlation']
SCALING_KEYS = ['cumulative', 'density', 'mle', 'box_counting', 'correlation']
FIT_AXIS = ['length L', 'length L', 'L_min', 'box size', 'radius']
FIT_PEN = '#c0392b'
FIT_SIGN = dict(cumulative=('c', -1), density=('a', -1), box_counting=('D', -1),
                correlation=('D2', 1))
DATA_BRUSH, LEFT_BRUSH = '#2a5d8f', '#b0b0b0'


class ResultsPanel(QWidget):
    export_csv_requested = pyqtSignal()
    log_message = pyqtSignal(str, str)
    _scaling_done = pyqtSignal(int, object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.out_path = None

        self.summary = QFormLayout()
        self._fields = {}
        for key in ['Output', 'Lineaments', 'Total length', 'Mean length', 'Median length',
                    'Tiles', 'Run time', 'Parameters']:
            lab = QLabel('–')
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.summary.addRow(key, lab)
            self._fields[key] = lab

        self.open_folder = QPushButton('Open output folder')
        self.open_folder.clicked.connect(self._open_folder)
        self.export_csv = QPushButton('Export CSV…')
        self.export_csv.clicked.connect(self.export_csv_requested)
        for b in (self.open_folder, self.export_csv):
            b.setEnabled(False)

        box = QGroupBox('Summary')
        bl = QVBoxLayout(box)
        bl.addLayout(self.summary)
        row = QHBoxLayout()
        row.addWidget(self.open_folder)
        row.addWidget(self.export_csv)
        row.addStretch()
        bl.addLayout(row)
        bl.addStretch()

        self.rose = pg.PlotWidget(background='w', title='Rose diagram (azimuth, 10° bins)')
        self.rose.setAspectLocked(True)
        self.rose.hideAxis('left')
        self.rose.hideAxis('bottom')
        self.rose.setMouseEnabled(False, False)
        self.hist = pg.PlotWidget(background='w', title='Length distribution')
        self.hist.setLabel('left', 'count')
        self.hist.setMouseEnabled(False, False)

        # scaling statistics: table + one log-log plot chosen from a list
        self.scaling_table = QTableWidget(0, 5)
        self.scaling_table.setHorizontalHeaderLabels(
            ['Approach', 'Measures', 'Value', '95 % range / fit quality', 'Fit range'])
        self.scaling_table.verticalHeader().setVisible(False)
        self.scaling_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.scaling_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.scaling_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.scaling_table.horizontalHeader().setStretchLastSection(True)
        self.scaling_table.currentCellChanged.connect(self._table_row_changed)
        self.scaling_note = QLabel('')
        self.scaling_note.setWordWrap(True)
        self.scaling_note.setStyleSheet('color:#606060')
        sbox = QGroupBox('Scaling statistics (Bonnet et al. 2001; Clauset et al. 2009)')
        sl = QVBoxLayout(sbox)
        sl.addWidget(self.scaling_table, 1)
        sl.addWidget(self.scaling_note)

        self.scaling_choice = QComboBox()
        self.scaling_choice.addItems(SCALING_PLOTS)
        self.scaling_choice.currentIndexChanged.connect(self._method_changed)
        self.scaling_plot = pg.PlotWidget(background='w')
        self.scaling_plot.setLogMode(True, True)
        self.scaling_plot.showGrid(True, True, 0.2)
        self.scaling_plot.addLegend(offset=(-10, 10))
        pbox = QWidget()
        pl = QVBoxLayout(pbox)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(self.scaling_choice)
        pl.addWidget(self.scaling_plot, 1)

        # fit range: points outside it are grey and not used in the fit
        self.fit_lo, self.fit_hi = QDoubleSpinBox(), QDoubleSpinBox()
        for sb in (self.fit_lo, self.fit_hi):
            sb.setDecimals(4)
            sb.setRange(0, 1e9)
            sb.setKeyboardTracking(False)
            sb.setMinimumWidth(90)
            sb.editingFinished.connect(self._fit_range_edited)
        self.fit_lo_label, self.fit_hi_label = QLabel('Fit from'), QLabel('to')
        self.fit_recalc = QPushButton('Recalculate')
        self.fit_recalc.setToolTip('Redo the regression with the fit range set by the handles or '
                                   'the boxes')
        self.fit_recalc.clicked.connect(self._recalculate)
        self.fit_auto = QPushButton('Auto')
        self.fit_auto.setToolTip('Restore the default fit range and recalculate')
        self.fit_auto.clicked.connect(self._fit_range_auto)
        fr = QHBoxLayout()
        for w in (self.fit_lo_label, self.fit_lo, self.fit_hi_label, self.fit_hi, self.fit_recalc,
                  self.fit_auto):
            fr.addWidget(w)
        fr.addStretch()
        self.fit_rule = QLabel('')
        self.fit_rule.setWordWrap(True)
        self.fit_rule.setStyleSheet('color:#606060')
        pl.addLayout(fr)
        pl.addWidget(self.fit_rule)
        self._set_fit_enabled(False)

        top = QHBoxLayout()
        top.addWidget(box, 1)
        top.addWidget(self.rose, 1)
        top.addWidget(self.hist, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(sbox, 3)
        bottom.addWidget(pbox, 2)
        lay = QVBoxLayout(self)
        lay.addLayout(top, 1)
        lay.addLayout(bottom, 1)

        self._scaling = None
        self._pending = None  # fit range (lo, hi) chosen but not yet recalculated
        self._scaling_seq = 0
        self._units = ''
        self._scaling_done.connect(self._on_scaling)
        self.clear()

    def clear(self):
        for lab in self._fields.values():
            lab.setText('–')
        self.rose.clear()
        self.hist.clear()
        self._scaling_seq += 1  # drop results of a computation still running
        self._scaling = None
        self._pending = None
        self.scaling_table.setRowCount(0)
        self.scaling_note.setText('')
        self.scaling_plot.clear()
        self.fit_rule.setText('')
        self._set_fit_enabled(False)
        self.out_path = None
        for b in (self.open_folder, self.export_csv):
            b.setEnabled(False)

    def set_result(self, res, raster, params, out_path):
        self.clear()
        self.out_path = out_path
        lines = res['lines']
        az, length = line_stats(lines, raster.is_geographic)
        units = 'km' if raster.is_geographic else raster.units()
        if units == 'm':
            length, units = length / 1000.0, 'km'
        f = self._fields
        f['Output'].setText(os.path.basename(out_path) if out_path else '(not saved)')
        f['Output'].setToolTip(out_path or '')
        f['Lineaments'].setText(str(len(lines)))
        if len(lines):
            f['Total length'].setText(f'{length.sum():,.2f} {units}')
            f['Mean length'].setText(f'{length.mean():,.3f} {units}')
            f['Median length'].setText(f'{np.median(length):,.3f} {units}')
        failed = [t for t in res['tiles'] if not t['ok']]
        f['Tiles'].setText(f"{len(res['tiles'])} processed"
                           + (f', <span style="color:#d62728">{len(failed)} failed (see log)</span>'
                              if failed else ''))
        f['Run time'].setText(f"{res['seconds']:.1f} s")
        items = [f'{k}={v}' for k, v in params.to_dict().items()]
        f['Parameters'].setText('\n'.join(', '.join(items[i:i + 3]) for i in range(0, len(items), 3)))
        self.open_folder.setEnabled(bool(out_path))
        self.export_csv.setEnabled(len(lines) > 0)
        self._draw_rose(az)
        self._draw_hist(length, units)
        self._start_scaling(lines, raster)

    # ------------------------------------------------------------ scaling statistics
    def _start_scaling(self, lines, raster):
        if len(lines) < 10:
            self.scaling_note.setText('Scaling statistics need at least 10 lineaments.')
            return
        if raster.is_geographic:
            scale, units = 1.0, 'km'
            lat = np.radians(raster.y_top - raster.height * raster.resy / 2)
            area = (raster.width * raster.resx * 111.320 * np.cos(lat)
                    * raster.height * raster.resy * 110.574)
        else:
            units = raster.units()
            scale = 0.001 if units == 'm' else 1.0
            units = 'km' if units == 'm' else units
            area = raster.width * raster.resx * raster.height * raster.resy * scale ** 2
        self._units = units
        seq = self._scaling_seq
        self.scaling_note.setText('Computing scaling statistics…')
        data = lines[['min_x', 'max_x', 'min_y', 'max_y']].copy()
        geo = raster.is_geographic

        def work():
            try:
                res = scaling_summary(data, geographic=geo, scale=scale, area=area)
                self._scaling_done.emit(seq, res, '')
            except Exception as e:  # noqa: BLE001 - reported in the panel, never fatal
                self._scaling_done.emit(seq, None, f'{type(e).__name__}: {e}')

        threading.Thread(target=work, daemon=True).start()

    def _on_scaling(self, seq, res, error):
        if seq != self._scaling_seq:
            return
        if res is None:
            self.scaling_note.setText(f'Scaling statistics could not be computed: {error}')
            return
        self._scaling = res
        self._fill_scaling_table(res)
        self._set_fit_enabled(True)
        self._draw_scaling()
        self._save_scaling(log=True)

    def _save_scaling(self, log=False):
        if not self.out_path or self._scaling is None:
            return
        path = os.path.splitext(self.out_path)[0] + '_scaling.json'
        data = {k: v for k, v in self._scaling.items() if k != 'lengths'}
        try:
            with open(path, 'w') as f:
                json.dump(dict(data, units=self._units), f, indent=1, default=float)
            if log:
                self.log_message.emit(f'Scaling statistics saved to {path}', 'ok')
        except OSError as e:
            self.log_message.emit(f'Could not write {path}: {e}', 'warn')

    # ------------------------------------------------------------ fit range
    def _set_fit_enabled(self, on):
        for w in (self.fit_lo, self.fit_hi, self.fit_auto):
            w.setEnabled(on)
        pending = getattr(self, '_pending', None) is not None
        self.fit_recalc.setEnabled(on and pending)
        self.fit_recalc.setStyleSheet('font-weight:bold' if pending else '')

    def _set_pending(self, lo, hi):
        """Store a new fit range and preview it (points recoloured, handles moved); the
        regression is redone only by Recalculate."""
        self._pending = (lo, hi)
        self._draw_scaling()
        self._set_fit_enabled(True)

    def _method_changed(self, *_):
        self._pending = None  # an unapplied range belongs to the method that was on display
        self._draw_scaling()
        self._set_fit_enabled(self._scaling is not None)

    def _recalculate(self):
        if self._pending is not None:
            lo, hi = self._pending
            self._apply_fit(lo, hi)

    def _sync_fit_controls(self):
        """Show the fit range and rule of the method on display."""
        r = self._scaling
        if r is None:
            return
        k = self.scaling_choice.currentIndex()
        d = r[SCALING_KEYS[k]]
        is_mle = SCALING_KEYS[k] == 'mle'
        if self._pending is not None:
            lo, hi = self._pending
        else:
            lo, hi = (d['lmin'], 0) if is_mle else (d['lo'], d['hi'])
        for sb, v in ((self.fit_lo, lo), (self.fit_hi, 0 if is_mle else hi)):
            sb.blockSignals(True)
            sb.setValue(v if np.isfinite(v) else 0)
            sb.blockSignals(False)
            sb.setSuffix(f' {self._units}')
        self.fit_lo_label.setText('L_min' if is_mle else f'Fit {FIT_AXIS[k]} from')
        self.fit_hi_label.setVisible(not is_mle)
        self.fit_hi.setVisible(not is_mle)
        pending = ('<span style="color:#c0392b"><b>Fit range changed: press Recalculate.</b>'
                   '</span> ' if self._pending is not None else '')
        self.fit_rule.setText(pending + '<b>Grey points are left out of the fit.</b> '
                              'Default (Auto): ' + d['rule'] + '.')

    def _apply_fit(self, lo, hi):
        r = self._scaling
        if r is None:
            return
        key = SCALING_KEYS[self.scaling_choice.currentIndex()]
        if key == 'mle':
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                d = r['mle']
                r['mle'] = mle_at(r['lengths'], d['auto_lmin'] if lo is None else lo,
                                  auto_lmin=d['auto_lmin'])
            finally:
                QApplication.restoreOverrideCursor()
        else:
            r[key] = refit(r[key], key, lo, hi)
        self._pending = None
        self._fill_scaling_table(r)
        self._draw_scaling()
        self._set_fit_enabled(True)
        self._save_scaling()

    def _fit_range_edited(self):
        lo, hi = self.fit_lo.value(), self.fit_hi.value()
        key = SCALING_KEYS[self.scaling_choice.currentIndex()]
        d = self._scaling[key] if self._scaling else None
        if d is None or lo <= 0:
            return
        cur = self._pending or ((d['lmin'], None) if key == 'mle' else (d['lo'], d['hi']))
        if key == 'mle':
            if abs(lo - cur[0]) > 1e-9:
                self._set_pending(lo, None)
        elif hi > lo and (abs(lo - cur[0]) > 1e-9 or abs(hi - cur[1]) > 1e-9):
            self._set_pending(lo, hi)

    def _fit_range_auto(self):
        self._apply_fit(None, None)

    def _fill_scaling_table(self, r):
        u = self._units
        cu, de, ml = r['cumulative'], r['density'], r['mle']
        bx, co = r['box_counting'], r['correlation']

        def rng(d):
            if not np.isfinite(d.get('fit_from', np.nan)):
                return '–'
            custom = abs(d['lo'] - d['auto_from']) > 1e-9 or abs(d['hi'] - d['auto_to']) > 1e-9
            return (f"{d['fit_from']:.3g}–{d['fit_to']:.3g} {u}, {d['points']} points"
                    + (' (custom)' if custom else ''))

        mcustom = ' (custom)' if abs(ml['lmin'] - ml['auto_lmin']) > 1e-9 else ''
        rows = [
            ('Cumulative length–frequency', 'length exponent c of N(>L) ∝ L^−c',
             f"c = {cu['c']:.2f}", f"R² = {cu['R2']:.3f}", rng(cu)),
            ('Density distribution', 'length exponent a of n(L) ∝ L^−a',
             f"a = {de['a']:.2f}  (c ≈ {de['a'] - 1:.2f})", f"R² = {de['R2']:.3f}", rng(de)),
            ('Maximum likelihood', 'length exponent a above L_min',
             f"a = {ml['a']:.2f}  (c ≈ {ml['c']:.2f})",
             f"{ml['ci95'][0]:.2f}–{ml['ci95'][1]:.2f}; KS = {ml['ks']:.3f}",
             f"L ≥ {ml['lmin']:.3g} {u}, {ml['n_tail']} lines{mcustom}"),
            ('Box counting', 'fractal dimension D of the network',
             f"D = {bx['D']:.2f}", f"R² = {bx['R2']:.3f}", rng(bx)),
            ('Two-point correlation', 'correlation dimension D₂ of centres',
             f"D₂ = {co['D2']:.2f}", f"R² = {co['R2']:.3f}", rng(co)),
            ('Intensity P20', 'lineaments per unit area', f"{r['P20']:.4g} /{u}²",
             f"{r['n']} lines / {r['area']:.4g} {u}²", '–'),
            ('Intensity P21', 'length per unit area', f"{r['P21']:.4g} {u}/{u}²",
             f"{r['total_length']:.4g} {u} / {r['area']:.4g} {u}²", '–'),
        ]
        self.scaling_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                it = QTableWidgetItem(text.replace('nan', '–'))
                if j == 2:
                    fnt = it.font()
                    fnt.setBold(True)
                    it.setFont(fnt)
                self.scaling_table.setItem(i, j, it)
        ks = ml['ks']
        fit = ('passes' if ks < 0.05 else 'is marginal for' if ks < 0.1 else 'fails')
        self.scaling_note.setText(
            f'Length exponents (rows 1–3) can take any positive value; for a power law a = c + 1. '
            f'D and D₂ describe how the network fills the map and lie between 1 and 2. '
            f'The power-law model {fit} the KS check (KS = {ks:.3f}; a good power law has a '
            f'few hundredths). Area = raster extent, including NoData.')

    def _table_row_changed(self, row, *_):
        if 0 <= row < len(SCALING_PLOTS):
            self.scaling_choice.setCurrentIndex(row)

    def _draw_scaling(self, *_):
        p = self.scaling_plot
        p.clear()
        r = self._scaling
        if r is None:
            return
        u = self._units
        k = self.scaling_choice.currentIndex()
        self._sync_fit_controls()

        pend = self._pending

        def scatter(x, y, used, name):
            x, y, used = np.asarray(x), np.asarray(y), np.asarray(used, bool)
            if pend is not None:  # preview of the range not yet recalculated
                used = (x >= pend[0] * 0.999) & (x <= pend[1] * 1.001)
            ok = (x > 0) & (y > 0)
            for m, brush, nm in ((used & ok, DATA_BRUSH, name), (~used & ok, LEFT_BRUSH, 'left out')):
                if m.any():
                    p.plot(x[m], y[m], pen=None, symbol='o', symbolSize=7, symbolBrush=brush,
                           symbolPen=None, name=nm)

        def fitline(x, slope, icpt, name):
            x = np.asarray([v for v in x if v > 0])
            if len(x) and np.isfinite(slope):
                p.plot(x, 10 ** (icpt + slope * np.log10(x)), pen=pg.mkPen(FIT_PEN, width=2),
                       name=name)

        if k == 0:
            d = r['cumulative']
            scatter(d['L'], d['N'], d['used'], 'N(>L)')
            fitline([d.get('fit_from', 0), d.get('fit_to', 0)], -d['c'], d.get('intercept', 0),
                    f"c = {d['c']:.2f}")
            p.setLabel('bottom', f'length L ({u})')
            p.setLabel('left', 'N(>L)')
        elif k == 1:
            d = r['density']
            scatter(d['L'], d['n'], d['used'], 'n(L)')
            fitline([d.get('fit_from', 0), d.get('fit_to', 0)], -d['a'], d.get('intercept', 0),
                    f"a = {d['a']:.2f}")
            p.setLabel('bottom', f'length L ({u})')
            p.setLabel('left', f'n(L)  (per {u} per {u}²)')
        elif k == 2:
            d = r['mle']
            if d.get('below_L'):
                p.plot(d['below_L'], d['below_frac'], pen=pg.mkPen(LEFT_BRUSH, width=2),
                       name='below L_min (left out)')
            if 'ccdf_L' in d:
                n, nt = r['n'], d['n_tail']
                p.plot(d['ccdf_L'], np.asarray(d['ccdf']) * nt / n,
                       pen=pg.mkPen(DATA_BRUSH, width=2), name='data: fraction longer than L')
                p.plot(d['ccdf_L'], np.asarray(d['model']) * nt / n,
                       pen=pg.mkPen(FIT_PEN, width=2, style=Qt.DashLine),
                       name=f"model a = {d['a']:.2f}, KS = {d['ks']:.3f}")
            p.setLabel('bottom', f'length L ({u}); fit uses L ≥ L_min = {d["lmin"]:.3g} {u}')
            p.setLabel('left', 'fraction of lineaments longer than L')
        elif k == 3:
            d = r['box_counting']
            scatter(d['sizes'], d['counts'], d['used'], 'boxes hit')
            fitline([d.get('fit_from', 0), d.get('fit_to', 0)], -d['D'], d.get('intercept', 0),
                    f"D = {d['D']:.2f}")
            p.setLabel('bottom', f'box size s ({u})')
            p.setLabel('left', 'N(boxes)')
        else:
            d = r['correlation']
            scatter(d['r'], d['C'], d['used'], 'C(r)')
            fitline([d.get('fit_from', 0), d.get('fit_to', 0)], d['D2'], d.get('intercept', 0),
                    f"D₂ = {d['D2']:.2f}")
            p.setLabel('bottom', f'radius r ({u})')
            p.setLabel('left', 'C(r), fraction of pairs closer than r')
        p.autoRange()
        self._add_handles()

    # ------------------------------------------------------------ draggable fit ends
    def _add_handles(self):
        """Draggable handles at both ends of the fit line (at L_min for maximum likelihood)."""
        r = self._scaling
        key = SCALING_KEYS[self.scaling_choice.currentIndex()]
        d = r[key]
        pend = self._pending
        if key == 'mle':
            lmin = pend[0] if pend else d['lmin']
            if not np.isfinite(lmin):
                return
            frac = float(np.mean(r['lengths'] >= lmin))
            if frac == 0:
                return
            ends = [('lo', lmin, frac)]
        else:
            from ...scaling import FITS
            lo, hi = pend if pend else (d.get('fit_from', np.nan), d.get('fit_to', np.nan))
            if not (np.isfinite(lo) and np.isfinite(hi)):
                return
            vk, sign = FIT_SIGN[key]
            if 'intercept' in d and np.isfinite(d[vk]):
                def yat(x):
                    return 10 ** (d['intercept'] + sign * d[vk] * np.log10(x))
            else:  # no fit yet: put the handles on the data curve
                xs, ys = np.asarray(d[FITS[key][0]], float), np.asarray(d[FITS[key][1]], float)
                ok = (xs > 0) & (ys > 0)

                def yat(x):
                    return 10 ** np.interp(np.log10(x), np.log10(xs[ok]), np.log10(ys[ok]))
            ends = [('lo', lo, yat(lo)), ('hi', hi, yat(hi))]
        u = self._units
        for which, x, y in ends:
            h = pg.TargetItem(pos=(np.log10(x), np.log10(y)), size=14, symbol='o', movable=True,
                              pen=pg.mkPen(FIT_PEN, width=2), brush=pg.mkBrush('#ffffffcc'),
                              hoverPen=pg.mkPen('#000000', width=2),
                              label=lambda lx, ly: f'{10 ** lx:.3g} {u}',
                              labelOpts=dict(color='#404040', offset=(0, -18)))
            h.setToolTip('Drag to change the fit range')
            h.setZValue(20)
            h.sigPositionChanged.connect(lambda item, w=which: self._handle_moving(item, w))
            h.sigPositionChangeFinished.connect(lambda item, w=which: self._handle_dropped(item, w))
            self.scaling_plot.addItem(h)

    def _handle_moving(self, item, which):
        sb = self.fit_lo if which == 'lo' else self.fit_hi
        sb.blockSignals(True)
        sb.setValue(10 ** item.pos().x())
        sb.blockSignals(False)

    def _snap(self, key, x):
        """Nearest data x (log distance): a class, box size, radius or, for L_min, a length."""
        r = self._scaling
        if key == 'mle':
            xs = np.unique(r['lengths'])
        else:
            from ...scaling import FITS
            xs = np.asarray(r[key][FITS[key][0]], float)
            xs = xs[xs > 0]
        return float(xs[np.argmin(np.abs(np.log10(xs) - np.log10(x)))])

    def _handle_dropped(self, item, which):
        r = self._scaling
        if r is None:
            return
        key = SCALING_KEYS[self.scaling_choice.currentIndex()]
        x = self._snap(key, 10 ** item.pos().x())
        if key == 'mle':
            lo, hi = x, None
        else:
            d = r[key]
            cur = self._pending or (d.get('fit_from', d['lo']), d.get('fit_to', d['hi']))
            lo, hi = (x, cur[1]) if which == 'lo' else (cur[0], x)
            if lo > hi:
                lo, hi = hi, lo
        # preview after the drag event has returned (the redraw removes the handle)
        QTimer.singleShot(0, lambda: self._set_pending(lo, hi))

    def _draw_rose(self, az):
        if len(az) == 0:
            return
        bins = np.arange(0, 180 + ROSE_BIN, ROSE_BIN)
        counts, _ = np.histogram(az, bins=bins)
        rmax = counts.max() or 1
        path = QPainterPath()
        for i, c in enumerate(counts):
            if c == 0:
                continue
            r = c / rmax
            for offset in (0, 180):  # lineaments are axial: draw both directions
                a0 = np.radians(bins[i] + offset)
                a1 = np.radians(bins[i + 1] + offset)
                t = np.linspace(a0, a1, 8)
                pts = [QPointF(0, 0)] + [QPointF(r * np.sin(a), r * np.cos(a)) for a in t]
                path.addPolygon(QPolygonF(pts))
                path.closeSubpath()
        item = QGraphicsPathItem(path)
        item.setPen(pg.mkPen('#8b1a1a', width=1))
        item.setBrush(pg.mkBrush('#e0525288'))
        for frac in (0.25, 0.5, 0.75, 1.0):
            circle = pg.QtWidgets.QGraphicsEllipseItem(-frac, -frac, 2 * frac, 2 * frac)
            circle.setPen(pg.mkPen('#c0c0c0', width=1))
            self.rose.addItem(circle)
        self.rose.addItem(pg.PlotDataItem([-1, 1], [0, 0], pen=pg.mkPen('#c0c0c0')))
        self.rose.addItem(pg.PlotDataItem([0, 0], [-1, 1], pen=pg.mkPen('#c0c0c0')))
        for text, x, y in (('N', 0, 1.12), ('E', 1.12, 0), ('S', 0, -1.12), ('W', -1.12, 0)):
            lab = pg.TextItem(text, color='#404040', anchor=(0.5, 0.5))
            lab.setPos(x, y)
            self.rose.addItem(lab)
        self.rose.addItem(item)
        mx = pg.TextItem(f'outer ring = {rmax}', color='#606060', anchor=(1, 1))
        mx.setPos(1.2, -1.2)
        self.rose.addItem(mx)
        self.rose.setRange(xRange=(-1.25, 1.25), yRange=(-1.25, 1.25), padding=0)

    def _draw_hist(self, length, units):
        if len(length) == 0:
            return
        counts, edges = np.histogram(length, bins=min(40, max(5, len(length) // 5)))
        self.hist.addItem(pg.BarGraphItem(x0=edges[:-1], x1=edges[1:], height=counts,
                                          brush='#4a90d9', pen=pg.mkPen('#2a5d8f')))
        self.hist.setLabel('bottom', f'length ({units})')

    def _open_folder(self):
        if self.out_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.out_path)))
