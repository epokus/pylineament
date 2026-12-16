import os

from PyQt5.QtGui import QImageReader
from PyQt5.QtWidgets import QTextBrowser

from ..params import AZIMUTH_SETS, CLUSTERINGS, EDGE_METHODS, LINE_FITS, SPECS, Params

_CSS = """
<style>
 body { font-size: 10pt; }
 h2 { margin-top: 18px; color: #1f4e79; }
 h3 { margin-top: 12px; }
 td, th { padding: 3px 8px; vertical-align: top; }
 th { background: #e8eef5; text-align: left; }
 .key { background: #f1f1f1; border: 1px solid #ccc; padding: 0 4px; font-family: Consolas; }
 .tip { background: #fff8e1; border-left: 4px solid #f2b400; padding: 6px; }
 .cap { color: #555; font-size: 9pt; }
 .num { background: #d81b60; color: white; font-weight: bold; padding: 0 5px; }
</style>
"""


def _param_table():
    d = Params()
    rows = []
    for name, (label, lo, hi, _step, _dec, tip) in SPECS.items():
        rows.append(f'<tr><td><b>{label}</b><br><code>{name}</code></td>'
                    f'<td>{getattr(d, name)}</td><td>{lo} – {hi}</td><td>{tip}</td></tr>')
    fits = '; '.join(f'<code>{k}</code>: {v}' for k, v in LINE_FITS.items())
    rows.append(f'<tr><td><b>Line fit</b><br><code>line_fit</code></td><td>{d.line_fit}</td>'
                f'<td>ols, tls</td><td>{fits}</td></tr>')
    cl = '; '.join(f'<code>{k}</code>: {v}' for k, v in CLUSTERINGS.items())
    rows.append(f'<tr><td><b>Clustering</b><br><code>clustering</code></td><td>{d.clustering}</td>'
                f'<td>global, tile</td><td>{cl}. With <code>global</code>, tiles are used only for '
                'the hillshade and edge filter; edge points of all tiles are clustered together, '
                'so the result does not depend on the tile size.</td></tr>')
    em = '; '.join(f'{v[0]}: default {v[5]:g}, range {v[1]:g}–{v[2]:g}'
                   for v in EDGE_METHODS.values())
    rows.append(f'<tr><td><b>Edge filter</b><br><code>edge_method</code></td>'
                f'<td>{d.edge_method}</td><td>{", ".join(EDGE_METHODS)}</td><td>Edge filter '
                'applied to every hillshade. Prewitt is the filter of v1.0–1.2; Sobel and Scharr '
                'weight the centre row more (Scharr is the most rotation-invariant); Roberts cross '
                'uses 2×2 diagonal differences (sharpest, most sensitive to noise); Farid uses 5×5 '
                'filters (smoothest).</td></tr>')
    rows.append(f'<tr><td><b>Edge cut-off</b><br><code>edge_cutoff</code></td>'
                f'<td>{d.edge_cutoff:g}</td><td>depends on the filter</td><td>Pixels whose edge '
                f'magnitude is above this value become edge points. Each filter has its own range '
                f'and default ({em}); the defaults keep about the same share of pixels, and '
                'changing the filter rescales the value. Lower: more, noisier edge points; '
                'higher: only the sharpest edges.</td></tr>')
    rows.append('<tr><td><b>Elevation limit</b><br><code>elev_limit</code>, <code>elev_bottom'
                '</code>, <code>elev_top</code></td><td>on, 10, empty</td><td>any; empty = no '
                'limit</td><td>When checked, only edge points with bottom &lt; elevation &le; top '
                'are used, and the overview and tile preview show only the DEM within the limit '
                '(the rest is transparent; see the legend above the map). Leave a field empty for '
                'no limit on that side. The default (above 10) is the fixed rule up to v1.2, which '
                'ignores sea level and flat coastal areas; uncheck it to use every elevation. In '
                'Python: <code>elev_min</code> / <code>elev_max</code> '
                '(<code>None</code> = no limit).</td></tr>')
    sets = '; '.join(f'<b>{n}</b>: {label}' for n, (_, label) in AZIMUTH_SETS.items())
    rows.append(f'<tr><td><b>Azimuths</b><br><code>azimuths</code></td><td>{d.azimuths}</td>'
                f'<td>6, 12</td><td>Hillshade illumination directions ({sets}). With the light at '
                'the horizon, az and az + 180° give identical edges, so 6 directions cover every '
                'orientation. 12 reproduces v1.0.1; the results differ by about 0.1 % of the '
                'lines.</td></tr>')
    return ('<table cellspacing="0" border="1" style="border-collapse:collapse">'
            '<tr><th>Parameter</th><th>Default</th><th>Range</th><th>Meaning</th></tr>'
            + ''.join(rows) + '</table>')


# screenshots, made with tools/make_help_screenshots.py
GUI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELP_DIR = os.path.join(GUI_DIR, 'help')


def _img(name, width, caption):
    path = os.path.join(HELP_DIR, name)
    if not os.path.exists(path):
        return ''
    width = min(width, QImageReader(path).size().width())   # never enlarge
    return (f'<p align="center"><img src="{name}" width="{width}"><br>'
            f'<span class="cap">{caption}</span></p>')


def _n(k):
    return f'<span class="num">&nbsp;{k}&nbsp;</span>'


def help_html(width=900):
    w = max(400, width)
    return _CSS + f"""
<a name="top"></a>
<table width="100%" cellspacing="0"><tr>
<td valign="middle"><h1>How to use Pylineament</h1></td>
<td align="right" valign="middle"><a href="https://sedstrat-lab.com"><img src="sedstrat_mark.png" height="48"></a><br>
<span class="cap">Developed at Sedstrat-lab</span></td>
</tr></table>
<p>Pylineament extracts geological lineaments from a DEM. It builds hillshades lit from the horizon
from 6 azimuths (0–150°; azimuths 180° apart give the same edges, so these cover every direction),
detects edges with an edge filter (Prewitt by default; also Sobel, Scharr, Roberts or Farid) and
an adjustable cut-off, clusters the edge pixels with DBSCAN, fits a straight line to
each cluster and finally merges nearby segments.</p>

<h2>The window</h2>
{_img('01_main_window.jpg', w, 'The main window with two DEMs in the file list.')}
<table cellspacing="0">
<tr><td>{_n(1)}</td><td><b>Open DEMs</b> (<span class="key">Ctrl+O</span>): select one or more files.
  You can also drag files onto the window.</td></tr>
<tr><td>{_n(2)}</td><td><b>Files</b>: every opened DEM. Checked files are shown on the map and
  processed by <i>Run extraction</i>; the selected row is the <i>active</i> file. ✕ removes a
  file from the list, <i>Add files…</i> adds more and <i>Clean up</i> empties the list (the files
  on disk are never changed).</td></tr>
<tr><td>{_n(3)}</td><td><b>Raster</b>: size, coordinate system, pixel size and extent of the active
  file.</td></tr>
<tr><td>{_n(4)}</td><td><b>Parameters</b> of the extraction, the same for all files. Hover over a name
  for a short explanation; all are described in the <a href="#parameters">table below</a>.</td></tr>
<tr><td>{_n(5)}</td><td><b>Export SHP file separately</b> and <b>Run extraction</b>
  (<span class="key">Ctrl+R</span>) of all checked files; see <a href="#multiple">Several
  files</a>.</td></tr>
<tr><td>{_n(6)}</td><td><b>Tabs</b>: Overview, Tile preview, Results and this page.</td></tr>
<tr><td>{_n(7)}</td><td><b>Map</b> of the checked DEMs, with the tile grid of the active file. Click a
  tile to preview it.</td></tr>
<tr><td>{_n(8)}</td><td><b>Log</b>: every message, warning and error.</td></tr>
<tr><td>{_n(9)}</td><td><b>Help</b> (<span class="key">F1</span>) opens this page.</td></tr>
</table>

<h2>Quick start</h2>
<ol>
 <li><b>Open one or more DEMs</b>: <span class="key">Ctrl+O</span>, <i>File &gt; Open DEMs</i>,
     <i>Add files…</i>, or drag GeoTIFFs onto the window. JPEG/PNG images also work (coordinates
     are then in pixels). Click a row of the file list to make it the active file.</li>
 <li><b>Check the tile grid</b> on the <i>Overview</i> tab. The DEM is processed in square tiles
     (<i>Tile size</i>). Click a tile to select it; <b>double-click</b> it to open it in the
     <i>Tile preview</i> tab, which shows the tile at once.</li>
 <li><b>Preview and tune</b> on the <i>Tile preview</i> tab. Nothing is extracted when a DEM is
     opened: press <i>Preview</i> (<span class="key">F5</span>) to extract the lineaments of the
     selected tile. A yellow banner reminds you when the preview is missing or out of date.
     Tick <i>Auto preview</i> (off by default) to recompute automatically half a second after
     each parameter change.</li>
 <li><b>Run the extraction</b>: <span class="key">Ctrl+R</span> or <i>Run extraction…</i>.
     For one file, choose the output shapefile; for several, see below. All tiles are processed in
     parallel; you can cancel at any time with <span class="key">Esc</span>.</li>
 <li><b>Inspect the results</b> on the <i>Results</i> tab (rose diagram, lengths) and on the
     <i>Overview</i>. The parameters are saved next to the shapefile as
     <code>&lt;name&gt;_params.json</code>.</li>
</ol>

<a name="multiple"></a>
<h2>Several files</h2>
<p>All <b>checked</b> files in the file list are processed, one after another, with the same
parameters. Tune the parameters on one file with the tile preview first.</p>
<ul>
 <li><b>Export SHP file separately</b> (checked, the default): choose a folder; each DEM gives
     <code>&lt;DEM name&gt;_lineaments.shp</code> and its <code>_params.json</code>. Existing
     shapefiles are only overwritten after you confirm.</li>
 <li><b>Unchecked</b>: choose one shapefile; it holds the lineaments of all DEMs, with a
     <code>source</code> column naming the DEM of each lineament. The DEMs must have the same
     coordinate system.</li>
</ul>
<p>The status bar shows which file is running and the time left for the whole batch. If one file
fails, the others still run and the failure is listed in the log. After the run, the map shows the
lineaments of all checked files, and the <i>Results</i> tab shows the active file: click another
row to see its results.</p>

<h2>The tabs</h2>
<h3>Overview</h3>
<p>The whole DEM as a hillshade, an elevation map, or an elevation map shaded by the hillshade
(<i>Elevation + hillshade</i>, the default), the tile grid (the selected tile is outlined),
the <b>preview lines</b> of the last previewed tile and the <b>extracted lineaments</b> of the
last full run. Each layer has a checkbox above the map. The <b>legend</b> in the top-right corner
explains the background (colour bar and range, or what the edge pixels are), the elevation limit
and every visible layer; it is part of screenshots. Uncheck <i>Legend</i> to hide it. The edge backgrounds show the
hillshade of one azimuth through the <i>Edge filter</i> (<i>Edge magnitude</i>) and the pixels above
the <i>Edge cut-off</i> (<i>Edge cut-off</i>); they follow the parameters at once, so you can set the
cut-off while looking at the whole DEM (for a large DEM they are computed on a reduced image; the
tile preview is exact). With an <i>Elevation limit</i>, only the DEM within it is shown; the legend
above the map gives the range. <i>As imported</i> shows the file as it is: the colours of a JPEG or PNG,
or the grey values of a DEM. Click a tile to select it, double-click to preview it. The status bar shows the coordinates,
elevation and tile under the cursor.</p>
{_img('04_overview_result.jpg', w, 'Overview after a full run: the extracted lineaments (red) on the '
       'elevation map, and the preview lines of the selected tile (green).')}
<h3>Tile preview</h3>
{_img('02_tile_preview.jpg', w, 'Tile preview: hillshade of one azimuth with the edge points (coloured '
       'by azimuth), the fitted lines (orange) and the final lines (red).')}
<p>Shows each processing step for one tile:</p>
<ul>
 <li><b>Background</b>: the tile DEM (optionally shaded), the hillshade the algorithm sees
     (altitude 0°) for the chosen
     <b>Azimuth</b>, its edge magnitude, or the pixels above the <i>Edge cut-off</i>: the edge
     pixels before clustering. The edge backgrounds follow the <i>Edge filter</i> and
     <i>Edge cut-off</i> at once, without a new preview. A tile with no preview yet shows its DEM
     only.</li>
 <li><b>Edge points</b>: edge pixels that survived clustering, coloured by the azimuth that found
     them. <i>this azimuth only</i> shows one azimuth at a time.</li>
 <li><b>Fitted lines</b>: one straight line per cluster.</li>
 <li><b>Final lines</b>: after merging and simplification. These are what the full run writes.</li>
</ul>
<p>The legend in the top-right corner explains the background, the elevation limit, the colours of
the edge points (by azimuth) and the line layers that are shown.
The line under the map gives the number of points, clusters and lines, and the compute time.
The preview of a tile is identical to what the full extraction produces for that tile.</p>
<h3>Results</h3>
{_img('03_results.jpg', w, 'Results tab: summary, rose diagram, length histogram and scaling '
       'statistics with the log–log plot of the selected method.')}
<p>Number of lineaments, total, mean and median length (km for geographic or metric CRSs), a rose
diagram of azimuths (10° bins, both directions) and a length histogram.
<i>Export CSV…</i> saves the attribute table.</p>
<p><b>Scaling statistics</b> (Bonnet et al. 2001; Clauset et al. 2009), also saved as
<code>&lt;name&gt;_scaling.json</code>. Click a row to see its log–log plot; the red line is the fit.
<b>Grey points are left out of the fit</b>. The default (<i>Auto</i>) range keeps the straight
part of each curve and is described under the plot. Change it with <i>Fit from … to …</i>
(<i>L_min</i> for maximum likelihood) or by dragging the round handles at the ends of the fit
line (they snap to the nearest point). The points are recoloured at once; press
<i>Recalculate</i> to redo the regression with the new range; the table marks a changed range as <i>(custom)</i>, and
the JSON file is updated.</p>
<ul>
 <li><b>Lengths</b>, any positive value: the <i>cumulative</i> exponent c of N(&gt;L) ∝ L<sup>−c</sup>;
     the <i>density</i> exponent a of n(L) ∝ L<sup>−a</sup>, fitted right of the truncation peak;
     and the <i>maximum-likelihood</i> a above L<sub>min</sub> with a bootstrap 95 % range and the
     KS distance (a good power law has a KS of a few hundredths). For a power law a = c + 1.</li>
 <li><b>Spatial pattern</b>, between 1 and 2: the <i>box-counting</i> dimension D of the network
     and the <i>two-point correlation</i> dimension D<sub>2</sub> of the lineament centres.
     Box sizes and radii are set from the map extent and the median length.</li>
 <li><b>Intensity</b>: P20 (lineaments per km²) and P21 (km of lineament per km²), over the
     raster extent including NoData.</li>
</ul>

<a name="parameters"></a>
<h2>Parameters</h2>
{_param_table()}
<p><i>Worker processes</i> and <i>Keep intermediate files</i> only affect the full run, not the
preview. <i>Parameters &gt; Copy as Python</i> copies the equivalent
<code>pylineament.dem_to_shp(...)</code> call, which gives the same result in a notebook.</p>

<h2>Tuning tips</h2>
<ul>
 <li><b>Too many short, noisy lines</b>: raise <i>Min cluster size</i> or <i>Edge cut-off</i>,
     try a smoother <i>Edge filter</i> (Farid), or lower the
     <i>Resample factor</i> (for example 0.5) to smooth small-scale relief.</li>
 <li><b>Too few lines</b>: lower <i>Min cluster size</i>, raise <i>Z multiplier</i> in flat
     terrain, or raise <i>DBSCAN eps</i> to join gaps between edge pixels.</li>
 <li><b>Lines broken into pieces</b>: raise <i>Merge distance</i> and <i>Segment length</i>.</li>
 <li><b>Orientation statistics</b>: use <i>Line fit = TLS</i> (total least squares: perpendicular instead of vertical
     distances). OLS (the v1.0.1 default) biases
     azimuths towards E–W.</li>
 <li><b>Slow preview</b>: a smaller <i>Tile size</i> or a lower <i>Resample factor</i> previews much
     faster. The window stays usable while a preview is computing.</li>
</ul>

<h2>Updates</h2>
<p>At startup Pylineament asks GitHub, in the background, whether a newer release exists
(only the public release list is read; nothing about you or your files is sent). If there is one, a
blue bar at the top of the window offers <i>Download</i> (the installer of the new version),
<i>Release notes</i>, <i>Skip this version</i> and ✕ (hide until the next start). Without internet
nothing is shown. <i>Help &gt; Check for updates…</i> checks at any time;
<i>Help &gt; Check for updates at startup</i> turns the automatic check off. All releases:
<a href="https://github.com/epokus/pylineament/releases">github.com/epokus/pylineament/releases</a>.</p>

<h2>Troubleshooting</h2>
<div class="tip"><b>"No line extracted"</b> under the preview means no cluster was large enough
or no edge pixel passed the edge cut-off. Look at the <i>Edge cut-off</i> background: if it
is almost empty, lower the <i>Edge cut-off</i> or raise the <i>Z multiplier</i>; if it is full but there are no points, lower
<i>Min cluster size</i>. Flat areas never give lines, nor do areas outside the
<i>Elevation limit</i> (by default at or below 10 m): they are hidden on the map.</div>
<ul>
 <li>Every message, warning and error is written to the <b>Log</b> panel
     (<i>View &gt; Log</i>).</li>
 <li>If one tile fails during a run, the other tiles still finish and the failure is listed in the
     log and the Results summary.</li>
 <li>With <i>Clustering = Global</i> (the default) lineaments continue across tile edges. With
     <i>Clustering = Tile</i> each tile is clustered on its own, so lines are cut at tile edges; use a
     larger tile size if long lineaments matter.</li>
</ul>

<h2>Styles</h2>
{_img('05_style.jpg', w, 'The Style tab on the left.')}
<p><b>Topography</b>: choose the elevation <i>palette</i> (Terrain, Hypsometric, Grey, Viridis,
…, optionally reversed) and the <i>minimum</i> and <i>maximum</i> elevation it spans. The range is
set to the 2–98 % percentiles of the DEM when a file is opened; <i>Auto</i> and <i>Full range</i>
reset it. <i>Hillshade overlay</i> sets how strongly the hillshade shades the colours in the
<i>Elevation + hillshade</i> backgrounds (0 = colour only, 1 = fully shaded). These settings only
change the display, never the extraction.</p>
<p>The <i>Style</i> tab on the left also sets the colour (including transparency), width and dash style
of every line layer, and the symbol, size, opacity and colouring of the edge points. Styles are
remembered between sessions.</p>

<h2>About</h2>
<table cellspacing="0"><tr>
<td valign="top"><a href="https://sedstrat-lab.com"><img src="sedstrat_logo.png" width="220"></a></td>
<td valign="top" style="padding-left:16px">
<p><b>Pylineament</b> is developed at <b>Sedstrat-lab</b>
(<a href="https://sedstrat-lab.com">sedstrat-lab.com</a>). It is open source under the MIT licence;
source code, issues and releases are at
<a href="https://github.com/epokus/pylineament">github.com/epokus/pylineament</a>.</p>
</td></tr></table>
"""


class HelpView(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenExternalLinks(True)
        self.setSearchPaths([HELP_DIR, GUI_DIR])
        self._width = None
        self._render()

    def _render(self):
        """Screenshots fill the page width (up to their own size)."""
        w = min(1400, self.viewport().width() - 40)
        w = max(400, w // 50 * 50)
        if w == self._width:
            return
        pos = self.verticalScrollBar().value()
        self._width = w
        self.setHtml(help_html(w))
        self.verticalScrollBar().setValue(pos)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._render()
