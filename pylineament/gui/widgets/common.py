import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen
from PyQt5.QtWidgets import QGraphicsPathItem, QWidget

from pylineament.pylineament import hillshade

pg.setConfigOptions(imageAxisOrder='row-major', antialias=True)

_PEN_STYLES = {'solid': Qt.SolidLine, 'dash': Qt.DashLine, 'dot': Qt.DotLine,
               'dash-dot': Qt.DashDotLine}


def make_pen(spec):
    """Cosmetic pen from a line style dict {'color', 'width', 'style'}."""
    pen = pg.mkPen(QColor(spec['color']), width=spec['width'])
    pen.setStyle(_PEN_STYLES.get(spec['style'], Qt.SolidLine))
    pen.setCosmetic(True)
    return pen


def make_brush(color, opacity=1.0):
    c = QColor(color)
    c.setAlphaF(c.alphaF() * opacity)
    return pg.mkBrush(c)


def segments_path(x0, y0, x1, y1):
    """One QPainterPath with independent segments (x0, y0)-(x1, y1)."""
    n = len(x0)
    if n == 0:
        return pg.arrayToQPath(np.zeros(0), np.zeros(0))
    x = np.empty(2 * n)
    y = np.empty(2 * n)
    x[0::2], x[1::2] = x0, x1
    y[0::2], y[1::2] = y0, y1
    return pg.arrayToQPath(x, y, connect='pairs')


def path_item(z=0):
    item = QGraphicsPathItem()
    item.setZValue(z)
    return item


def rects_path(rects):
    x, y = [], []
    for (rx, ry, w, h) in rects:
        x += [rx, rx + w, rx + w, rx, rx]
        y += [ry, ry, ry + h, ry + h, ry]
    if not x:
        return pg.arrayToQPath(np.zeros(0), np.zeros(0))
    conn = np.ones(len(x), bool)
    conn[4::5] = False
    return pg.arrayToQPath(np.array(x), np.array(y), connect=conn)


def display_hillshade(arr, azimuth=315, altitude=45, z_multip=1.0):
    a = np.array(arr, dtype='float64')
    mask = ~np.isfinite(a)
    if mask.all():
        return np.zeros_like(a)
    if mask.any():
        a[mask] = np.nanmin(a)
    hs = hillshade(a, azimuth, altitude, z_multip)
    hs[mask] = np.nan
    return hs


def robust_levels(arr):
    v = arr[np.isfinite(arr)]
    if v.size == 0:
        return 0.0, 1.0
    lo, hi = np.percentile(v, [1, 99])
    return (float(lo), float(hi)) if hi > lo else (float(lo), float(lo) + 1.0)


class MapPlot(pg.PlotWidget):
    """PlotWidget with locked aspect, map-coordinate axes and click / hover signals."""

    clicked = pyqtSignal(float, float)
    double_clicked = pyqtSignal(float, float)
    hovered = pyqtSignal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent, background='#202124')
        self.setAspectLocked(True)
        self.showGrid(x=False, y=False)
        for ax in ('left', 'bottom'):
            self.getAxis(ax).setTextPen('#c8c8c8')
            self.getAxis(ax).setPen('#808080')
        self.image = pg.ImageItem()
        self.image.setZValue(-10)
        self.addItem(self.image)
        self.scene().sigMouseMoved.connect(self._moved)
        self.scene().sigMouseClicked.connect(self._clicked)

    def set_geographic(self, lat):
        """Lock aspect so that a degree of longitude is drawn shorter than a degree of latitude."""
        ratio = 1.0 / max(np.cos(np.radians(lat)), 0.05) if lat is not None else 1.0
        self.setAspectLocked(True, ratio=ratio)

    def set_image(self, arr, rect, levels=None, lut=None, row0_south=False):
        data = arr if row0_south else arr[::-1]
        if data.ndim == 3:  # RGBA image (already coloured)
            self.image.setLookupTable(None)
            self.image.setImage(np.ascontiguousarray(data), autoLevels=False, levels=(0, 255))
        else:
            self.image.setImage(np.ascontiguousarray(data), autoLevels=False,
                                levels=levels or robust_levels(data))
            self.image.setLookupTable(lut)
        self.image.setRect(QRectF(*rect))

    def _moved(self, pos):
        if self.plotItem.vb.sceneBoundingRect().contains(pos):
            p = self.plotItem.vb.mapSceneToView(pos)
            self.hovered.emit(p.x(), p.y())

    def _clicked(self, ev):
        if ev.button() == 1:
            p = self.plotItem.vb.mapSceneToView(ev.scenePos())
            (self.double_clicked if ev.double() else self.clicked).emit(p.x(), p.y())


# ------------------------------------------------------------------ elevation palettes
_CUSTOM_PALETTES = {
    # similar to matplotlib's "terrain" (no matplotlib dependency)
    'terrain': [(0.0, (51, 51, 153)), (0.15, (0, 153, 255)), (0.25, (0, 204, 102)),
                (0.5, (255, 255, 153)), (0.75, (128, 92, 84)), (1.0, (255, 255, 255))],
    'hypsometric': [(0.0, (38, 115, 0)), (0.25, (152, 195, 76)), (0.45, (238, 222, 145)),
                    (0.65, (196, 140, 75)), (0.85, (130, 87, 64)), (1.0, (245, 245, 245))],
    'grey': [(0.0, (0, 0, 0)), (1.0, (255, 255, 255))],
}


def palette_lut(name, reverse=False, n=256):
    """(n, 3) uint8 lookup table for an elevation palette."""
    if name in _CUSTOM_PALETTES:
        pos, cols = zip(*_CUSTOM_PALETTES[name])
        cmap = pg.ColorMap(np.array(pos), np.array(cols, dtype=np.ubyte))
    else:
        cmap = pg.colormap.get(name)
    lut = cmap.getLookupTable(0.0, 1.0, n, alpha=False).astype(np.uint8)
    return lut[::-1].copy() if reverse else lut


def colorize(dem, vmin, vmax, lut, hillshade_img=None, hs_opacity=0.0):
    """RGBA uint8 image of the DEM through `lut`, optionally multiplied by a hillshade.

    hs_opacity = 0 gives pure colour; 1 gives colour fully modulated by the hillshade.
    NaN (nodata) cells are transparent.
    """
    d = np.asarray(dem, dtype='float32')
    t = np.clip((d - vmin) / max(vmax - vmin, 1e-12), 0.0, 1.0)
    idx = np.nan_to_num(t * (len(lut) - 1)).astype(np.int32)
    rgb = lut[idx].astype('float32')
    if hillshade_img is not None and hs_opacity > 0:
        shade = np.nan_to_num(np.asarray(hillshade_img, dtype='float32') / 255.0, nan=1.0)
        rgb *= ((1.0 - hs_opacity) + hs_opacity * shade)[..., None]
    out = np.empty(d.shape + (4,), np.uint8)
    out[..., :3] = np.clip(rgb, 0, 255)
    out[..., 3] = np.where(np.isfinite(d), 255, 0)
    return out


GREY_LUT = np.repeat(np.linspace(0, 255, 120).astype(np.uint8)[:, None], 3, axis=1)
EDGE_NAMES = {'prewitt': 'Prewitt', 'sobel': 'Sobel', 'scharr': 'Scharr', 'roberts': 'Roberts',
              'farid': 'Farid'}


class MapLegend(QWidget):
    """Legend box drawn over a MapPlot (top-right corner of the plot area), so it is part of
    the window and of every screenshot.

    Items (tuples):
      ('title', text)                         bold heading
      ('gradient', lut, lo_text, hi_text)     colour bar (lut: (n, 3) uint8)
      ('line', spec, text)                    line sample (spec: color / width / style)
      ('box', spec, text)                     outlined square (tile grid, selected tile)
      ('fill', color, text)                   filled square (border grey)
      ('dots', [(color, text), ...], symbol)  coloured points, several per row
      ('text', text)                          plain note
    """

    PAD, SW, ROW, GAP = 7, 26, 18, 6

    def __init__(self, plot):
        super().__init__(plot)
        self.plot = plot
        self.items = []
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.font_ = QFont('Segoe UI', 9)
        self.bold = QFont('Segoe UI', 9)
        self.bold.setBold(True)
        plot.plotItem.vb.sigResized.connect(self._place)
        self.hide()

    def set_items(self, items):
        self.items = list(items)
        self._layout()
        self.update()

    def _rows(self):
        """[(item, height, width)] for painting."""
        fm, fb = QFontMetrics(self.font_), QFontMetrics(self.bold)
        out = []
        for it in self.items:
            kind = it[0]
            if kind == 'title':
                out.append((it, self.ROW, fb.horizontalAdvance(it[1])))
            elif kind == 'gradient':
                w = 120 + self.GAP + fm.horizontalAdvance(f'{it[2]} – {it[3]}')
                out.append((it, self.ROW, w))
            elif kind == 'dots':
                per = 6
                rows = [it[1][i:i + per] for i in range(0, len(it[1]), per)]
                w = max(sum(12 + fm.horizontalAdvance(lab) + 8 for _, lab in r) for r in rows)
                out.append((it, self.ROW * len(rows), w))
            elif kind == 'text':
                out.append((it, self.ROW, fm.horizontalAdvance(it[1])))
            else:
                out.append((it, self.ROW, self.SW + self.GAP + fm.horizontalAdvance(it[2])))
        return out

    def _layout(self):
        rows = self._rows()
        if not rows:
            self.hide()
            return
        w = max(r[2] for r in rows) + 2 * self.PAD + 8
        h = sum(r[1] for r in rows) + 2 * self.PAD
        self.resize(int(w), int(h))
        self._place()

    def _place(self, *_):
        vb = self.plot.plotItem.vb
        r = self.plot.mapFromScene(vb.sceneBoundingRect()).boundingRect()
        self.move(max(0, r.right() - self.width() - 8), r.top() + 8)
        self.raise_()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#9a9a9a'), 1))
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 4, 4)
        fm = QFontMetrics(self.font_)
        y = self.PAD
        x0 = self.PAD
        text_pen = QPen(QColor('#202124'))
        for it, h, _w in self._rows():
            kind = it[0]
            cy = y + self.ROW / 2
            base = int(cy + fm.ascent() / 2 - 1)
            p.setFont(self.font_)
            if kind == 'title':
                p.setFont(self.bold)
                p.setPen(text_pen)
                p.drawText(x0, base, it[1])
            elif kind == 'gradient':
                lut = np.ascontiguousarray(np.repeat(it[1][None, :, :], 10, axis=0))
                img = QImage(lut.data, lut.shape[1], 10, 3 * lut.shape[1], QImage.Format_RGB888)
                p.drawImage(QRectF(x0, cy - 5, 120, 10), img.copy())
                p.setPen(QPen(QColor('#777'), 1))
                p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(x0, cy - 5, 120, 10))
                p.setPen(text_pen)
                p.drawText(x0 + 120 + self.GAP, base, f'{it[2]} – {it[3]}')
            elif kind == 'line':
                spec = it[1]
                pen = QPen(QColor(spec['color']), max(1.0, float(spec['width'])))
                pen.setStyle(_PEN_STYLES.get(spec['style'], Qt.SolidLine))
                p.setPen(pen)
                p.drawLine(QPointF(x0, cy), QPointF(x0 + self.SW, cy))
                p.setPen(text_pen)
                p.drawText(x0 + self.SW + self.GAP, base, it[2])
            elif kind in ('box', 'fill'):
                r = QRectF(x0 + 6, cy - 6, 14, 12)
                if kind == 'box':
                    spec = it[1]
                    pen = QPen(QColor(spec['color']), max(1.0, float(spec['width'])))
                    pen.setStyle(_PEN_STYLES.get(spec['style'], Qt.SolidLine))
                    p.setPen(pen)
                    p.setBrush(QColor('#202124'))
                else:
                    p.setPen(QPen(QColor('#777'), 1))
                    p.setBrush(QColor(it[1]))
                p.drawRect(r)
                p.setPen(text_pen)
                p.drawText(x0 + self.SW + self.GAP, base, it[2])
            elif kind == 'dots':
                per = 6
                entries = it[1]
                for i in range(0, len(entries), per):
                    x = x0
                    rcy = y + self.ROW * (i // per) + self.ROW / 2
                    rbase = int(rcy + fm.ascent() / 2 - 1)
                    for color, lab in entries[i:i + per]:
                        p.setPen(QPen(QColor('#555'), 0.8))
                        p.setBrush(QColor(color))
                        p.drawEllipse(QPointF(x + 4, rcy), 4, 4)
                        p.setPen(text_pen)
                        p.drawText(int(x + 12), rbase, lab)
                        x += 12 + fm.horizontalAdvance(lab) + 8
            elif kind == 'text':
                p.setPen(QPen(QColor('#555')))
                p.drawText(x0, base, it[1])
            y += h
        p.end()


def limit_text(limit, unit=' m'):
    """Range of an elevation limit (bottom, top); None on a side means no limit."""
    lo, hi = limit
    if lo is not None and hi is not None:
        return f'{lo:g} – {hi:g}{unit}'
    if lo is not None:
        return f'above {lo:g}{unit}'
    if hi is not None:
        return f'up to {hi:g}{unit}'
    return 'no limit'



def palette_pixmap(name, reverse=False, w=96, h=14):
    """Small gradient swatch for palette selectors."""
    from PyQt5.QtGui import QImage, QPixmap
    lut = palette_lut(name, reverse, w)
    img = np.ascontiguousarray(np.repeat(lut[None, :, :], h, axis=0))
    qimg = QImage(img.data, w, h, 3 * w, QImage.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())
