"""Extraction parameters: defaults, ranges, validation and serialisation (Qt-free)."""

import json
import os
from dataclasses import dataclass, asdict, fields
from typing import Optional


def default_n_jobs():
    return max(1, (os.cpu_count() or 2) - 1)


# name -> (label, min, max, step, decimals, tooltip); decimals None means integer
SPECS = {
    'split_size': ('Tile size (px)', 100, 5000, 50, None,
                   'Side length of the square tiles the DEM is split into for the raster steps. '
                   'With global clustering lineaments continue across tile edges and the result '
                   'does not depend on the tile size; with per-tile clustering they are cut at '
                   'tile edges.'),
    'downscale':  ('Resample factor', 0.1, 4.0, 0.1, 4,
                   'Passed to raster_resize(factor=...). 1 = native resolution, '
                   '0.5 = half resolution (about 4x faster), 2 = upsampled.'),
    'z_multip':   ('Z multiplier', 0.001, 1000.0, 0.1, 4,
                   'Vertical exaggeration used for the hillshades. The gradient is computed in '
                   'pixel units, so the effective exaggeration is z_multip x cell size.'),
    'eps':        ('DBSCAN eps (px)', 0.5, 20.0, 0.1, 4,
                   'Neighbour distance used to cluster edge points. On the pixel grid, '
                   '1.0-1.4 connects only direct neighbours.'),
    'thresh':     ('Min cluster size', 3, 5000, 1, None,
                   'Clusters with this many edge points or fewer are discarded. '
                   'Higher values keep only long, continuous features.'),
    'min_dist':   ('Merge distance (px)', 1, 500, 1, None,
                   'Distance used by reduce_lines to merge nearby line segments.'),
    'seg_len':    ('Segment length (px)', 1, 500, 1, None,
                   'Lines are rebuilt from segments of this length; output lengths are '
                   'multiples of it.'),
    'n_jobs':     ('Worker processes', 1, max(1, os.cpu_count() or 1), 1, None,
                   'Number of processes used for the full extraction.'),
}

# number of hillshade azimuths -> (degrees, label). 6 is the default: az and az + 180 give the
# same edges at altitude 0, so the second half of v1.0.1's 12 azimuths only repeated the first.
AZIMUTH_SETS = {
    6: ((0, 30, 60, 90, 120, 150), '6 (0–150°, ~2× faster)'),
    12: (tuple(range(0, 360, 30)), '12 (0–330°, v1.0.1 behaviour)'),
}


def azimuth_list(n):
    return list(AZIMUTH_SETS[int(n)][0])


CLUSTERINGS = {
    'global': 'Global – lines continue across tiles',
    'tile': 'Per tile – lines cut at tile edges (v1.1)',
}


# edge filter -> (label, cut-off min, max, step, decimals, default); the defaults keep about the
# same share of pixels as Prewitt > 100 (the only filter up to v1.2)
EDGE_METHODS = {
    'prewitt': ('Prewitt (v1.0–1.2)', 1.0, 250.0, 1.0, 0, 100.0),
    'sobel':   ('Sobel', 1.0, 250.0, 1.0, 0, 105.0),
    'scharr':  ('Scharr', 1.0, 250.0, 1.0, 0, 110.0),
    'roberts': ('Roberts cross', 1.0, 255.0, 1.0, 0, 100.0),
    'farid':   ('Farid', 0.5, 100.0, 0.5, 1, 38.0),
}


def edge_cutoff_default(method):
    return EDGE_METHODS[method][5]


def convert_cutoff(value, old, new):
    """Cut-off of the new method that keeps about the same edge density as value with old."""
    _, lo, hi, step, _, d = EDGE_METHODS[new]
    v = value * d / edge_cutoff_default(old)
    return float(min(max(round(v / step) * step, lo), hi))


LINE_FITS = {
    'ols': 'OLS – ordinary least squares (v1.0.1)',
    'tls': 'TLS – total least squares (orientation-unbiased)',
}


@dataclass
class Params:
    split_size: int = 500
    downscale: float = 1.0
    z_multip: float = 1.0
    eps: float = 1.2
    thresh: int = 40
    min_dist: int = 10
    seg_len: int = 10
    line_fit: str = 'ols'
    azimuths: int = 6
    edge_method: str = 'prewitt'
    edge_cutoff: float = 100.0
    elev_limit: bool = True                 # use only edge points within the elevation limit
    elev_bottom: Optional[float] = 10.0     # None = no lower limit (10: the fixed rule up to v1.2)
    elev_top: Optional[float] = None        # None = no upper limit
    clustering: str = 'global'
    n_jobs: int = 0  # 0 means default_n_jobs()
    keep_intermediate: bool = False

    def __post_init__(self):
        if not self.n_jobs:
            self.n_jobs = default_n_jobs()

    def validate(self):
        """Raise ValueError if any value is outside its allowed range."""
        for name, (label, lo, hi, _, decimals, _) in SPECS.items():
            v = getattr(self, name)
            if decimals is None and int(v) != v:
                raise ValueError(f'{label} must be an integer, got {v}')
            if not lo <= v <= hi:
                raise ValueError(f'{label} must be between {lo} and {hi}, got {v}')
        if self.line_fit not in LINE_FITS:
            raise ValueError(f'line_fit must be one of {list(LINE_FITS)}, got {self.line_fit!r}')
        if self.clustering not in CLUSTERINGS:
            raise ValueError(f'clustering must be one of {list(CLUSTERINGS)}, got {self.clustering!r}')
        if self.azimuths not in AZIMUTH_SETS:
            raise ValueError(f'azimuths must be one of {list(AZIMUTH_SETS)}, got {self.azimuths!r}')
        if self.edge_method not in EDGE_METHODS:
            raise ValueError(f'edge_method must be one of {list(EDGE_METHODS)}, '
                             f'got {self.edge_method!r}')
        if (self.elev_bottom is not None and self.elev_top is not None
                and self.elev_bottom >= self.elev_top):
            raise ValueError(f'Elevation limit: bottom ({self.elev_bottom:g}) must be below top '
                             f'({self.elev_top:g})')
        label, lo, hi = EDGE_METHODS[self.edge_method][:3]
        if not lo <= self.edge_cutoff <= hi:
            raise ValueError(f'Edge cut-off for {label} must be between {lo} and {hi}, '
                             f'got {self.edge_cutoff}')
        return self

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        names = {f.name for f in fields(cls)}
        unknown = set(d) - names
        if unknown:
            raise ValueError(f'unknown parameters: {sorted(unknown)}')
        if 'edge_method' in d and 'edge_cutoff' not in d:
            d = d | dict(edge_cutoff=edge_cutoff_default(d['edge_method']))
        p = cls(**d)
        p.edge_cutoff = float(p.edge_cutoff)
        p.elev_limit = bool(p.elev_limit)
        for name in ('elev_bottom', 'elev_top'):
            v = getattr(p, name)
            setattr(p, name, None if v is None or v == '' else float(v))
        for name, spec in SPECS.items():
            if spec[4] is None:
                setattr(p, name, int(getattr(p, name)))
            else:
                setattr(p, name, float(getattr(p, name)))
        if p.line_fit == 'pca':  # name used during development of 1.1.0
            p.line_fit = 'tls'
        if isinstance(p.azimuths, (int, float, str)) and str(p.azimuths).isdigit():
            p.azimuths = int(p.azimuths)
        return p.validate()

    def save(self, path):
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'pylineament_params': 1, **self.to_dict()}, f, indent=2)

    @classmethod
    def load(cls, path):
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
        d.pop('pylineament_params', None)
        return cls.from_dict(d)

    def elev_range(self):
        """(elev_min, elev_max) for the library: None means no limit."""
        return (self.elev_bottom, self.elev_top) if self.elev_limit else (None, None)

    def tile_kwargs(self):
        """Keyword arguments shared by dem_to_line / dem_to_shp."""
        return dict(eps=self.eps, thresh=self.thresh, min_dist=self.min_dist,
                    seg_len=self.seg_len, z_multip=self.z_multip,
                    downscale=self.downscale, line_fit=self.line_fit,
                    azimuths=azimuth_list(self.azimuths), edge_method=self.edge_method,
                    edge_cutoff=self.edge_cutoff, elev_min=self.elev_range()[0],
                    elev_max=self.elev_range()[1])

    def to_python(self, im_path='dem.tif', shp_name=None):
        """Equivalent notebook call, for reproducibility."""
        args = [repr(im_path).replace('\\\\', '/')]
        if shp_name:
            args.append(f'shp_name={shp_name!r}'.replace('\\\\', '/'))
        args.append(f'split_size={self.split_size}')
        for k, v in self.tile_kwargs().items():
            args.append(f'{k}={v!r}')
        args.append(f'clustering={self.clustering!r}')
        args.append(f'n_jobs={self.n_jobs}')
        body = ',\n                     '.join(args)
        return f'import pylineament as ln\nlines = ln.dem_to_shp({body})\n'
