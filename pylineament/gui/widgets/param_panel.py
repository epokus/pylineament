from PyQt5.QtCore import pyqtSignal
from PyQt5.QtGui import QDoubleValidator
from PyQt5.QtWidgets import (QAbstractSpinBox, QCheckBox, QComboBox, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from ..params import AZIMUTH_SETS, CLUSTERINGS, EDGE_METHODS, LINE_FITS, SPECS, Params, convert_cutoff
from .spinbox import DoubleSpinBox, SpinBox

# parameters that change the tile preview (n_jobs and keep_intermediate only affect a full run)
PREVIEW_PARAMS = {'split_size', 'downscale', 'z_multip', 'eps', 'thresh', 'min_dist', 'seg_len',
                  'line_fit', 'azimuths', 'edge_method', 'edge_cutoff', 'elev_limit'}


class ParamPanel(QWidget):
    changed = pyqtSignal(str)          # name of the parameter that changed
    save_requested = pyqtSignal()
    load_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._editors = {}
        self._quiet = False

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        for name, (label, lo, hi, step, decimals, tip) in SPECS.items():
            if decimals is None:
                ed = SpinBox()
                ed.valueChanged.connect(lambda _v, n=name: self._emit(n))
            else:
                ed = DoubleSpinBox()
                ed.setDecimals(decimals)
                ed.setStepType(QAbstractSpinBox.AdaptiveDecimalStepType)
                ed.valueChanged.connect(lambda _v, n=name: self._emit(n))
            ed.setRange(lo, hi)
            ed.setSingleStep(step)
            ed.setKeyboardTracking(False)  # emit when editing is finished, not on every keystroke
            ed.setToolTip(tip)
            lab = QLabel(label)
            lab.setToolTip(tip)
            form.addRow(lab, ed)
            self._editors[name] = ed
            if name == 'split_size':
                self._add_clustering(form)
            if name == 'z_multip':
                self._add_edge(form)
                self._add_elev(form)
            if name == 'seg_len':
                self._add_line_fit(form)
                self._add_azimuths(form)

        self.keep = QCheckBox('Keep intermediate files')
        self.keep.setToolTip('Keep the intermediate files (edge points per tile and azimuth with '
                             'global clustering; tile GeoTIFFs and per-tile CSVs with per-tile '
                             'clustering) in a folder next to the output shapefile.')
        self.keep.toggled.connect(lambda _v: self._emit('keep_intermediate'))

        reset = QPushButton('Reset')
        reset.setToolTip('Restore the library defaults')
        reset.clicked.connect(lambda: self.set_params(Params(), emit=True))
        save = QPushButton('Save…')
        save.clicked.connect(self.save_requested)
        load = QPushButton('Load…')
        load.clicked.connect(self.load_requested)
        buttons = QHBoxLayout()
        for b in (reset, save, load):
            buttons.addWidget(b)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(form)
        lay.addWidget(self.keep)
        lay.addLayout(buttons)
        self.set_params(Params())

    def _add_line_fit(self, form):
        self.line_fit = QComboBox()
        for key, text in LINE_FITS.items():
            self.line_fit.addItem(text, key)
        tip = ('How a straight line is fitted to each cluster of edge points. OLS (default, '
               'v1.0.1) regresses row on column and biases azimuths towards E-W; TLS (total least '
               'squares) fits the '
               'principal axis and is orientation-independent.')
        self.line_fit.setToolTip(tip)
        self.line_fit.currentIndexChanged.connect(lambda _i: self._emit('line_fit'))
        lab = QLabel('Line fit')
        lab.setToolTip(tip)
        form.addRow(lab, self.line_fit)

    def _add_edge(self, form):
        self.edge_method = QComboBox()
        for key, spec in EDGE_METHODS.items():
            self.edge_method.addItem(spec[0], key)
        tip = ('Edge filter applied to every hillshade to find the edge points. Prewitt is the '
               'filter of v1.0–1.2. Sobel and Scharr weight the centre row more (Scharr is the '
               'most rotation-invariant); Roberts cross uses 2×2 diagonal differences (sharpest, '
               'most sensitive to noise); Farid uses 5×5 derivative filters (smoothest). '
               'Changing the filter rescales the cut-off to keep about the same edge density.')
        self.edge_method.setToolTip(tip)
        self._edge_prev = 'prewitt'
        self.edge_method.currentIndexChanged.connect(self._edge_method_changed)
        lab = QLabel('Edge filter')
        lab.setToolTip(tip)
        form.addRow(lab, self.edge_method)

        self.edge_cutoff = DoubleSpinBox()
        self.edge_cutoff.setKeyboardTracking(False)
        self.edge_cutoff.valueChanged.connect(lambda _v: self._emit('edge_cutoff'))
        self._edge_cutoff_label = QLabel('Edge cut-off')
        form.addRow(self._edge_cutoff_label, self.edge_cutoff)
        self._set_cutoff_range('prewitt')

    def _add_elev(self, form):
        tip = ('Use only edge points whose elevation is within the limit (bottom < elevation <= '
               'top); the overview and tile preview show only the DEM within it. Leave a field '
               'empty for no limit on that side. Checked with bottom 10 is the fixed rule up to '
               'v1.2 (points at or below 10, e.g. sea level, are ignored); uncheck it to use all '
               'elevations.')
        self.elev_limit = QCheckBox('Elevation limit')
        self.elev_limit.setToolTip(tip)
        self.elev_limit.toggled.connect(self._elev_toggled)
        self.elev_top = QLineEdit()
        self.elev_bottom = QLineEdit()
        self._elev_text = {}
        for ed, name in ((self.elev_top, 'top'), (self.elev_bottom, 'bottom')):
            ed.setPlaceholderText('no limit')
            v = QDoubleValidator()
            v.setNotation(QDoubleValidator.StandardNotation)
            ed.setValidator(v)
            ed.setToolTip(f'{name.capitalize()} of the elevation limit (DEM units, e.g. m). '
                          'Empty: no limit.')
            ed.editingFinished.connect(lambda e=ed: self._elev_edited(e))
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(18, 0, 0, 0)
        for text, ed in (('Top', self.elev_top), ('Bottom', self.elev_bottom)):
            rl.addWidget(QLabel(text))
            rl.addWidget(ed, 1)
        self._elev_row = row
        form.addRow(self.elev_limit)
        form.addRow(row)

    @staticmethod
    def _num(text):
        text = text.strip().replace(',', '.')
        return float(text) if text else None

    def _elev_values(self):
        try:
            return self._num(self.elev_bottom.text()), self._num(self.elev_top.text())
        except ValueError:
            return None

    def _elev_toggled(self, on):
        self._elev_row.setEnabled(on and self.elev_limit.isEnabled())
        self._emit('elev_limit')

    def _elev_edited(self, ed):
        vals = self._elev_values()
        ok = vals is not None and (None in vals or vals[0] < vals[1])
        if not ok:  # restore the last valid value
            ed.setText(self._elev_text.get(id(ed), ''))
            ed.setToolTip('Bottom must be below top. ' + ed.toolTip().split('. ', 1)[-1])
            return
        if ed.text() != self._elev_text.get(id(ed)):
            self._elev_text[id(ed)] = ed.text()
            self._emit('elev_limit')

    def _set_elev(self, p):
        self.elev_limit.setChecked(p.elev_limit)
        for ed, v in ((self.elev_bottom, p.elev_bottom), (self.elev_top, p.elev_top)):
            ed.setText('' if v is None else f'{v:g}')
            self._elev_text[id(ed)] = ed.text()
        self._elev_row.setEnabled(p.elev_limit)

    def _set_cutoff_range(self, method):
        """Range, step, decimals and tooltip of the cut-off editor for an edge filter."""
        label, lo, hi, step, decimals, default = EDGE_METHODS[method]
        ed = self.edge_cutoff
        ed.blockSignals(True)
        ed.setDecimals(decimals)
        ed.setRange(lo, hi)
        ed.setSingleStep(step)
        ed.blockSignals(False)
        tip = (f'Pixels whose {label} edge magnitude (of the hillshade, values 0–255) is above '
               f'this value become edge points. Range {lo:g}–{hi:g}, default {default:g}. '
               'Lower: more and noisier edge points; higher: only the sharpest edges. '
               'The "Edge cut-off" background of the tile preview and of the overview shows '
               'the result immediately.')
        ed.setToolTip(tip)
        self._edge_cutoff_label.setToolTip(tip)

    def _edge_method_changed(self, _i):
        new = self.edge_method.currentData()
        old, self._edge_prev = self._edge_prev, new
        value = convert_cutoff(self.edge_cutoff.value(), old, new)
        self._set_cutoff_range(new)
        self.edge_cutoff.blockSignals(True)
        self.edge_cutoff.setValue(value)
        self.edge_cutoff.blockSignals(False)
        self._emit('edge_method')

    def _add_clustering(self, form):
        self.clustering = QComboBox()
        for key, text in CLUSTERINGS.items():
            self.clustering.addItem(text, key)
        tip = ('Global (default): tiles are used only for the hillshade and edge filter; the edge '
               'points of all tiles are clustered and fitted together, so lineaments continue '
               'across tile edges and the result does not depend on the tile size. '
               'Per tile (v1.1): every tile is processed on its own and lineaments are cut at '
               'tile edges. The tile preview always shows a single tile.')
        self.clustering.setToolTip(tip)
        self.clustering.currentIndexChanged.connect(lambda _i: self._emit('clustering'))
        lab = QLabel('Clustering')
        lab.setToolTip(tip)
        form.addRow(lab, self.clustering)

    def _add_azimuths(self, form):
        self.azimuths = QComboBox()
        for n, (_, text) in AZIMUTH_SETS.items():
            self.azimuths.addItem(text, n)
        tip = ('Hillshade illumination directions. With the light at the horizon, azimuths az and '
               'az + 180° give identical edges, so 6 directions (0–150°) cover every orientation '
               'and run about twice as fast. 12 (0–330°) reproduces v1.0.1 exactly; results '
               'differ by about 0.1 % of the lines.')
        self.azimuths.setToolTip(tip)
        self.azimuths.currentIndexChanged.connect(lambda _i: self._emit('azimuths'))
        lab = QLabel('Azimuths')
        lab.setToolTip(tip)
        form.addRow(lab, self.azimuths)

    def _emit(self, name):
        if not self._quiet:
            self.changed.emit(name)

    def params(self):
        d = {n: ed.value() for n, ed in self._editors.items()}
        d['line_fit'] = self.line_fit.currentData()
        d['azimuths'] = self.azimuths.currentData()
        d['edge_method'] = self.edge_method.currentData()
        d['edge_cutoff'] = self.edge_cutoff.value()
        d['elev_limit'] = self.elev_limit.isChecked()
        bottom, top = self._elev_values() or (None, None)
        if bottom is not None and top is not None and bottom >= top:
            bottom, top = (self._num(self._elev_text.get(id(self.elev_bottom), '')),
                           self._num(self._elev_text.get(id(self.elev_top), '')))
        d['elev_bottom'], d['elev_top'] = bottom, top
        d['clustering'] = self.clustering.currentData()
        d['keep_intermediate'] = self.keep.isChecked()
        return Params.from_dict(d)

    def set_params(self, p, emit=False):
        self._quiet = True
        try:
            for n, ed in self._editors.items():
                ed.setValue(getattr(p, n))
            self.line_fit.setCurrentIndex(self.line_fit.findData(p.line_fit))
            self.azimuths.setCurrentIndex(self.azimuths.findData(p.azimuths))
            self.edge_method.blockSignals(True)
            self.edge_method.setCurrentIndex(self.edge_method.findData(p.edge_method))
            self.edge_method.blockSignals(False)
            self._edge_prev = p.edge_method
            self._set_cutoff_range(p.edge_method)
            self.edge_cutoff.setValue(p.edge_cutoff)
            self._set_elev(p)
            self.clustering.setCurrentIndex(self.clustering.findData(p.clustering))
            self.keep.setChecked(p.keep_intermediate)
        finally:
            self._quiet = False
        if emit:
            self.changed.emit('*')

    def set_locked(self, locked):
        for w in list(self._editors.values()) + [self.line_fit, self.azimuths, self.clustering,
                                               self.edge_method, self.edge_cutoff,
                                               self.elev_limit, self.keep]:
            w.setEnabled(not locked)
        self._elev_row.setEnabled(not locked and self.elev_limit.isChecked())
