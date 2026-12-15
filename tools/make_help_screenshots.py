"""Screenshots for the GUI's "How to use" page (pylineament/gui/help/*.jpg).

Runs the real GUI offscreen on the example DEM: opens it, previews one tile, runs the full extraction
into a temporary folder and grabs the window at each step. Numbered markers are drawn on the first
screenshot; the help text refers to them.

    python tools/make_help_screenshots.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_FONTDIR', os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts'))

from PyQt5.QtCore import QEventLoop, QPoint, QRect, QSettings, Qt, QTimer  # noqa: E402
from PyQt5.QtGui import QColor, QFont, QPainter, QPen  # noqa: E402
from PyQt5.QtWidgets import QApplication, QFileDialog, QToolBar  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from pylineament.gui.main_window import MainWindow  # noqa: E402

OUT = os.path.join(ROOT, 'pylineament', 'gui', 'help')
DEM = os.path.join(ROOT, 'example', 'e_kal_crop2.tif')
SIZE = (1400, 860)


def wait(signal=None, until=None, timeout=600):
    """Run the event loop until the signal fires or until() is true."""
    loop = QEventLoop()
    if signal is not None:
        signal.connect(loop.quit)
    timer = QTimer(singleShot=True)
    timer.timeout.connect(loop.quit)
    timer.start(timeout * 1000)
    if until is not None:
        poll = QTimer(interval=100)
        poll.timeout.connect(lambda: until() and loop.quit())
        poll.start()
    loop.exec_()
    if signal is not None:
        signal.disconnect(loop.quit)


def settle(ms=400):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()


def rect_in(win, widget):
    p = widget.mapTo(win, QPoint(0, 0))
    return QRect(p, widget.size())


def annotate(img, marks):
    """marks: list of (number, QRect): outline the area and put a numbered badge at its corner."""
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    red = QColor('#d81b60')
    font = QFont('Segoe UI', 13)
    font.setBold(True)
    p.setFont(font)
    for n, r in marks:
        p.setPen(QPen(red, 3))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(2, 2, -2, -2), 6, 6)
        c = QRect(max(0, r.left() - 12), max(0, r.top() - 10), 28, 28)
        p.setPen(QPen(QColor('white'), 2))
        p.setBrush(red)
        p.drawEllipse(c)
        p.setPen(QColor('white'))
        p.drawText(c, Qt.AlignCenter, str(n))
    p.end()
    return img


def save(img, path):
    img.save(path, quality=85)


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    tmp = tempfile.mkdtemp()
    dem = os.path.join(tmp, os.path.basename(DEM))
    shutil.copy(DEM, dem)
    os.makedirs(OUT, exist_ok=True)

    win = MainWindow(settings=QSettings(os.path.join(tmp, 'settings.ini'), QSettings.IniFormat))
    win.resize(*SIZE)
    # keep the user's folder names out of the screenshots: temporary paths are logged as C:\data
    log = win.log.log
    names = {tmp, os.path.realpath(tmp), tmp.replace('\\', '/'), os.path.realpath(tmp).replace('\\', '/')}

    def neutral_log(msg, level='info'):
        msg = str(msg)
        for n in sorted(names, key=len, reverse=True):
            msg = msg.replace(n, 'C:\\data')
        log(msg, level)
    win.log.log = neutral_log
    win.show()
    win.open_raster(dem)
    settle()

    # 1. main window, numbered
    tb = win.findChild(QToolBar, 'main_toolbar')
    help_btn = tb.widgetForAction(win.act_help)
    marks = [
        (1, rect_in(win, tb.widgetForAction(win.act_open))),
        (2, rect_in(win, win.info_box)),
        (3, rect_in(win, win.params_panel).intersected(rect_in(win, win.side_tabs.currentWidget().viewport()))),
        (4, rect_in(win, tb.widgetForAction(win.act_run))),
        (5, rect_in(win, win.tabs.tabBar())),
        (6, rect_in(win, win.map)),
        (7, rect_in(win, win.log_dock)),
        (8, rect_in(win, help_btn)),
    ]
    marks[5] = (6, marks[5][1].adjusted(0, win.tabs.tabBar().height() + 4, 0, 0))
    save(annotate(win.grab(), marks), os.path.join(OUT, '01_main_window.jpg'))

    # 2. tile preview
    win.request_preview()
    wait(win.preview_runner.finished)
    settle()
    win.tabs.setCurrentWidget(win.preview)
    win.preview.show_raw.setChecked(True)
    settle()
    save(win.grab(rect_in(win, win.tabs)), os.path.join(OUT, '02_tile_preview.jpg'))

    # 3. full run -> results with scaling statistics
    out = os.path.join(tmp, 'out', 'lineaments.shp')
    os.makedirs(os.path.dirname(out))
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out, ''))
    win.run_extraction()
    wait(win.runner.finished)
    wait(until=lambda: win.results._scaling is not None, timeout=120)
    settle(800)
    win.tabs.setCurrentWidget(win.results)
    settle()
    save(win.grab(rect_in(win, win.tabs)), os.path.join(OUT, '03_results.jpg'))

    # 4. overview with the extracted lineaments
    win.tabs.setCurrentWidget(win.map)
    settle()
    save(win.grab(rect_in(win, win.tabs)), os.path.join(OUT, '04_overview_result.jpg'))

    # 5. style tab
    win.side_tabs.setCurrentIndex(1)
    settle()
    save(win.grab(rect_in(win, win.side_tabs)), os.path.join(OUT, '05_style.jpg'))

    win.preview_runner.shutdown()
    win.close()
    shutil.rmtree(tmp, ignore_errors=True)
    print('screenshots written to', OUT)


if __name__ == '__main__':
    main()
