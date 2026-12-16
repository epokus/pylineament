"""Screenshots for the GUI's "How to use" page (pylineament/gui/help/*.jpg).

Runs the real GUI offscreen on the example DEM, split into a north and a south half so the file list
shows two files: opens both, previews one tile, runs the extraction of both into a temporary folder
and grabs the window at each step. Numbered markers are drawn on the first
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
SIZE = (1400, 1000)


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


def split_dem(src, folder):
    """Write the north and south halves of src (overlapping a little) into folder."""
    import rasterio
    stem = os.path.splitext(os.path.basename(src))[0]
    out = []
    with rasterio.open(src) as ds:
        h = ds.height // 2
        for name, row, rows in (('north', 0, h + 20), ('south', h - 20, ds.height - h + 20)):
            win = rasterio.windows.Window(0, row, ds.width, rows)
            profile = ds.profile | dict(height=rows, transform=ds.window_transform(win))
            path = os.path.join(folder, f'{stem}_{name}.tif')
            with rasterio.open(path, 'w', **profile) as dst:
                dst.write(ds.read(1, window=win), 1)
            out.append(path)
    return out


def save(img, path):
    img.save(path, quality=85)


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    tmp = tempfile.mkdtemp()
    dems = split_dem(DEM, tmp)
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
    QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: (dems, ''))
    win.open_dialog()
    win.files.set_current(dems[0])
    settle()

    # 1. main window, numbered
    tb = win.findChild(QToolBar, 'main_toolbar')
    help_btn = tb.widgetForAction(win.act_help)
    view = rect_in(win, win.side_tabs.currentWidget().viewport())
    run = rect_in(win, win.export_separately).united(rect_in(win, win.run_button)).intersected(view)
    if run.height() < 20:  # not in view: mark the toolbar button instead
        run = rect_in(win, tb.widgetForAction(win.act_run))
    marks = [
        (1, rect_in(win, tb.widgetForAction(win.act_open))),
        (2, rect_in(win, win.files_box)),
        (3, rect_in(win, win.info_box)),
        (4, rect_in(win, win.params_panel).intersected(view)),
        (5, run),
        (6, rect_in(win, win.tabs.tabBar())),
        (7, rect_in(win, win.map).adjusted(0, win.tabs.tabBar().height() + 4, 0, 0)),
        (8, rect_in(win, win.log_dock)),
        (9, rect_in(win, help_btn)),
    ]
    save(annotate(win.grab(), marks), os.path.join(OUT, '01_main_window.jpg'))

    # 2. tile preview
    win.request_preview()
    wait(win.preview_runner.finished)
    settle()
    win.tabs.setCurrentWidget(win.preview)
    win.preview.show_raw.setChecked(True)
    settle()
    save(win.grab(rect_in(win, win.tabs)), os.path.join(OUT, '02_tile_preview.jpg'))

    # 3. full run of both files (one shapefile each) -> results with scaling statistics
    out = os.path.join(tmp, 'out')
    os.makedirs(out)
    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: out)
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
