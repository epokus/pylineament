"""Scaling statistics of a lineament map.

The methods follow Bonnet et al. (2001), "Scaling of fracture systems in geological media",
and Clauset et al. (2009) for the maximum-likelihood fit. Two kinds of number are produced:

Lengths (how many short versus long lineaments; any positive value)
  * cumulative   N(>L) ~ L^-c                    least squares on log N(>L), log L
  * density      n(L) = N(L, L+dL) / (dL A) ~ L^-a   least squares on log-spaced classes
  * mle          maximum-likelihood a above L_min, L_min chosen by the Kolmogorov-Smirnov
                 distance, with a bootstrap 95 % range
  For a power law, a = c + 1.

Spatial pattern (how the network fills the map; between 1 and 2 in a map)
  * box_counting   N(boxes) ~ s^-D
  * correlation    C(r) ~ r^D2, two-point correlation of the lineament centres

Plus the intensities P20 (lineaments per unit area) and P21 (length per unit area).

Box sizes and radii are set from the extent of the map and the median lineament length, so the
same code works for a 50 km crop and a 400 km region. Everything is computed in kilometres when
the coordinates are geographic or in metres; otherwise in the map units as given.
"""

import numpy as np
from scipy.spatial import cKDTree

KM_PER_DEG_X = 111.320  # times cos(latitude)
KM_PER_DEG_Y = 110.574


# ----------------------------------------------------------------------------- geometry
def endpoints(lines, geographic=False, scale=1.0):
    """(n, 4) array x0, y0, x1, y1 in a planar frame.

    geographic: lon/lat converted to km with a local equirectangular projection.
    Otherwise coordinates are multiplied by `scale` (0.001 turns metres into km).
    """
    E = np.c_[lines['min_x'], lines['min_y'], lines['max_x'], lines['max_y']].astype(float)
    if geographic and len(E):
        c = np.cos(np.radians(np.mean(E[:, [1, 3]])))
        return E * [KM_PER_DEG_X * c, KM_PER_DEG_Y, KM_PER_DEG_X * c, KM_PER_DEG_Y]
    return E * scale


def _extent(K):
    x, y = K[:, [0, 2]], K[:, [1, 3]]
    return x.min(), y.min(), x.max() - x.min(), y.max() - y.min()


def _linfit(x, y):
    """Least squares y = s x + b on log10 values; returns slope, intercept, R2."""
    s, b = np.polyfit(x, y, 1)
    ss = np.sum((y - y.mean()) ** 2)
    r2 = 1 - np.sum((y - (s * x + b)) ** 2) / ss if ss > 0 else 1.0
    return float(s), float(b), float(r2)


# ----------------------------------------------------------------------------- lengths
# Each fitted section stores its curve (x, y), the points used in the fit, and the default
# ('auto') fit range, so that refit() can change the range without recomputing the curve.
FITS = {  # section: (x key, y key, result key, sign of slope, rule for the auto range)
    'cumulative': ('L', 'N', 'c', -1,
                   'lengths where at most 50 % of the lineaments are longer: the flat, '
                   'truncated part at short lengths is left out'),
    'density': ('L', 'n', 'a', -1,
                'classes right of the peak (shorter lineaments are under-counted: truncation) '
                'up to the last class with at least 3 lineaments'),
    'box_counting': ('sizes', 'counts', 'D', -1,
                     'box sizes from half the median length (smaller boxes hold a piece of one '
                     'line, D -> 1) to 1/8 of the map extent (larger boxes: the map is almost '
                     'full, D -> 2)'),
    'correlation': ('r', 'C', 'D2', 1,
                    'radii from the median length (closer pairs are removed by min_dist) to 1/8 '
                    'of the map extent (larger radii are biased by the map edge)'),
}


def refit(section, name, lo=None, hi=None):
    """Refit one section ('cumulative', 'density', 'box_counting', 'correlation') between
    lo and hi (x units; None = the section's auto range). Returns an updated copy."""
    xk, yk, rk, sign, _ = FITS[name]
    x, y = np.asarray(section[xk], float), np.asarray(section[yk], float)
    lo = section['auto_from'] if lo is None else lo
    hi = section['auto_to'] if hi is None else hi
    keep = (x >= lo * 0.999) & (x <= hi * 1.001) & (y > 0)
    out = {k: v for k, v in section.items() if k not in ('intercept', 'fit_from', 'fit_to')}
    out.update(used=keep.tolist(), lo=float(lo), hi=float(hi), points=int(keep.sum()))
    if np.unique(x[keep]).size < 2:
        out.update({rk: np.nan, 'R2': np.nan})
        return out
    sl, b, r2 = _linfit(np.log10(x[keep]), np.log10(y[keep]))
    out.update({rk: sign * sl, 'intercept': b, 'R2': r2,
                'fit_from': float(x[keep].min()), 'fit_to': float(x[keep].max())})
    return out


def _section(name, x, y, auto_from, auto_to, **extra):
    d = dict({FITS[name][0]: np.asarray(x).tolist(), FITS[name][1]: np.asarray(y).tolist()},
             auto_from=float(auto_from), auto_to=float(auto_to), rule=FITS[name][4], **extra)
    return refit(d, name)


def cumulative_fit(L, n_classes=20, max_frac=0.5):
    """Cumulative exponent c of N(>L) ~ L^-c.

    N(>L) is evaluated at n_classes log-spaced lengths; by default the fit uses the lengths
    where at most max_frac of the lineaments are longer (leaving out the flat, truncated part).
    """
    s = np.sort(L)
    e = np.logspace(np.log10(s[0]), np.log10(s[-1]), n_classes + 1)[:-1]
    N = len(s) - np.searchsorted(s, e, side='right')
    keep = (N > 0) & (N <= max_frac * len(s))
    lo, hi = (e[keep].min(), e[keep].max()) if keep.any() else (e[-1], e[-1])
    return _section('cumulative', e, N, lo, hi)


def density_fit(L, area, n_bins=15, min_count=3):
    """Exponent a of the density distribution n(L) = N(L, L+dL) / (dL A) ~ L^-a.

    Fitted from the class right of the peak (truncation) to the last class with >= min_count
    lineaments; empty classes are left out.
    """
    e = np.logspace(np.log10(L.min()), np.log10(L.max() * 1.0001), n_bins + 1)
    cnt = np.histogram(L, e)[0]
    mid = np.sqrt(e[:-1] * e[1:])
    n = cnt / np.diff(e) / area
    peak = int(np.argmax(n * (cnt > 0)))
    full = np.flatnonzero(cnt >= min_count)
    last = int(full.max()) if full.size else peak
    return _section('density', mid, n, e[peak + 1], e[last + 1], count=cnt.tolist())


def _mle_a(x, lmin):
    return 1 + len(x) / np.sum(np.log(x / lmin))


MLE_RULE = ('lengths at or above L_min; the default L_min is the one that minimises the KS '
            'distance between the data and the power-law model (Clauset et al. 2009)')


def mle_at(L, lmin, n_boot=500, seed=0, auto_lmin=None):
    """Maximum-likelihood exponent a of the lengths >= lmin, with KS distance and a bootstrap
    95 % range (lmin fixed)."""
    s = np.sort(np.asarray(L, float))
    x = s[np.searchsorted(s, lmin):]
    auto = float(lmin if auto_lmin is None else auto_lmin)
    if len(x) < 2 or lmin <= 0:
        return dict(a=np.nan, c=np.nan, ks=np.nan, lmin=float(lmin), auto_lmin=auto, n_tail=len(x),
                    ci95=[np.nan, np.nan], rule=MLE_RULE)
    a = _mle_a(x, lmin)
    ks = np.max(np.abs(np.arange(1, len(x) + 1) / len(x) - (1 - (x / lmin) ** (1 - a))))
    rng = np.random.default_rng(seed)
    boot = []
    for _ in range(n_boot):
        b = rng.choice(s, len(s))
        b = b[b >= lmin]
        if len(b) > 1:
            boot.append(_mle_a(b, lmin))
    ci = np.percentile(boot, [2.5, 97.5]).tolist() if boot else [np.nan, np.nan]
    # data and model complementary CDF, thinned for drawing; the data below lmin are drawn grey
    idx = np.unique(np.linspace(0, len(x) - 1, min(len(x), 300)).astype(int))
    below = s[s < lmin]
    jdx = np.unique(np.linspace(0, len(below) - 1, min(len(below), 100)).astype(int)) \
        if len(below) else np.zeros(0, int)
    return dict(a=float(a), c=float(a - 1), ks=float(ks), lmin=float(lmin), auto_lmin=auto,
                n_tail=int(len(x)), ci95=ci, rule=MLE_RULE,
                ccdf_L=x[idx].tolist(), ccdf=(1 - idx / len(x)).tolist(),
                model=((x[idx] / lmin) ** (1 - a)).tolist(),
                below_L=below[jdx].tolist(), below_frac=(1 - jdx / len(s)).tolist())


def mle_fit(L, n_boot=500, n_lmin=150, min_tail=50, seed=0):
    """Maximum-likelihood power law (Clauset et al. 2009).

    For each candidate L_min (quantiles of L) the exponent is a = 1 + n / sum(ln(L_i / L_min));
    the L_min with the smallest KS distance between the data and the model is kept. The 95 %
    range of a comes from a bootstrap with L_min fixed.
    """
    s = np.sort(L)
    best = None
    for lmin in np.unique(np.quantile(s, np.linspace(0, 0.97, n_lmin))):
        x = s[np.searchsorted(s, lmin):]
        if len(x) < min_tail or lmin <= 0:
            continue
        a = _mle_a(x, lmin)
        ks = np.max(np.abs(np.arange(1, len(x) + 1) / len(x) - (1 - (x / lmin) ** (1 - a))))
        if best is None or ks < best[0]:
            best = (float(ks), float(lmin), float(a), len(x))
    lmin = best[1] if best is not None else s[0]
    return mle_at(s, lmin, n_boot=n_boot, seed=seed)


# ----------------------------------------------------------------------------- spatial
def box_counting(K, n_sizes=9, fit_range=None):
    """Box-counting dimension D of the network: N(boxes) ~ s^-D.

    Box sizes halve from half the map extent. Lineaments are sampled every quarter of the
    smallest box. By default the fit uses sizes from half the median length (below that a box
    holds a piece of one line, D -> 1) to 1/8 of the extent (above that the map is almost full,
    D -> 2).
    """
    x0, y0, w, h = _extent(K)
    E = max(w, h)
    sizes = E / 2.0 ** np.arange(1, n_sizes + 1)
    sizes = sizes[::-1]
    step = sizes[0] / 4
    seg = np.hypot(K[:, 2] - K[:, 0], K[:, 3] - K[:, 1])
    nseg = np.maximum(np.ceil(seg / step).astype(int), 1)
    t = np.concatenate([np.linspace(0, 1, n + 1) for n in nseg])
    i = np.repeat(np.arange(len(K)), nseg + 1)
    px = K[i, 0] + t * (K[i, 2] - K[i, 0]) - x0
    py = K[i, 1] + t * (K[i, 3] - K[i, 1]) - y0
    counts = []
    for sz in sizes:
        ix = np.floor(px / sz).astype(np.int64)
        iy = np.floor(py / sz).astype(np.int64)
        counts.append(int(np.unique(ix * (iy.max() + 1) + iy).size))
    counts = np.array(counts)
    lo, hi = fit_range or (np.median(seg) / 2, E / 8)
    if ((sizes >= lo * 0.999) & (sizes <= hi * 1.001)).sum() < 3:
        m = len(sizes) // 2  # small map: the three middle sizes
        lo, hi = sizes[max(0, m - 1)], sizes[min(len(sizes) - 1, m + 1)]
    local = -np.diff(np.log10(counts)) / np.diff(np.log10(sizes))
    return _section('box_counting', sizes, counts, lo, hi, local_slope=local.tolist())


def correlation_dim(K, n_radii=12, fit_range=None, max_points=20000, seed=0):
    """Two-point correlation dimension D2 of the lineament centres: C(r) ~ r^D2.

    C(r) is the fraction of pairs of centres closer than r. Radii are log-spaced from the
    median length to 1/8 of the map extent (larger radii are biased by the map edge;
    below the median length, min_dist removes close pairs). Maps with more than max_points
    lineaments use a random subset of max_points centres.
    """
    M = np.c_[(K[:, 0] + K[:, 2]) / 2, (K[:, 1] + K[:, 3]) / 2]
    _, _, w, h = _extent(K)
    E = max(w, h)
    seg = np.hypot(K[:, 2] - K[:, 0], K[:, 3] - K[:, 1])
    rmin = max(np.median(seg) / 4, E / 2 ** 10)
    radii = np.logspace(np.log10(rmin), np.log10(E / 2), n_radii)
    if len(M) > max_points:  # a random subset gives an unbiased C(r), much faster
        M = M[np.random.default_rng(seed).choice(len(M), max_points, replace=False)]
    t = cKDTree(M)
    pairs = t.count_neighbors(t, radii).astype(float) - len(M)  # ordered pairs, self excluded
    C = pairs / (len(M) * (len(M) - 1))
    lo, hi = fit_range or (np.median(seg), E / 8)
    if ((radii >= lo * 0.999) & (radii <= hi * 1.001) & (C > 0)).sum() < 3:
        pos = radii[C > 0]  # small map: the radii up to a quarter of the extent
        lo, hi = (pos.min() if pos.size else radii[0]), E / 4
    return _section('correlation', radii, C, lo, hi)


# ----------------------------------------------------------------------------- all
def scaling_summary(lines, geographic=False, scale=1.0, area=None, n_boot=500):
    """All scaling statistics of a lineament table (columns min_x, min_y, max_x, max_y).

    area: map area in the output units squared (km2 for geographic/metric data); defaults to
    the bounding box of the lineaments. Returns a dict with one entry per method; fits that
    cannot be made (too few lineaments) give NaN.
    """
    K = endpoints(lines, geographic, scale)
    L = np.hypot(K[:, 2] - K[:, 0], K[:, 3] - K[:, 1])
    ok = L > 0
    K, L = K[ok], L[ok]
    if len(L) < 10:
        raise ValueError(f'need at least 10 lineaments, got {len(L)}')
    if area is None:
        _, _, w, h = _extent(K)
        area = w * h
    return dict(
        n=int(len(L)), area=float(area), total_length=float(L.sum()),
        P20=len(L) / area, P21=float(L.sum()) / area,
        cumulative=cumulative_fit(L),
        density=density_fit(L, area),
        mle=mle_fit(L, n_boot=n_boot),
        box_counting=box_counting(K),
        correlation=correlation_dim(K),
        lengths=L,  # numpy array, for refitting the MLE with another L_min (not JSON)
    )
