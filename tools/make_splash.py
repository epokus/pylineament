"""Splash-screen image of the GUI (pylineament/gui/splash.jpg).

Background: hillshade of the example DEM (example/e_kal_crop2.tif) with its extracted lineaments
(example/e_kal_crop2/e_kal_crop2.shp); title panel on the left. The version and the loading message
are drawn at start-up by the GUI, not stored in the image.

    python tools/make_splash.py
"""
import os
import sys

import fiona
import numpy as np
import rasterio

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_FONTDIR', os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts'))
from PyQt5.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PyQt5.QtGui import (QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath,  # noqa: E402
                         QPen)
from PyQt5.QtWidgets import QApplication  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEM = os.path.join(ROOT, 'example', 'e_kal_crop2.tif')
LINES = os.path.join(ROOT, 'example', 'e_kal_crop2', 'e_kal_crop2.shp')
OUT = os.path.join(ROOT, 'pylineament', 'gui', 'splash.jpg')
MARK = os.path.join(ROOT, 'pylineament', 'gui', 'sedstrat_mark.png')
W, H = 720, 405          # 16:9; shown at this size (Qt scales it on high-DPI screens)
SCALE = 2                # drawn at twice the size for sharp text on high-DPI screens


def hillshade(z, az=315.0, alt=35.0, zf=1.0):
    gy, gx = np.gradient(z.astype(float) * zf)
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    a, b = np.radians(360 - az + 90), np.radians(alt)
    hs = np.sin(b) * np.cos(slope) + np.cos(b) * np.sin(slope) * np.cos(a - aspect)
    return np.clip(hs, 0, 1)


def main():
    app = QApplication(sys.argv)
    with rasterio.open(DEM) as ds:
        z = ds.read(1).astype(float)
        tf = ds.transform
    hs = hillshade(z, zf=0.02)
    rows, cols = hs.shape

    # crop of the DEM with the splash aspect ratio (full width, middle rows)
    cw = cols
    ch = min(rows, int(round(cw * H / W)))
    r0, c0 = (rows - ch) // 2, 0
    hs = hs[r0:r0 + ch, :]
    zc = z[r0:r0 + ch, :]

    # tinted hillshade: dark blue-grey to light, slightly coloured by elevation
    zn = (zc - np.percentile(zc, 2)) / (np.percentile(zc, 98) - np.percentile(zc, 2))
    zn = np.clip(zn, 0, 1)
    lo, hi = np.array([18, 32, 48]), np.array([168, 186, 196])
    rgb = lo + (hi - lo) * (0.75 * hs[..., None] + 0.25 * zn[..., None])
    rgb = np.ascontiguousarray(rgb.astype(np.uint8))
    bg = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.shape[1] * 3, QImage.Format_RGB888).copy()

    img = QImage(W * SCALE, H * SCALE, QImage.Format_ARGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.scale(SCALE, SCALE)
    p.drawImage(QRectF(0, 0, W, H), bg)

    # lineaments, in pixel coordinates of the crop
    sx, sy = W / cw, H / ch
    inv = ~tf
    p.setPen(QPen(QColor(255, 61, 87, 215), 1.1))
    with fiona.open(LINES) as src:
        for f in src:
            g = f['geometry']
            parts = g['coordinates'] if g['type'] == 'MultiLineString' else [g['coordinates']]
            for part in parts:
                path = QPainterPath()
                for k, (x, y) in enumerate(part):
                    c, r = inv * (x, y)
                    pt = QPointF((c - c0) * sx, (r - r0) * sy)
                    path.moveTo(pt) if k == 0 else path.lineTo(pt)
                p.drawPath(path)

    # title panel: dark gradient from the left
    g = QLinearGradient(0, 0, W * 0.72, 0)
    g.setColorAt(0.0, QColor(10, 22, 36, 250))
    g.setColorAt(0.55, QColor(10, 22, 36, 225))
    g.setColorAt(1.0, QColor(10, 22, 36, 0))
    p.fillRect(QRectF(0, 0, W, H), g)

    icon = QImage(os.path.join(ROOT, 'pylineament', 'gui', 'icon.png'))
    p.drawImage(QRectF(40, 52, 64, 64), icon)

    def text(x, y, s, size, weight=QFont.Normal, color=QColor('white'), family='Segoe UI'):
        f = QFont(family)
        f.setPixelSize(size)
        f.setWeight(weight)
        p.setFont(f)
        p.setPen(color)
        p.drawText(QPointF(x, y), s)

    text(40, 170, 'Pylineament', 54, QFont.DemiBold)
    p.fillRect(QRectF(42, 186, 56, 3), QColor(255, 61, 87))
    text(40, 222, 'Geological lineament extraction', 19, QFont.Normal, QColor(225, 233, 240))
    text(40, 247, 'from digital elevation models', 19, QFont.Normal, QColor(225, 233, 240))
    # SedStrat-lab mark and credit
    mark = QImage(MARK)
    mh = 40
    mw = mh * mark.width() / mark.height()
    p.drawImage(QRectF(40, H - 62, mw, mh), mark)
    f = QFont('Segoe UI')
    f.setPixelSize(15)
    f.setWeight(QFont.DemiBold)
    p.setFont(f)
    x = 40 + mw + 12
    p.setPen(QColor('white'))
    p.drawText(QPointF(x, H - 44), 'Sedstrat-')
    p.setPen(QColor('#6EB357'))
    p.drawText(QPointF(x + p.fontMetrics().horizontalAdvance('Sedstrat-'), H - 44), 'lab')
    text(x, H - 26, 'Open source · MIT licence · github.com/epokus/pylineament', 12,
         color=QColor(160, 178, 194))

    # thin frame
    p.setPen(QPen(QColor(255, 255, 255, 40), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(0.5, 0.5, W - 1, H - 1))
    p.end()

    img.setDevicePixelRatio(SCALE)
    img.save(OUT, quality=92)
    print('written', OUT, img.width(), 'x', img.height())


if __name__ == '__main__':
    main()
