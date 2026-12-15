"""App icon (icon.ico and pylineament/gui/icon.ico).

Red lineaments with a dark casing on a transparent background. Each icon size is drawn separately so
that the small sizes stay readable.

    python tools/make_icon.py
"""
import io
import os
import shutil
import struct
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt  # noqa: E402
from PyQt5.QtGui import QColor, QImage, QPainter, QPen  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INK = QColor('#1B2123')
RED = QColor('#E8364F')
SIZES = [16, 24, 32, 48, 64, 128, 256]

# lineaments in a 0..1 box: a NE-SW set of three, cut by one ENE-WSW lineament
LINES = [((0.04, 0.46), (0.46, 0.02)), ((0.04, 0.96), (0.96, 0.04)), ((0.50, 0.98), (0.98, 0.50)),
         ((0.12, 0.60), (0.98, 0.74))]


def draw(n):
    """Red lineaments with a dark casing on a transparent background."""
    img = QImage(n, n, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = n / 256.0
    pad = 22 * s
    X = lambda u: pad + u * (n - 2 * pad)   # noqa: E731
    Y = lambda v: pad + v * (n - 2 * pad)   # noqa: E731
    for w, col in ((36 * s, INK), (20 * s, RED)):
        p.setPen(QPen(col, max(w, 3.2 if col is INK else 1.8), Qt.SolidLine, Qt.RoundCap))
        for (u0, v0), (u1, v1) in LINES:
            p.drawLine(QPointF(X(u0), Y(v0)), QPointF(X(u1), Y(v1)))
    p.end()
    return img


def png_bytes(img):
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, 'PNG')
    return bytes(ba)


def write_ico(path, images):
    """ICO with one PNG-compressed entry per size (supported since Windows Vista)."""
    data = [png_bytes(im) for im in images]
    out = io.BytesIO()
    out.write(struct.pack('<HHH', 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for im, d in zip(images, data):
        w = im.width() if im.width() < 256 else 0
        out.write(struct.pack('<BBBBHHII', w, w, 0, 0, 1, 32, len(d), offset))
        offset += len(d)
    for d in data:
        out.write(d)
    with open(path, 'wb') as f:
        f.write(out.getvalue())


def main():
    QApplication(sys.argv)
    images = [draw(n) for n in SIZES]
    ico = os.path.join(ROOT, 'icon.ico')
    write_ico(ico, images)
    shutil.copy(ico, os.path.join(ROOT, 'pylineament', 'gui', 'icon.ico'))
    images[-1].save(os.path.join(ROOT, 'pylineament', 'gui', 'icon.png'))
    print('written', ico, 'sizes', SIZES)


if __name__ == '__main__':
    main()
