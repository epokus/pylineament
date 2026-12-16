"""Offscreen GUI smoke tests (pytest-qt). Screenshots go to $PYLIN_SHOTS if set."""

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_FONTDIR', os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts'))

from PyQt5.QtCore import QSettings  # noqa: E402
from PyQt5.QtWidgets import QFileDialog, QMessageBox  # noqa: E402

from pylineament.gui.main_window import MainWindow  # noqa: E402

SHOTS = os.environ.get('PYLIN_SHOTS')


def shot(win, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        win.grab().save(os.path.join(SHOTS, f'{name}.png'))


@pytest.fixture
def win(qtbot, tmp_path):
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.IniFormat)
    w = MainWindow(settings=settings)
    w.resize(1500, 950)
    w.show()
    yield w
    w.runner.cancel()
    assert w.runner.wait(30), 'extraction thread did not stop'
    w.close()
    w.deleteLater()


def wait_preview(qtbot, win, timeout=120_000):
    with qtbot.waitSignal(win.preview_runner.finished, timeout=timeout) as blocker:
        pass
    return blocker.args[1]


def test_open_preview_run(qtbot, win, dem_path, tmp_path, monkeypatch):
    shot(win, '00_empty')
    win.open_raster(dem_path)
    with qtbot.waitSignal(win.preview_runner.finished, timeout=180_000) as blocker:
        win.request_preview()
    res = blocker.args[1]
    assert win.raster is not None and len(win.tiles) == 6
    assert res['tile'].n == win.tile.n and res['n_final'] > 0
    win.tabs.setCurrentWidget(win.map)
    shot(win, '01_overview')
    win.tabs.setCurrentWidget(win.preview)
    win.preview.show_raw.setChecked(True)
    shot(win, '02_preview')

    # changing the tile size updates the grid and re-previews
    win.params_panel._editors['split_size'].setValue(300)
    assert len(win.tiles) == len(win.raster.tiles(300)) == 12

    # full run with the save dialog answered automatically
    out = str(tmp_path / 'out' / 'lines.shp')
    os.makedirs(os.path.dirname(out))
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: (out, ''))
    with qtbot.waitSignal(win.runner.finished, timeout=600_000):
        win.run_extraction()
        assert win.runner.running and not win.act_run.isEnabled()
    assert os.path.exists(out) and os.path.exists(out.replace('.shp', '_params.json'))
    assert win.result is not None and len(win.result['lines']) > 0
    assert win.act_run.isEnabled()
    # scaling statistics are computed in a thread, shown in a table and saved as JSON
    qtbot.waitUntil(lambda: win.results._scaling is not None, timeout=60_000)
    assert win.results.scaling_table.rowCount() == 7
    assert 1.0 <= win.results._scaling['box_counting']['D'] <= 2.0
    assert os.path.exists(out.replace('.shp', '_scaling.json'))
    for k in range(win.results.scaling_choice.count()):
        win.results.scaling_choice.setCurrentIndex(k)
    # editing the fit range refits; Auto restores the default
    rp = win.results
    rp.scaling_choice.setCurrentIndex(3)
    d0 = dict(rp._scaling['box_counting'])
    sizes = d0['sizes']
    rp.fit_lo.setValue(sizes[0])
    rp.fit_hi.setValue(sizes[-1])
    rp._fit_range_edited()
    assert rp.fit_recalc.isEnabled()
    assert not all(rp._scaling['box_counting']['used'])  # previewed, not yet recalculated
    rp.fit_recalc.click()
    assert not rp.fit_recalc.isEnabled()
    assert all(rp._scaling['box_counting']['used'])
    assert '(custom)' in rp.scaling_table.item(3, 4).text()
    rp.fit_auto.click()
    assert rp._scaling['box_counting']['used'] == d0['used']
    # dragging the right-hand fit end snaps it to the nearest box size and refits
    import numpy as np
    import pyqtgraph as pg
    handles = [it for it in rp.scaling_plot.getPlotItem().items if isinstance(it, pg.TargetItem)]
    assert len(handles) == 2
    target = sizes[-1]
    handles[1].setPos((np.log10(target) - 0.05, handles[1].pos().y()))
    handles[1].sigPositionChangeFinished.emit(handles[1])
    qtbot.waitUntil(lambda: rp.fit_recalc.isEnabled(), timeout=5_000)
    assert abs(rp.fit_hi.value() - target) < 1e-3
    rp.fit_recalc.click()
    assert abs(rp._scaling['box_counting']['fit_to'] - target) < 1e-9
    rp.scaling_choice.setCurrentIndex(2)  # maximum likelihood: one handle, at L_min
    assert sum(isinstance(it, pg.TargetItem) for it in rp.scaling_plot.getPlotItem().items) == 1
    shot(win, '03_results')
    win.tabs.setCurrentWidget(win.map)
    shot(win, '04_overview_lines')


def test_cancelled_save_dialog_does_nothing(qtbot, win, small_dem_path, monkeypatch):
    win.open_raster(small_dem_path)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: ('', ''))
    win.run_extraction()
    assert not win.runner.running


def test_cancel_run(qtbot, win, dem_path, tmp_path, monkeypatch):
    win.open_raster(dem_path)
    win.params_panel._editors['split_size'].setValue(150)
    out = str(tmp_path / 'c.shp')
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: (out, ''))
    with qtbot.waitSignal(win.runner.cancelled, timeout=120_000):
        win.run_extraction()
        qtbot.waitSignal(win.runner.progress, timeout=60_000).wait()
        win.cancel_run()
    assert not os.path.exists(out)
    assert win.act_run.isEnabled()


def test_bad_file_shows_error(qtbot, win, tmp_path, monkeypatch):
    bad = tmp_path / 'bad.tif'
    bad.write_text('not a raster')
    shown = []
    monkeypatch.setattr(QMessageBox, 'critical', lambda *a, **k: shown.append(a))
    win.open_raster(str(bad))
    assert shown and win.raster is None


def test_non_georeferenced_image(qtbot, win):
    jpeg = os.path.join(os.path.dirname(__file__), '..', 'example', 'sedstrat.jpeg')
    win.open_raster(jpeg)
    with qtbot.waitSignal(win.preview_runner.finished, timeout=180_000) as blocker:
        win.request_preview()
    assert not win.raster.georeferenced
    x, y, w, h = win.raster.tile_rect(win.tile)
    pts = [xy for _, xy in blocker.args[1]['points']]
    if pts:
        import numpy as np
        pts = np.vstack(pts)
        assert (pts[:, 1] <= y + h + 2).all() and (pts[:, 1] >= y - 2).all()
    win.tabs.setCurrentWidget(win.preview)
    shot(win, '05_jpeg_preview')


# ------------------------------------------------------------------ feedback round 2

@pytest.fixture(scope='module')
def preview_result(tmp_path_factory, small_dem_path):
    from pylineament.gui import pipeline
    from pylineament.gui.params import Params
    from pylineament.gui.raster import RasterInfo
    r = RasterInfo(small_dem_path)
    return pipeline.preview_tile(small_dem_path, r.tiles(500)[0], Params().to_dict(),
                                 str(tmp_path_factory.mktemp('prev')))


def loaded(win, path, result):
    """Window with a raster and a preview result, without waiting for the worker."""
    win.preview.auto.setChecked(False)
    win.open_raster(path)
    win._preview_done(0, result)
    return win


def test_layer_checkboxes_are_instant_and_reliable(qtbot, win, small_dem_path, preview_result):
    import time
    loaded(win, small_dem_path, preview_result)
    pv = win.preview
    pv.only_az.setChecked(False)
    assert preview_result['n_final'] > 0
    for _ in range(3):
        for box, items in ((pv.show_points, pv.scatter), (pv.show_raw, [pv.raw]),
                           (pv.show_final, [pv.final])):
            for state in (False, True):
                t = time.perf_counter()
                box.setChecked(state)
                assert time.perf_counter() - t < 0.05
                assert all(it.isVisible() == state for it in items)
    # 'this azimuth only' shows exactly one azimuth layer
    pv.only_az.setChecked(True)
    pv.azimuth.setCurrentIndex(3)
    assert [s.isVisible() for s in pv.scatter] == [i == 3 for i in range(12)]


def test_tile_selector_is_dropdown(qtbot, win, dem_path, preview_result):
    from PyQt5.QtWidgets import QComboBox
    loaded(win, dem_path, preview_result)
    assert isinstance(win.preview.tile, QComboBox)
    assert win.preview.tile.count() == len(win.tiles) == 6
    win.preview.tile.setCurrentIndex(4)
    assert win.tile.n == 4 and win.preview.tile.currentData() == 4


def test_preview_lines_on_overview(qtbot, win, small_dem_path, preview_result):
    loaded(win, small_dem_path, preview_result)
    m = win.map
    assert not m.preview_lines.path().isEmpty() and m.preview_lines.isVisible()
    m.show_preview.setChecked(False)
    assert not m.preview_lines.isVisible()
    m.show_preview.setChecked(True)
    assert m.preview_lines.isVisible()


def test_no_lines_warning(qtbot, win, small_dem_path, preview_result):
    import pandas as pd
    loaded(win, small_dem_path, preview_result)
    assert win.preview.warning.isHidden()
    empty = dict(preview_result, n_final=0, n_raw=0, raw_lines=preview_result['raw_lines'][:0],
                 final_lines=pd.DataFrame(columns=preview_result['final_lines'].columns))
    win._preview_done(1, empty)
    assert not win.preview.warning.isHidden()
    assert 'No line extracted' in win.preview.warning.text()


def test_float_parameters_have_four_decimals(win):
    for name in ('downscale', 'z_multip', 'eps'):
        assert win.params_panel._editors[name].decimals() == 4


def test_style_tab_applies_and_persists(qtbot, win, small_dem_path, preview_result, tmp_path):
    from PyQt5.QtGui import QColor
    loaded(win, small_dem_path, preview_result)
    assert win.side_tabs.tabText(1) == 'Style'
    sp = win.style_panel
    color, width, style = sp._rows['final']
    color.set_color('#00ff00')
    color.changed.emit('#00ff00')
    width.setValue(4.0)
    sp.mode.setCurrentIndex(sp.mode.findData('single'))
    sp.size.setValue(6.0)
    pen = win.preview.final.pen()
    assert pen.color() == QColor('#00ff00') and pen.widthF() == 4.0
    assert win.preview.scatter[0].opts['size'] == 6.0
    color, *_ = sp._rows['preview_overview']
    color.set_color('#123456')
    color.changed.emit('#123456')
    assert win.map.preview_lines.pen().color() == QColor('#123456')
    # remembered by a new window using the same settings
    win.close()
    w2 = MainWindow(settings=win.settings)
    assert w2.style_panel.current_style()['final']['color'] == '#00ff00'
    assert w2.preview.final.pen().widthF() == 4.0
    w2.preview_runner.shutdown()
    w2.close()


def test_merge_style_ignores_bad_values():
    from pylineament.gui.style import default_style, merge_style
    s = merge_style({'final': {'width': 'x', 'style': 'zigzag'}, 'points': {'symbol': '?'},
                     'unknown': 1})
    assert s == default_style()


def test_help_tab(win):
    titles = [win.tabs.tabText(i) for i in range(win.tabs.count())]
    assert 'How to use' in titles
    text = win.help.toPlainText()
    for label in ('Quick start', 'Min cluster size', 'Troubleshooting', 'No line extracted'):
        assert label in text


def test_stale_preview_reminder_manual(qtbot, win, small_dem_path, preview_result):
    loaded(win, small_dem_path, preview_result)          # auto preview is off here
    pv = win.preview
    assert pv.stale_banner.isHidden() and win.map.stale.isHidden()
    win.params_panel._editors['thresh'].setValue(55)
    assert not pv.stale_banner.isHidden() and not pv.stale_button.isHidden()
    assert 'Refresh' in pv.stale_text.text() or 'changed' in pv.stale_text.text()
    assert not win.map.stale.isHidden()
    assert win.tabs.tabText(1).endswith('●')
    # changing back to the previewed value removes the reminder
    win.params_panel._editors['thresh'].setValue(40)
    assert pv.stale_banner.isHidden() and win.tabs.tabText(1) == 'Tile preview'
    # parameters that do not affect the preview do not trigger it
    win.params_panel._editors['n_jobs'].setValue(1)
    win.params_panel.keep.setChecked(True)
    assert pv.stale_banner.isHidden()


def test_stale_preview_reminder_refresh(qtbot, win, small_dem_path, preview_result):
    loaded(win, small_dem_path, preview_result)
    win.params_panel._editors['eps'].setValue(1.5)
    assert not win.preview.stale_banner.isHidden()
    with qtbot.waitSignal(win.preview_runner.finished, timeout=180_000):
        win.preview.stale_button.click()
        # while computing, the banner says so and hides the button
        assert not win.preview.stale_banner.isHidden() and win.preview.stale_button.isHidden()
    assert win.preview.stale_banner.isHidden() and win.map.stale.isHidden()


def test_stale_preview_reminder_auto(qtbot, win, small_dem_path, preview_result):
    loaded(win, small_dem_path, preview_result)
    win.params_panel._editors['seg_len'].setValue(12)
    assert not win.preview.stale_banner.isHidden()
    with qtbot.waitSignal(win.preview_runner.finished, timeout=180_000):
        win.preview.auto.setChecked(True)               # re-enabling refreshes at once
        assert 'Computing' in win.preview.stale_text.text()
    assert win.preview.stale_banner.isHidden()


# ------------------------------------------------------------------ feedback round 3

def test_open_does_not_extract(qtbot, win, dem_path):
    assert not win.preview.auto.isChecked()            # auto preview off by default
    win.open_raster(dem_path)
    qtbot.wait(300)
    assert not win.preview_runner.busy and not win._preview_timer.isActive()
    assert win.preview.result is None
    assert not win.preview.stale_banner.isHidden()
    assert 'No preview yet' in win.preview.stale_text.text()
    # selecting another tile does not extract either
    win.preview.tile.setCurrentIndex(3)
    qtbot.wait(300)
    assert not win.preview_runner.busy


def test_banner_names_other_tile(qtbot, win, dem_path, tmp_path):
    from pylineament.gui import pipeline
    win.preview.auto.setChecked(False)
    win.open_raster(dem_path)
    first = win.tile
    res = pipeline.preview_tile(dem_path, first, win.params_panel.params().to_dict(),
                                str(tmp_path))
    win._preview_done(0, res)
    assert win.preview.result is res and len(win.tiles) > 4
    other = next(t for t in win.tiles if t != first)
    win.preview.tile.setCurrentIndex(win.preview.tile.findData(other.n))
    # the tile is shown at once, without the lines of the other tile
    assert win.preview.result is None and win.preview._base['tile'] == other
    assert win.preview.plot.image.image is not None
    assert 'No preview yet' in win.preview.stale_text.text()
    win.preview.tile.setCurrentIndex(win.preview.tile.findData(first.n))
    assert win.preview.result is res                     # back: the stored preview is shown again

def test_topography_range_and_palette(qtbot, win, dem_path):
    import numpy as np
    win.open_raster(dem_path)
    t = win.style_panel.current_style()['topo']
    v = win.raster.display[np.isfinite(win.raster.display)]
    lo, hi = np.percentile(v, [2, 98])
    assert abs(t['vmin'] - lo) < 0.01 and abs(t['vmax'] - hi) < 0.01
    m = win.map
    assert m.background.currentText() == 'Elevation + hillshade' and m.legend.isVisibleTo(m)
    assert m.legend_items()[1][0] == 'gradient'
    img1 = m._images[win.raster.path].image.copy()
    assert img1.ndim == 3 and img1.shape[2] == 4
    sp = win.style_panel
    sp.palette.setCurrentIndex(sp.palette.findData('viridis'))
    img2 = m._images[win.raster.path].image.copy()
    assert not np.array_equal(img1, img2)
    # min/max: full range and manual values
    sp.range_requested.emit('full')
    t = sp.current_style()['topo']
    assert abs(t['vmin'] - v.min()) < 0.01 and abs(t['vmax'] - v.max()) < 0.01
    sp.vmax.setValue(t['vmin'] - 5)                   # invalid range is corrected
    t = sp.current_style()['topo']
    assert t['vmax'] > t['vmin']
    # overlay strength changes the shaded background, not the plain elevation one
    sp.hs_opacity.setValue(0.0)
    shaded0 = m._images[win.raster.path].image.copy()
    m.background.setCurrentText('Elevation')
    assert np.array_equal(m._images[win.raster.path].image, shaded0)
    m.background.setCurrentText('Hillshade')
    assert m._images[win.raster.path].image.ndim == 2 and m.legend_items()[0] == ('title', 'Hillshade (315°, 45°)')


def test_preview_dem_backgrounds(qtbot, win, small_dem_path, preview_result):
    loaded(win, small_dem_path, preview_result)
    pv = win.preview
    for name in ('Tile DEM', 'Tile DEM + hillshade'):
        pv.background.setCurrentText(name)
        assert pv.plot.image.image.ndim == 3
    before = pv.plot.image.image.copy()
    win.style_panel.reverse.setChecked(True)
    assert not (pv.plot.image.image == before).all()


def test_no_stray_busy_badge(win):
    assert not win.preview.busy.isVisible()


@pytest.mark.parametrize('name, keys, expected', [
    ('eps', '2.5', 2.5), ('z_multip', '3', 3.0), ('downscale', '0.5', 0.5),
    ('thresh', '55', 55), ('n_jobs', '4', 4), ('split_size', '300', 300)])
def test_click_and_type_replaces_value(qtbot, win, name, keys, expected):
    from PyQt5.QtCore import QPoint, Qt
    ed = win.params_panel._editors[name]
    le = ed.lineEdit()
    qtbot.mouseClick(le, Qt.LeftButton, pos=QPoint(le.width() - 3, le.height() // 2))
    qtbot.wait(30)
    qtbot.keyClicks(le, keys)
    qtbot.keyClick(le, Qt.Key_Return)
    assert ed.value() == expected


def test_decimal_point_independent_of_region(win):
    ed = win.params_panel._editors['eps']
    assert ed.locale().decimalPoint() == '.'
    assert ed.textFromValue(1.25) == '1.2500'



def test_azimuths_parameter_in_gui(qtbot, win, small_dem_path, preview_result):
    loaded(win, small_dem_path, preview_result)
    pp = win.params_panel
    assert pp.params().azimuths == 6
    assert win.preview.azimuth.count() == 6 and preview_result['azimuths'] == [0, 30, 60, 90, 120, 150]
    pp.azimuths.setCurrentIndex(pp.azimuths.findData(12))
    assert pp.params().azimuths == 12
    assert not win.preview.stale_banner.isHidden()      # azimuths change the preview
    twelve = dict(preview_result, azimuths=list(range(0, 360, 30)))
    win._preview_done(5, twelve)
    assert win.preview.azimuth.count() == 12


def _crop(src, dst, col, row, w=420, h=300):
    import rasterio
    with rasterio.open(src) as ds:
        win = rasterio.windows.Window(col, row, w, h)
        profile = ds.profile | dict(width=w, height=h, transform=ds.window_transform(win))
        with rasterio.open(dst, 'w', **profile) as out:
            out.write(ds.read(1, window=win), 1)
    return str(dst)


def test_multiple_files(qtbot, win, dem_path, tmp_path, monkeypatch):
    import fiona
    a = _crop(dem_path, tmp_path / 'a.tif', 0, 0)
    b = _crop(dem_path, tmp_path / 'b.tif', 500, 400)
    monkeypatch.setattr(QFileDialog, 'getOpenFileNames', lambda *k, **kw: ([a, b], ''))
    win.open_dialog()
    assert win.files.paths() == [os.path.abspath(a), os.path.abspath(b)]
    assert win.files.checked_paths() == win.files.paths()
    assert win.raster.path == os.path.abspath(a)               # first new file is active
    assert len(win.map.rasters) == 2 and 'Run extraction (2 files)' in win.run_button.text()
    # adding the same file again does nothing
    win.add_files([a])
    assert len(win.files.paths()) == 2
    # only checked files are drawn
    win.files.set_checked(os.path.abspath(b), False)
    assert [r.path for r in win.map.rasters] == [os.path.abspath(a)]
    win.files.set_checked(os.path.abspath(b), True)
    # selecting a row makes it the active file
    win.files.set_current(os.path.abspath(b))
    assert win.raster.path == os.path.abspath(b)

    # separate shapefiles (default)
    assert win.export_separately.isChecked()
    out_dir = tmp_path / 'sep'
    out_dir.mkdir()
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *k, **kw: str(out_dir))
    with qtbot.waitSignal(win.runner.finished, timeout=600_000):
        win.run_extraction()
    for stem in ('a', 'b'):
        assert (out_dir / f'{stem}_lineaments.shp').exists()
        assert (out_dir / f'{stem}_lineaments_params.json').exists()
    assert set(win.file_results) == {os.path.abspath(a), os.path.abspath(b)}
    assert win.result is win.file_results[os.path.abspath(b)]['res']   # active file's result
    win.files.set_current(os.path.abspath(a))
    assert win.result is win.file_results[os.path.abspath(a)]['res']

    # one merged shapefile with a source column
    win.export_separately.setChecked(False)
    merged = str(tmp_path / 'merged.shp')
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *k, **kw: (merged, ''))
    with qtbot.waitSignal(win.runner.finished, timeout=600_000):
        win.run_extraction()
    n = sum(len(win.file_results[p]['res']['lines']) for p in win.files.paths())
    with fiona.open(merged) as shp:
        assert len(shp) == n
        assert {f['properties']['source'] for f in shp} == {'a.tif', 'b.tif'}

    # delete button and Clean up
    win.files.remove(os.path.abspath(a))
    assert win.files.paths() == [os.path.abspath(b)] and os.path.abspath(a) not in win.rasters
    assert win.raster.path == os.path.abspath(b)
    win.files.clean_button.click()
    assert win.files.paths() == [] and win.raster is None and not win.act_run.isEnabled()


def test_map_click_and_double_click(qtbot, win, dem_path):
    win.open_raster(dem_path)
    win.tabs.setCurrentWidget(win.map)
    x, y, w, h = win.raster.tile_rect(win.tiles[1])
    win.map.tile_clicked.emit(x + w / 2, y + h / 2)      # single click: select only
    assert win.tile == win.tiles[1] and win.tabs.currentWidget() is win.map
    assert win.preview._base['tile'] == win.tiles[1]
    x, y, w, h = win.raster.tile_rect(win.tiles[2])
    win.map.tile_double_clicked.emit(x + w / 2, y + h / 2)
    assert win.tile == win.tiles[2] and win.tabs.currentWidget() is win.preview
    assert win.preview.plot.image.image is not None      # the tile is visible before any preview


def test_edge_method_and_backgrounds(qtbot, win, dem_path):
    import numpy as np
    from pylineament.gui.params import EDGE_METHODS, Params
    win.open_raster(dem_path)
    pp = win.params_panel
    assert pp.params().edge_method == 'prewitt' and pp.params().edge_cutoff == 100
    pp.edge_method.setCurrentIndex(pp.edge_method.findData('farid'))
    p = pp.params()
    assert p.edge_method == 'farid' and p.edge_cutoff == 38      # rescaled to the new filter
    assert pp.edge_cutoff.maximum() == EDGE_METHODS['farid'][2]
    assert p.tile_kwargs()['edge_method'] == 'farid'
    assert Params.from_dict({'edge_method': 'sobel'}).edge_cutoff == 105
    m = win.map
    m.background.setCurrentText('Edge cut-off')
    assert m.azimuth.isVisible() or not m.isVisible()
    img = m._images[win.raster.path].image
    frac = np.nanmean(img)
    assert 0.02 < frac < 0.6
    pp.edge_cutoff.setValue(20)                                 # the cut-off adjusts at once
    assert np.nanmean(m._images[win.raster.path].image) > frac
    m.background.setCurrentText('Edge magnitude')
    m.background.setCurrentText('As imported')
    rgba = m._images[win.raster.path].image
    assert rgba.ndim == 3 and rgba.shape[2] == 4
    pv = win.preview
    pv.background.setCurrentText('Edge cut-off')
    a = pv.plot.image.image.copy()
    pp.edge_cutoff.setValue(10)
    assert pv.plot.image.image.mean() > a.mean()


def test_library_edge_methods(dem_path):
    import numpy as np
    import pylineament as ln
    import rasterio
    dem = rasterio.open(dem_path).read(1).astype(float)[:200, :200]
    base, _, _ = ln.extract_lineament_points(dem)
    same, _, _ = ln.extract_lineament_points(dem, edge_method='prewitt', edge_cutoff=100)
    assert [len(d) for d in base] == [len(d) for d in same]
    for m in ln.EDGE_METHODS:
        e = ln.edge_magnitude(np.ones((5, 5)), m)
        assert e.shape == (5, 5)
        ln.extract_lineament_points(dem, edge_method=m)
    more, _, _ = ln.extract_lineament_points(dem, edge_cutoff=60)
    assert sum(map(len, more)) >= sum(map(len, base))


def test_elevation_limit(qtbot, win, dem_path):
    from pylineament.gui.params import Params
    win.open_raster(dem_path)
    pp, m = win.params_panel, win.map
    p = pp.params()
    assert p.elev_limit and p.elev_bottom == 10 and p.elev_top is None   # v1.2 rule by default
    assert p.tile_kwargs()['elev_min'] == 10 and p.tile_kwargs()['elev_max'] is None
    assert 'above 10' in _legend(m)
    pp.elev_top.setText('500')
    pp.elev_top.editingFinished.emit()
    p = pp.params()
    assert p.elev_top == 500 and m.elev_limit == (10, 500)
    img = m._images[win.raster.path].image
    hidden = img[..., 3] == 0
    expect = (win.raster.display > 500)[::-1]
    assert hidden[expect].all() and hidden.mean() > 0.05
    assert '10 – 500' in _legend(m)
    pp.elev_bottom.setText('600')                        # bottom above top: refused
    pp.elev_bottom.editingFinished.emit()
    assert pp.elev_bottom.text() == '10' and pp.params().elev_bottom == 10
    pp.elev_limit.setChecked(False)                      # off: no limit, whole DEM shown
    p = pp.params()
    assert p.elev_range() == (None, None) and m.elev_limit is None
    assert not pp.elev_top.isEnabled() and 'elevation limit' not in _legend(m)
    assert (m._images[win.raster.path].image[..., 3] > 0).all()
    q = Params.from_dict(p.to_dict())
    assert q == p
    assert Params.from_dict({}).elev_bottom == 10      # old parameter files keep the v1.2 rule
    with pytest.raises(ValueError):
        Params(elev_bottom=5, elev_top=1).validate()


def test_library_elevation_limit(dem_path):
    import numpy as np
    import pylineament as ln
    import rasterio
    dem = rasterio.open(dem_path).read(1).astype(float)[:200, :200]
    assert ln.elevation_mask(np.array([5.0, 10.0, 11.0, np.nan])).tolist() == [False, False, True, False]
    assert ln.elevation_mask(np.array([5.0, 50.0]), None, 20).tolist() == [True, False]
    base, _, _ = ln.extract_lineament_points(dem)
    same, _, _ = ln.extract_lineament_points(dem, elev_min=10, elev_max=None)
    assert [len(d) for d in base] == [len(d) for d in same]
    top = np.nanmedian(dem)
    cut, _, _ = ln.extract_lineament_points(dem, elev_min=None, elev_max=top)
    for d in cut:
        assert (d['elev'] <= top).all()
    assert sum(map(len, cut)) < sum(map(len, base))


def _legend(view):
    return ' | '.join(str(it[-1] if it[0] != 'dots' else it[1]) for it in view.legend_items())


def test_legends(qtbot, win, small_dem_path, preview_result):
    loaded(win, small_dem_path, preview_result)
    m, pv = win.map, win.preview
    text = _legend(m)
    assert 'tile grid' in text and 'selected tile' in text and 'preview lines' in text
    m.show_grid.setChecked(False)
    assert 'tile grid' not in _legend(m)
    m.show_legend.setChecked(False)
    assert not m.legend.isVisibleTo(m)
    m.show_legend.setChecked(True)
    assert m.legend.isVisibleTo(m) and m.legend.width() > 50
    text = _legend(pv)
    assert 'final lines' in text and 'edge points' in text and pv.legend_box.isVisibleTo(pv)
    pv.show_final.setChecked(False)
    assert 'final lines' not in _legend(pv)
    pv.background.setCurrentText('Edge cut-off')
    assert 'magnitude > 100' in _legend(pv)


def test_version_matches_pyproject():
    import os
    import tomllib
    import pylineament
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, 'pyproject.toml'), 'rb') as f:
        assert tomllib.load(f)['project']['version'] == pylineament.__version__


def test_update_versions():
    from pylineament.gui.updates import is_newer, parse_release, parse_version
    assert parse_version('v1.10.2') == (1, 10, 2) and parse_version('1.1.0b') == (1, 1, 0)
    assert is_newer('1.4.0', '1.3.0') and is_newer('2.0', '1.9.9')
    assert not is_newer('1.3.0', '1.3.0') and not is_newer('1.2.9', '1.3.0')
    rel = parse_release({'tag_name': 'v9.0.0', 'html_url': 'https://x/rel',
                         'assets': [{'name': 'src.zip', 'browser_download_url': 'https://x/z'},
                                    {'name': 'pylineament-9.0.0-setup.exe',
                                     'browser_download_url': 'https://x/setup.exe'}]})
    assert rel['version'] == '9.0.0' and rel['download'] == 'https://x/setup.exe'
    assert parse_release({'tag_name': '9.0'})['download'] is None


def _fake_release(version):
    return {'version': version, 'tag': version, 'name': version, 'page': 'https://example.org/r',
            'download': 'https://example.org/setup.exe', 'notes': '', 'published': '2027-01-01'}


def test_update_banner(qtbot, win, monkeypatch):
    opened = []
    monkeypatch.setattr(win, '_open_url', opened.append)
    win.update_checker._fetch = lambda: _fake_release('99.0.0')
    win.check_updates()
    qtbot.waitUntil(lambda: win.update_bar.isVisibleTo(win), timeout=5000)
    assert '99.0.0' in win.update_text.text()
    win.update_download.click()
    assert opened == ['https://example.org/setup.exe']
    win._skip_release()                                   # skipped: not shown at startup
    assert not win.update_bar.isVisibleTo(win)
    win.check_updates()
    qtbot.wait(500)
    assert not win.update_bar.isVisibleTo(win)
    win.act_auto_update.setChecked(False)                 # startup check off: nothing fetched
    calls = []
    win.update_checker._fetch = lambda: calls.append(1) or _fake_release('99.0.0')
    win.check_updates()
    qtbot.wait(300)
    assert calls == []


def test_update_none_and_failure_silent_at_startup(qtbot, win):
    win.update_checker._fetch = lambda: _fake_release('0.1.0')
    win.check_updates()
    qtbot.waitUntil(lambda: not win.update_checker.busy, timeout=5000)
    qtbot.wait(100)
    assert not win.update_bar.isVisibleTo(win)

    def boom():
        raise OSError('offline')
    win.update_checker._fetch = boom
    win.check_updates()                                   # no dialog at startup
    qtbot.waitUntil(lambda: not win.update_checker.busy, timeout=5000)
    qtbot.wait(100)
    assert not win.update_bar.isVisibleTo(win)
