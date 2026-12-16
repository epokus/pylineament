import pandas as pd 
import numpy as np
import glob
import fiona
import os
import pandas as pd 
import numpy as np
import rasterio

# Hillshade illumination azimuths (degrees). At altitude 0 the azimuths az and az + 180 give the
# same Prewitt edge magnitude (the hillshade is mirrored, 255 - hs), so 0-150 covers every
# direction. v1.0.1 used range(0, 360, 30); pass that as `azimuths` to reproduce its results.
DEFAULT_AZIMUTHS = (0, 30, 60, 90, 120, 150)

# edge filters applied to the hillshades (skimage.filters) -> default cut-off. The defaults keep
# about the same share of pixels as Prewitt > 100 (the only filter up to v1.2) on typical DEMs.
EDGE_METHODS = {'prewitt': 100.0, 'sobel': 105.0, 'scharr': 110.0, 'roberts': 100.0,
                'farid': 38.0}


def edge_cutoff_default(method='prewitt'):
    """Default edge cut-off of an edge method (see EDGE_METHODS)."""
    if method not in EDGE_METHODS:
        raise ValueError(f'edge_method must be one of {list(EDGE_METHODS)}, got {method!r}')
    return EDGE_METHODS[method]


def elevation_mask(elev, elev_min=10, elev_max=None):
    """True where elev_min < elev <= elev_max; None means no limit on that side. The default
    (above 10) is the fixed rule up to v1.2."""
    elev = np.asarray(elev)
    keep = np.isfinite(elev) if elev.dtype.kind == 'f' else np.ones(elev.shape, bool)
    if elev_min is not None:
        keep &= elev > elev_min
    if elev_max is not None:
        keep &= elev <= elev_max
    return keep


def edge_magnitude(im, method='prewitt'):
    """Edge magnitude of an image with one of the EDGE_METHODS filters of skimage.filters."""
    from skimage import filters
    edge_cutoff_default(method)
    return getattr(filters, method)(im)
LEGACY_AZIMUTHS = tuple(range(0, 360, 30))


def read_raster(im_path, split_size=500):
    """
    Read and process a raster image (e.g., DEM).

    Parameters
    ----------
    im_path : str
        Path to the input raster file.
    split_size : int, optional
        Block size for splitting large rasters during processing (default is 500).

    Returns
    -------
    imageSplitting : pandas.DataFrame
        image subset coordinate and array slicing.
    dem : numpy.ndarray
        Digital Elevation Model array.
    extent : tuple
        Spatial extent of the raster (left, bottom, right, yop).
    crs_espg : int
        EPSG code of the raster’s coordinate reference system.
    """
    img_format = os.path.split(im_path)[-1].split('.')[-1]

    im_path = os.path.abspath(im_path)
    dataset = rasterio.open(im_path)
    try:
        crs_espg = dataset.crs.to_epsg()
        
    except:
        crs_espg = None

    e    = list(dataset.bounds), 
    extent = [e[0][0], e[0][2], e[0][1], e[0][3]]

    if dataset.count > 1:
        im = dataset.read().mean(axis=0)
    else:
        im  = dataset.read(1)

    shape = im.shape
    left, bottom, right, top = list(dataset.bounds)
    resX = (right-left)/im.shape[1]
    resY = (top-bottom)/im.shape[0]

    sz = split_size

    # print(shape, sz)

    if shape[0]<=sz:
        v_split = np.array([[0, shape[0]]])
    else:
        v_split = np.c_[np.arange(0, shape[0]-sz, sz), np.arange(0, shape[0]-sz, sz)+sz]
        v_split = np.vstack([v_split, [v_split[-1,-1],shape[0]] ])


    if shape[1]<=sz:
        h_split = np.array([[0, shape[1]]])
    else:
        h_split = np.c_[np.arange(0, shape[1]-sz, sz), np.arange(0, shape[1]-sz, sz)+sz]
        h_split = np.vstack([h_split, [h_split[-1,-1],shape[1]]])


    xx, yy = np.meshgrid(np.arange(len(v_split)), np.arange(len(h_split)))
    xx, yy = xx.flatten(), yy.flatten()

    grids  =  np.c_[ h_split[yy], v_split[xx],]
    '''grid format: [[L, R, B, T]] '''

    ns = np.arange(len(grids))
    lefts = [left]*len(grids)
    tops  = [top]*len(grids)
    resXs = [resX]*len(grids)
    resYs = [resY]*len(grids)
    szs   = [sz]*len(grids)

    imageSplitting = pd.DataFrame(zip(ns, lefts, tops, resXs, resYs, szs), columns=['ns', 'lefts', 'tops', 'resXs', 'resYs', 'szs'])
    
    imageSplitting[['L', 'R', 'B', 'T']] = grids

    imageSplitting['left_bound']    = imageSplitting['lefts'] + imageSplitting['L']*imageSplitting['resXs']
    imageSplitting['bottom_bound']    = imageSplitting['tops'] - imageSplitting['T']*imageSplitting['resYs']
    imageSplitting['right_bound']    = imageSplitting['left_bound'] + abs(imageSplitting['L'] - imageSplitting['R'])*imageSplitting['resXs']
    imageSplitting['top_bound']    = imageSplitting['bottom_bound'] + abs(imageSplitting['T'] - imageSplitting['B'])*imageSplitting['resYs']

    dem = im 

    return imageSplitting, dem, extent,crs_espg


def reduce_lines(lines, extent, dem_shape, min_dist=10, seg_len=10):

    """
    Simplify and merge extracted line segments to reduce redundancy.
    Parameters
    ----------
    lines : dataframes
        Extracted line segments.
    extent : tuple
        Raster extent used for spatial reference L B R T.
    dem_shape : tuple
        Shape of the DEM (rows, columns).
    min_dist : float, optional
        Minimum allowed distance between lines before merging (default is 10).
    seg_len : float, optional
        Minimum segment length to retain (default is 10).

    Returns
    -------
    initial_lines : list
        Original extracted lines.
    broken_lines_ : list
        Split or fragmented lines before reduction.
    reduced_lines : list
        Final reduced set of merged lineaments.
    """


    # frag lines

    d  = np.sqrt((lines['max_x'] - lines['min_x'])**2 + (lines['max_y'] - lines['min_y'])**2)
    dx =  lines['max_x'] - lines['min_x']
    dy =  lines['max_y'] - lines['min_y']
    m  = dy / dx
    c  = lines['max_y'] - m * lines['max_x']

    dr_dx = dx/d*seg_len

    # lines['d'] = d
    # lines['dx'] = dx
    # lines['dr_dx'] = d/dx

    lines['dr_dx'] = (dx/d)*seg_len
    lines['coef'] = m 
    lines['intercept'] = c 
    
    container = []

    for i in range(len(lines)):
        azi, clust, deg, xmin, xmax, ymin, ymax, dr_dx, coef, intercept = lines.iloc[i].values

        if (xmax != xmin) & (ymin != ymax):
            xs = np.arange(xmin, xmax+dr_dx, dr_dx)
            ys = coef*xs + intercept

            xs_a, xs_b = xs[:-1], xs[1:]
            ys_a, ys_b = ys[:-1], ys[1:]
            df_ = pd.DataFrame(np.c_[xs_a, xs_b, ys_a, ys_b], columns=['xs_a', 'xs_b', 'ys_a', 'ys_b'])
            df_[['quad', 'group', 'min_x', 'max_x', 'min_y', 'max_y', 'dr_dx', 'coef', 'intercept']] = azi, clust, xmin, xmax, ymin, ymax, dr_dx, coef, intercept
            container.append(df_)
            
    initial_lines = pd.concat(container)

    if len(initial_lines)>10:

        from sklearn.neighbors import KDTree
        
        tree= KDTree(initial_lines[['xs_a', 'xs_b', 'ys_a', 'ys_b']])
        dist, idxs = tree.query(initial_lines[['xs_a', 'xs_b', 'ys_a', 'ys_b']], k=10, return_distance=True)
        idxs = np.where(dist>min_dist,dist.shape[0]+1,idxs)

        keepit = np.unique(np.sort(idxs, axis=1)[:,0])
        broken_lines_ = initial_lines.iloc[keepit]
        # broken_lines_ = broken_lines.iloc[keepit].drop_duplicates(['azi', 'clust'])
    else:
        broken_lines_ = initial_lines

    
    container = []
    for quad in broken_lines_.quad.unique():
        temp = broken_lines_[broken_lines_.quad == quad]
        for group in temp.group.unique():

            temp = broken_lines_[(broken_lines_.quad == quad) & (broken_lines_.group == group)].sort_values('xs_a').reset_index(drop=True)

            min_x_ = temp.iloc[0]['xs_a']
            max_x_ = temp.iloc[-1]['xs_b']
            min_y_ = temp.iloc[0]['ys_a']
            max_y_ = temp.iloc[-1]['ys_b']

            L      = np.sqrt((max_x_ - min_x_)**2 + (max_y_ - min_y_)**2)
            deg    = -np.degrees(np.arctan((max_y_ - min_y_) / (max_x_ - min_x_)))+90
            container.append([quad, group, min_x_, max_x_, min_y_, max_y_, L, deg])
            
    reduced_lines = pd.DataFrame(container, columns=['quad', 'group', 'min_x', 'max_x', 'min_y', 'max_y', 'L', 'deg'])

    left, right, top, bot = extent
    
    reduced_lines['min_x_'] = reduced_lines['min_x']
    reduced_lines['max_x_'] = reduced_lines['max_x']

    reduced_lines['min_y_'] = reduced_lines['min_y']
    reduced_lines['max_y_'] = reduced_lines['max_y']


    reduced_lines['min_x'] = (reduced_lines['min_x']/dem_shape[1])*(right - left) + left
    reduced_lines['max_x'] = (reduced_lines['max_x']/dem_shape[1])*(right - left) + left

    reduced_lines['min_y'] = -(reduced_lines['min_y']/dem_shape[0])*(bot - top) + bot
    reduced_lines['max_y'] = -(reduced_lines['max_y']/dem_shape[0])*(bot - top) + bot
    reduced_lines['length'] = np.sqrt((reduced_lines['max_x'] - reduced_lines['min_x'])**2 + (reduced_lines['max_y'] - reduced_lines['min_y'])**2)

    return initial_lines, broken_lines_, reduced_lines


def extract_lineament_points(dem, eps=1.2, thresh=40,z_multip=1, azimuths=DEFAULT_AZIMUTHS,
                             edge_method='prewitt', edge_cutoff=None, elev_min=10,
                             elev_max=None):
    """
    Detect edge points representing potential lineaments from a DEM.

    Parameters
    ----------
    dem : numpy.ndarray
        Input Digital Elevation Model.
    eps : float, optional
        Edge detection sensitivity parameter (default is 1.2).
    thresh : float, optional
        Threshold for edge classification (default is 40).
    z_multip : float, optional
        Vertical exaggeration factor for slope computation (default is 1).
    azimuths : sequence of float, optional
        Hillshade azimuths in degrees (default DEFAULT_AZIMUTHS, 0-150 step 30). The point set
        of azimuth number i is labelled quad = i. Use LEGACY_AZIMUTHS (0-330) for v1.0.1 results.
    edge_method : str, optional
        Edge filter applied to each hillshade: 'prewitt' (default, as up to v1.2), 'sobel',
        'scharr', 'roberts' or 'farid' (see EDGE_METHODS).
    edge_cutoff : float, optional
        Pixels with an edge magnitude above this value are edge points. None (default) uses the
        default of the edge method (100 for Prewitt).
    elev_min, elev_max : float or None, optional
        Only edge points with elev_min < elevation <= elev_max are kept (after DBSCAN, before
        the cluster size is counted). None means no limit; the default (above 10) is the fixed
        rule up to v1.2.

    Returns
    -------
    container : list
        Container of extracted lineament points.
    im_prewitt : numpy.ndarray
        Image after applying Prewitt edge filter.
    im_prewitt_clip : numpy.ndarray
        Thresholded edge image highlighting lineament points.
    """

    from sklearn.cluster import DBSCAN
    # import rasterio
    import pandas as pd 
    import numpy as np

    container = []

    im_prewitt = None 
    im_prewitt_clip = None
    if edge_cutoff is None:
        edge_cutoff = edge_cutoff_default(edge_method)


    for num, deg in enumerate(azimuths):

        im = edge_magnitude(hillshade(dem, deg, 0,z_multip), edge_method)

        if num ==0:
            im_prewitt = im 

        im_ = np.where(im>edge_cutoff,1,0)
        im = np.where(im>edge_cutoff)
        im = np.c_[im[1], im[0]]

        if num ==0:
            im_prewitt_clip = im_

        try:
            db = DBSCAN(eps=eps, min_samples=3,leaf_size=50)
            pred = db.fit_predict(im)
        except:
            break

        flag = np.where(pred != -1)[0]

        im_ = im[flag]
        pred  = pred[flag]

        elev = dem[im_[:,1], im_[:,0]]
        flag = np.where(elevation_mask(elev, elev_min, elev_max))[0]
        im_ = im_[flag]
        pred  = pred[flag].astype('int')
        elev = elev[flag]

        df = pd.DataFrame(np.c_[im_, pred, elev], columns=['X', 'Y', 'GROUP','elev'])
        
        temp        = df.groupby('GROUP').count().reset_index()
        good_points = temp[temp['X']>thresh]['GROUP'].values

        idx = df[['GROUP']].isin(good_points)
        idx = list(idx[idx['GROUP'] == True].index)

        df = df.iloc[idx]
        df['quad'] = num

        container.append(df)

    return container, im_prewitt, im_prewitt_clip


def convert_points_to_line(container, line_fit='ols'):

    """
    Convert sets of edge points into connected line segments.

    Parameters
    ----------
    container : list
        Extracted lineament points grouped by proximity.
    line_fit : {'ols', 'tls'}, optional
        'ols' (default, behaviour of v1.0.1): ordinary least squares, regresses row on
        column (vertical distances), which pulls steep (N-S) clusters towards E-W.
        'tls': total least squares (orthogonal regression), fits the principal axis of
        each cluster (perpendicular distances) and is orientation-independent.
        'pca' is accepted as an older name for 'tls'.

    Returns
    -------
    lines : dataFrame
        Line geometries derived from point clusters.
    """

    from sklearn.linear_model import LinearRegression

    if line_fit == 'pca':  # name used during development of 1.1.0
        line_fit = 'tls'
    if line_fit not in ('ols', 'tls'):
        raise ValueError(f"line_fit must be 'ols' or 'tls', got {line_fit!r}")

    if len(container)>0:
        linea = pd.concat(container)

        linea['GROUP'] = linea['GROUP'].astype('int')
        linea['quad'] = linea['quad'].astype('int')

        ugroup, uquad = linea['GROUP'].unique(), linea['quad'].unique()
        container  = []
        for g in ugroup:
            for q in uquad:
                temp = linea[(linea['GROUP'] == g) & (linea['quad'] == q)]

                if len(temp) == 0:
                    continue

                if line_fit == 'tls':
                    xy = temp[['X', 'Y']].values.astype(float)
                    centre = xy.mean(axis=0)
                    _, vecs = np.linalg.eigh(np.cov((xy - centre).T))
                    ux, uy = vecs[:, -1]
                    t = (xy - centre) @ np.array([ux, uy])
                    t0, t1 = np.nanpercentile(t, 5), np.nanpercentile(t, 95)
                    xa, ya = centre + t0*np.array([ux, uy])
                    xb, yb = centre + t1*np.array([ux, uy])
                    if xa > xb:
                        xa, ya, xb, yb = xb, yb, xa, ya
                    min_x1, max_x1, min_y1, max_y1 = xa, xb, ya, yb
                    deg = np.degrees(np.arctan2(uy, ux))
                    container.append([q, g, deg, min_x1, max_x1, min_y1, max_y1])
                    continue

                mla = LinearRegression()
                mla.fit(temp[['X']],temp['Y'])

                m            = mla.coef_[0]
                c            = mla.intercept_
                deg          = np.degrees(np.arctan(m))



                min_x1, max_x1 = np.nanpercentile(temp['X'],5), np.nanpercentile(temp['X'],95)
                min_y1, max_y1 = m*min_x1 + c, m*max_x1 + c

                container.append([q, g, deg, min_x1, max_x1, min_y1, max_y1])
                
    lines = pd.DataFrame(container, columns=['quad', 'group', 'deg', 
                                        'min_x', 'max_x', 'min_y', 'max_y',])
    
    return lines


def hillshade(array, azimuth=315, angle_altitude=45, z_multip=1):
    """
    Generate a hillshade image from a DEM for enhanced visualization.

    Parameters
    ----------
    array : numpy.ndarray
        DEM array.
    azimuth : float, optional
        Illumination azimuth in degrees (default is 315).
    angle_altitude : float, optional
        Illumination altitude angle in degrees (default is 45).
    z_multip : float, optional
        Vertical exaggeration multiplier (default is 1).

    Returns
    -------
    hs : numpy.ndarray
        Hillshaded representation of the DEM.
    """

    array = array*z_multip
    azimuth = 360.0 - azimuth  # Convert azimuth to geographic convention
    x, y = np.gradient(array)
    slope = np.pi / 2. - np.arctan(np.sqrt(x * x + y * y))
    aspect = np.arctan2(-x, y)
    azm_rad = azimuth * np.pi / 180.  # Convert azimuth to radians
    alt_rad = angle_altitude * np.pi / 180.  # Convert altitude to radians

    shaded = np.sin(alt_rad) * np.sin(slope) + np.cos(alt_rad) * np.cos(slope) * np.cos((azm_rad - np.pi / 2.) - aspect)
    hs = 255 * (shaded + 1) / 2  # Scale to 0-255


    
    return hs


def image_splitting(im_path='srtm/srtm_java.tif', split_size=500, tempfolder='temp'):
    
    """
    Split a large image or DEM into smaller tiles for efficient processing.

    Parameters
    ----------
    im_path : str, optional
        Path to the input raster file (default is 'srtm/srtm_java.tif').
    split_size : int, optional
        Tile size in pixels (default is 500).
    tempfolder : str, optional
        Temporary folder for saving image tiles (default is 'temp').

    Returns
    -------
    imageBoundaries : dataFrame
        List of boundaries or filenames for generated image tiles.
    """
    
    import pandas as pd 
    import numpy as np
    import rasterio


    dataset = rasterio.open(im_path)
    im  = dataset.read(1)
    shape = im.shape
    
    left, bottom, right, top = list(dataset.bounds)

    if (left == 0.0) and (top == 0.0):
        bottom = -bottom

    resX = (right-left)/im.shape[1]
    resY = (top-bottom)/im.shape[0]

    sz = split_size

    if shape[0]<=sz:
        v_split = np.array([[0, shape[0]]])
        # print('small', v_split)
    else:
        v_split = np.c_[np.arange(0, shape[0]-sz, sz), np.arange(0, shape[0]-sz, sz)+sz]
        # print('v_split \n', v_split)
        v_split = np.vstack([v_split, [v_split[-1,-1],shape[0]]])
        # print('v_split \n', v_split)


    if shape[1]<=sz:
        h_split = np.array([[0, shape[1]]])
        # print('small', h_split)

    else:
        h_split = np.c_[np.arange(0, shape[1]-sz, sz), np.arange(0, shape[1]-sz, sz)+sz]
        # print('h_split \n', h_split)
        h_split = np.vstack([h_split, [h_split[-1,-1],shape[1]]])
        # print('h_split \n', h_split)


    xx, yy = np.meshgrid(np.arange(len(v_split)), np.arange(len(h_split)))
    xx, yy = xx.flatten(), yy.flatten()

    grids  =  np.c_[ h_split[yy], v_split[xx],]
    '''grid format: [[L, R, B, T]] '''

    ns = np.arange(len(grids))
    target_folders = [tempfolder]*len(grids)
    lefts = [left]*len(grids)
    tops  = [top]*len(grids)
    resXs = [resX]*len(grids)
    resYs = [resY]*len(grids)
    szs   = [sz]*len(grids)

    imageBoundaries = pd.DataFrame(zip(ns, target_folders, lefts, tops, resXs, resYs, szs), columns=['ns', 'target_folders', 'lefts', 'tops', 'resXs', 'resYs', 'szs'])
    
    imageBoundaries[['L', 'R', 'B', 'T']] = grids

    for n, tempfolder, left, top, resX, resY, sz, L, R, B, T in imageBoundaries.values:
        l = left + L*resX
        # b = top - T*resY - sz*resY
        b = top - T*resY

        transform = rasterio.Affine.translation(l - resX / 2, b - resY / 2) * rasterio.Affine.scale(resX, resY)

        Z  = im[B:T, L:R].astype('float')
        Z  = Z[::-1]
        n_ = str(n).zfill(4)
        new_dataset = rasterio.open(
            f'{tempfolder}/{n_}.tiff',
            'w',
            driver='GTiff',
            height=Z.shape[0],
            width=Z.shape[1],
            count=1,
            dtype=Z.dtype,
            crs=dataset.crs,
            transform=transform,
        )
        new_dataset.write(Z, 1)
        new_dataset.close()

    imageBoundaries['left_bound']    = imageBoundaries['lefts'] + imageBoundaries['L']*imageBoundaries['resXs']
    imageBoundaries['bottom_bound']    = imageBoundaries['tops'] - imageBoundaries['T']*imageBoundaries['resYs']
    imageBoundaries['right_bound']    = imageBoundaries['left_bound'] + abs(imageBoundaries['L'] - imageBoundaries['R'])*imageBoundaries['resXs']
    imageBoundaries['top_bound']    = imageBoundaries['bottom_bound'] + abs(imageBoundaries['T'] - imageBoundaries['B'])*imageBoundaries['resYs']

    return imageBoundaries


def merge_lines_csv_to_shp(tempfolder, shppath, save_to_file):
    """
    Merge multiple lineament CSV outputs into a single shapefile.

    Parameters
    ----------
    tempfolder : str
        Directory containing intermediate CSV line data.
    shppath : str
        Path to the base shapefile used for spatial reference.
    save_to_file : str
        Output shapefile path.

    Returns
    -------
    lines : Dataframe
        Combined lineament data as a Dataframe.
    """

    flist = glob.glob(f'{tempfolder}/*.csv')

    all_lines = [pd.read_csv(f) for f in flist]

    lines = pd.concat(all_lines).reset_index(drop=True)
    lines = lines[['quad', 'group', 'min_x', 'max_x', 'min_y', 'max_y', 'L', 'deg', 'length', 'crs']]

    if save_to_file==True:
            
        crs_espg = lines['crs'].values[0]

        if type(crs_espg) != int:
            crs_espg = 4326

        crs_espg = f"EPSG:{crs_espg}"


        # if crs_espg != None:
        #     crs_espg = f"EPSG:{crs_espg}"
        # else:
        #     crs_espg = f"EPSG:{4326}"


        # crs_espg = f"EPSG:{crs_espg}"

        schema = {
            'geometry':'LineString',
            'properties':[('quad', 'int'),
                        ('group', 'int'),
                        ('deg', 'float'),
                        ('min_x', 'float'),
                        ('max_x', 'float'),
                        ('min_y', 'float'),
                        ('max_y', 'float'),
                        ('length', 'float')]
        }

        lineShp = fiona.open(shppath, mode='w', driver='ESRI Shapefile',
                schema = schema, crs = crs_espg)

        for quad, group,min_x, max_x, min_y, max_y, L_px,  deg, L_crs, crs in lines.values:
            g = ([(min_x, min_y), (max_x, max_y)])
            rowDict = {
            'geometry' : {'type':'LineString',
                        'coordinates': g},
            'properties': {'quad' : quad,
                            'group' : group,
                            'min_x' : min_x,
                            'max_x' : max_x,
                            'min_y' : min_y,
                            'max_y' : max_y,
                            'length' : L_crs,
                            'deg' : deg,}}
            lineShp.write(rowDict)

        lineShp.close()

    return lines


def merge_single_csv_to_shp(fname, shppath, save_to_file):
    """
    Merge a single CSV lineament file into a shapefile.

    Parameters
    ----------
    fname : str
        Path to the CSV file containing lineament data.
    shppath : str
        Path to reference shapefile for coordinate system.
    save_to_file : str
        Output shapefile path.

    Returns
    -------
    lines : dataFrame
        Converted lineament data as shapefile.
    """


    lines = pd.read_csv(fname)

    lines = lines[['quad', 'group', 'min_x', 'max_x', 'min_y', 'max_y', 'L', 'deg', 'length', 'crs']]

    crs_espg = lines['crs'].values[0]

    if save_to_file == True:
        
        schema = {
            'geometry':'LineString',
            'properties':[('quad', 'int'),
                        ('group', 'int'),
                        ('min_x', 'float'),
                        ('max_x', 'float'),
                        ('min_y', 'float'),
                        ('max_y', 'float'),
                        ('length', 'float'),
                        ('deg', 'float'),]
        }

        lineShp = fiona.open(shppath, mode='w', driver='ESRI Shapefile',
                schema = schema, crs = f"EPSG:{crs_espg}")

        for quad, group,min_x, max_x, min_y, max_y, L_px,  deg, L_crs, crs in lines.values:
            g = ([(min_x, min_y), (max_x, max_y)])
            rowDict = {
            'geometry' : {'type':'LineString',
                        'coordinates': g},
            'properties': {'quad' : quad,
                            'group' : group,
                            'min_x' : min_x,
                            'max_x' : max_x,
                            'min_y' : min_y,
                            'max_y' : max_y,
                            'length' : L_crs,
                            'deg' : deg,}}
            
            lineShp.write(rowDict)

        lineShp.close()

    return lines


def raster_resize (dem, factor=1):
    """
    Resize or downscale a DEM array.

    Parameters
    ----------
    dem : numpy.ndarray
        Input DEM array.
    factor : float, optional
        Rescaling factor (e.g., 0.5 reduces size by half, default is 1).

    Returns
    -------
    dem : numpy.ndarray
        Rescaled DEM array.
    """

    from skimage.transform import rescale 

    dem = dem

    dem_min, dem_max = dem.min(), dem.max()

    dem_ = rescale(dem, factor, anti_aliasing=True)

    dem2_min, dem2_max = dem_.min(), dem_.max()

    if (dem_min != dem2_min) & (dem_max != dem2_max) :
        dem_ = (dem_ - dem2_min)/(dem2_max - dem2_min)
        dem_ = dem_min + dem_*(dem_max-dem_min)

        return dem_
    
    else:
        return dem


def dem_to_line(path, 
                tempfolder='temp', 
                eps=1.2, 
                thresh=40, 
                min_dist=10, 
                seg_len=10,
                z_multip=1.0,
                downscale = 1.0,
                save_csv = False,
                line_fit = 'ols',
                azimuths = DEFAULT_AZIMUTHS,
                edge_method = 'prewitt',
                edge_cutoff = None,
                elev_min = 10,
                elev_max = None):
    """
    Extract lineaments directly from a DEM and return line features.

    Parameters
    ----------
    path : str
        Path to input DEM file.
    tempfolder : str, optional
        Folder for temporary outputs (default is 'temp').
    eps : float, optional
        Edge detection sensitivity (default is 1.2).
    thresh : float, optional
        Edge threshold for filtering (default is 40).
    min_dist : float, optional
        Minimum distance between line segments for merging (default is 10).
    seg_len : float, optional
        Minimum segment length (default is 10).
    z_multip : float, optional
        Vertical exaggeration multiplier (default is 1.0).
    downscale : float, optional
        DEM downscaling factor (default is 1.0).
    save_csv : bool, optional
        Save intermediate line data to CSV (default is False).
    line_fit : {'ols', 'tls'}, optional
        Line-fitting method passed to convert_points_to_line (default 'ols').
    azimuths : sequence of float, optional
        Hillshade azimuths passed to extract_lineament_points (default 0-150 step 30).
    edge_method, edge_cutoff : optional
        Edge filter and cut-off passed to extract_lineament_points (default Prewitt > 100).
    elev_min, elev_max : optional
        Elevation limits of the edge points (default above 10, no upper limit); see
        extract_lineament_points.

    Returns
    -------
    dem : numpy.ndarray
        Processed DEM array.
    extent : tuple
        Raster extent (Left, Bottom, Right, Top).
    lines : dataFrame
        Extracted lineament features.
    im_prewitt : numpy.ndarray
        Prewitt-filtered edge image.
    im_prewitt_clip : numpy.ndarray
        Thresholded edge map.
    container : list
        Intermediate lineament point container.
    """


    path = os.path.normpath(path)
    
    regions, dem, extent,crs_espg  = read_raster(path)

    dem = raster_resize(dem, factor=downscale)

    container, im_prewitt, im_prewitt_clip = extract_lineament_points(dem, 
                                                                      eps=eps, 
                                                                      thresh=thresh,
                                                                      z_multip=z_multip,
                                                                      azimuths=azimuths,
                                                                      edge_method=edge_method,
                                                                      edge_cutoff=edge_cutoff,
                                                                      elev_min=elev_min,
                                                                      elev_max=elev_max)

    lines     = convert_points_to_line(container, line_fit=line_fit)

    if len(lines) > 0:
        _,_,lines = reduce_lines(lines, extent=extent, dem_shape=dem.shape, min_dist=min_dist, seg_len=seg_len)
        fname  = path.split('\\')[-1].split('.')[0]
        # fname  = path.replace('.tiff', '.csv')
        lines['crs'] = crs_espg
        if save_csv:
            lines.to_csv(f'{tempfolder}\\{fname}.csv', index=False)
        return dem, extent, lines, im_prewitt, im_prewitt_clip, container
    
    else:
        lines['crs'] = crs_espg
        return dem, extent, lines, im_prewitt, im_prewitt_clip, container


# ----------------------------------------------------------------------------------------------
# Global clustering (clustering='global')
#
# Tiles are used only for the raster steps (hillshade, Prewitt filter, threshold). The edge points
# of all tiles are collected in one coordinate frame, and DBSCAN clustering, line fitting and line
# reduction run once on the whole DEM, so lineaments are not cut at tile edges.
#
# Point frame: the frame dem_to_line uses for an unsplit DEM. X = column * downscale,
# Y = row counted from the SOUTH edge * downscale (dem_to_line works on the north-south flipped
# array written by image_splitting). Distances are therefore in downscaled pixels, as eps,
# min_dist and seg_len expect.
# ----------------------------------------------------------------------------------------------

LINE_COLUMNS = ['quad', 'group', 'min_x', 'max_x', 'min_y', 'max_y', 'L', 'deg', 'length', 'crs']


def tile_grid(shape, split_size):
    """Tile boundaries [[c0, c1, r0, r1], ...] in full-resolution pixels, same tiles and order as
    image_splitting / read_raster."""
    sz = split_size
    if shape[0] <= sz:
        v_split = np.array([[0, shape[0]]])
    else:
        v_split = np.c_[np.arange(0, shape[0]-sz, sz), np.arange(0, shape[0]-sz, sz)+sz]
        v_split = np.vstack([v_split, [v_split[-1, -1], shape[0]]])
    if shape[1] <= sz:
        h_split = np.array([[0, shape[1]]])
    else:
        h_split = np.c_[np.arange(0, shape[1]-sz, sz), np.arange(0, shape[1]-sz, sz)+sz]
        h_split = np.vstack([h_split, [h_split[-1, -1], shape[1]]])
    xx, yy = np.meshgrid(np.arange(len(v_split)), np.arange(len(h_split)))
    xx, yy = xx.flatten(), yy.flatten()
    return np.c_[h_split[yy], v_split[xx]].astype(int)


def resize_dem(dem, factor=1):
    """
    Resample a DEM by ``factor`` (anti-aliased), keeping elevations in their units.

    Unlike raster_resize, the DEM is always resampled, and elevations are not stretched back to
    the input minimum and maximum. raster_resize returns the input unchanged whenever the
    resampled minimum or maximum equals that of the input (e.g. a tile with sea at 0 m), and its
    stretch differs from tile to tile.
    """
    if factor == 1:
        return dem
    from skimage.transform import rescale
    return rescale(dem, factor, anti_aliasing=True, preserve_range=True)


def downscaled_shape(shape, downscale):
    """Shape of the whole DEM after resampling by ``downscale`` (as skimage.transform.rescale)."""
    if downscale == 1:
        return tuple(int(v) for v in shape)
    return tuple(int(v) for v in np.maximum(np.round(np.asarray(shape) * downscale), 1))


def _ds_range(a, b, ratio, n):
    """Indices i of the downscaled grid whose source centre (i + 0.5) * ratio - 0.5 lies in
    [a, b) of the full-resolution grid."""
    i0 = int(np.ceil((a + 0.5) / ratio - 0.5))
    i1 = int(np.ceil((b + 0.5) / ratio - 0.5))
    return min(max(i0, 0), n), min(max(i1, 0), n)


def extract_tile_points(im_path, tile, downscale=1, z_multip=1, azimuths=DEFAULT_AZIMUTHS,
                        margin=3, edge_method='prewitt', edge_cutoff=None):
    """
    Edge points of one tile in the global point frame (first stage of global clustering).

    The whole DEM is treated as one grid resampled by ``downscale`` (anti-aliasing Gaussian and
    bilinear sampling, as skimage.transform.rescale). The tile computes the part of that grid
    whose pixels fall inside it, plus ``margin`` pixels on every side, from a window of the DEM
    large enough for the filters; then hillshade (altitude 0), edge filter and cut-off
    (default Prewitt > 100) as in dem_to_line, and only points inside the tile are kept. The resampled DEM, and
    therefore the points, are the same whatever the tile size.

    Parameters
    ----------
    im_path : str
        Path to the DEM.
    tile : sequence of int
        (c0, c1, r0, r1): tile columns and rows in full-resolution pixels (see tile_grid).
    downscale, z_multip, azimuths
        As in dem_to_line.
    margin : int, optional
        Overlap in resampled pixels used for the hillshade gradient and edge filter (3 covers
        the largest filter, Farid 5x5).
    edge_method, edge_cutoff : optional
        As in extract_lineament_points.

    Returns
    -------
    points : list of numpy.ndarray
        One float32 array per azimuth with columns X (column), Y (row counted from the south
        edge), both in pixels of the resampled DEM, and elevation.
    """
    from rasterio.windows import Window
    from scipy import ndimage as ndi

    c0, c1, r0, r1 = (int(v) for v in tile)
    with rasterio.open(im_path) as ds:
        H, W = ds.height, ds.width
        Hd, Wd = downscaled_shape((H, W), downscale)
        ry, rx = H / Hd, W / Wd
        # rows are counted from the south edge (dem_to_line works on the flipped array)
        i0, i1 = _ds_range(H - r1, H - r0, ry, Hd)
        j0, j1 = _ds_range(c0, c1, rx, Wd)
        if i0 >= i1 or j0 >= j1:
            return [np.zeros((0, 3), np.float32) for _ in azimuths]
        e0, e1 = max(i0 - margin, 0), min(i1 + margin, Hd)
        f0, f1 = max(j0 - margin, 0), min(j1 + margin, Wd)
        sy = (np.arange(e0, e1) + 0.5) * ry - 0.5           # source rows (from the south)
        sx = (np.arange(f0, f1) + 0.5) * rx - 0.5           # source columns
        if downscale == 1:
            pad = 0
            sigma = (0.0, 0.0)
        else:
            sigma = (max(0.0, (ry - 1) / 2), max(0.0, (rx - 1) / 2))
            pad = int(np.ceil(4 * max(sigma))) + 2
        s0 = max(int(np.floor(sy[0])) - pad, 0)
        s1 = min(int(np.ceil(sy[-1])) + 1 + pad, H)
        t0 = max(int(np.floor(sx[0])) - pad, 0)
        t1 = min(int(np.ceil(sx[-1])) + 1 + pad, W)
        Z = ds.read(1, window=Window.from_slices((H - s1, H - s0), (t0, t1))).astype('float')[::-1]

    if downscale == 1:
        dem = Z[e0 - s0:e1 - s0, f0 - t0:f1 - t0]
    else:
        # a window edge that is not an edge of the DEM lies beyond the filter reach (pad), so
        # the mirrored values used there never reach the sampled points
        if max(sigma) > 0:
            Z = ndi.gaussian_filter(Z, sigma, mode='mirror')
        yy, xx = np.meshgrid(sy - s0, sx - t0, indexing='ij')
        dem = ndi.map_coordinates(Z, [yy, xx], order=1, mode='mirror')

    if edge_cutoff is None:
        edge_cutoff = edge_cutoff_default(edge_method)
    out = []
    for deg in azimuths:
        im = edge_magnitude(hillshade(dem, deg, 0, z_multip), edge_method)
        yy, xx = np.where(im > edge_cutoff)
        gi, gj = e0 + yy, f0 + xx
        keep = (gi >= i0) & (gi < i1) & (gj >= j0) & (gj < j1)
        out.append(np.c_[gj[keep], gi[keep], dem[yy[keep], xx[keep]]].astype(np.float32))
    return out


def cluster_points(points, quad, eps=1.2, thresh=40, elev_min=10, elev_max=None):
    """
    DBSCAN clustering of the edge points of one azimuth, as in extract_lineament_points:
    noise and points outside elev_min < elevation <= elev_max (default: at or below 10) are
    removed, and clusters with ``thresh`` points or fewer are discarded.

    Returns a DataFrame with columns X, Y, GROUP, elev, quad.
    """
    from sklearn.cluster import DBSCAN

    cols = ['X', 'Y', 'GROUP', 'elev', 'quad']
    if len(points) < 3:
        return pd.DataFrame(columns=cols)
    # row-major order (Y, then X), the order of an unsplit DEM, so that DBSCAN (border points)
    # and the later line reduction do not depend on how the points were split into tiles
    points = points[np.lexsort((points[:, 0], points[:, 1]))]
    pred = DBSCAN(eps=eps, min_samples=3, leaf_size=50).fit_predict(points[:, :2])
    keep = (pred != -1) & elevation_mask(points[:, 2], elev_min, elev_max)
    df = pd.DataFrame({'X': points[keep, 0].astype(float), 'Y': points[keep, 1].astype(float),
                       'GROUP': pred[keep], 'elev': points[keep, 2].astype(float)})
    counts = df['GROUP'].value_counts()
    df = df[df['GROUP'].isin(counts.index[counts > thresh])].reset_index(drop=True)
    df['quad'] = int(quad)
    return df[cols]


def fit_lines(points, line_fit='ols'):
    """
    Fit one straight line to every (GROUP, quad) cluster. Same result as convert_points_to_line,
    computed for all clusters at once (convert_points_to_line loops over clusters, which is too
    slow for a whole DEM).
    """
    if line_fit == 'pca':
        line_fit = 'tls'
    if line_fit not in ('ols', 'tls'):
        raise ValueError(f"line_fit must be 'ols' or 'tls', got {line_fit!r}")
    cols = ['quad', 'group', 'deg', 'min_x', 'max_x', 'min_y', 'max_y']
    if len(points) == 0:
        return pd.DataFrame(columns=cols)

    df = points[['X', 'Y', 'GROUP', 'quad']].copy()
    df['GROUP'] = df['GROUP'].astype(int)
    df['quad'] = df['quad'].astype(int)
    keys = ['quad', 'GROUP']
    g = df.groupby(keys, sort=True)
    mx, my = g['X'].transform('mean'), g['Y'].transform('mean')
    df['dx'], df['dy'] = df['X'] - mx, df['Y'] - my
    df['dxx'], df['dyy'], df['dxy'] = df['dx'] ** 2, df['dy'] ** 2, df['dx'] * df['dy']
    s = df.groupby(keys, sort=True)[['X', 'Y', 'dxx', 'dyy', 'dxy']].agg(
        {'X': 'mean', 'Y': 'mean', 'dxx': 'sum', 'dyy': 'sum', 'dxy': 'sum'})

    if line_fit == 'ols':
        # LinearRegression of Y on X; a constant X gives slope 0, as in scikit-learn
        m = np.where(s['dxx'] > 0, s['dxy'] / s['dxx'].where(s['dxx'] > 0, 1), 0.0)
        c = s['Y'].values - m * s['X'].values
        q = df.groupby(keys, sort=True)['X'].quantile([0.05, 0.95]).unstack()
        x0, x1 = q[0.05].values, q[0.95].values
        y0, y1 = m * x0 + c, m * x1 + c
        deg = np.degrees(np.arctan(m))
    else:
        # principal axis of each cluster
        theta = 0.5 * np.arctan2(2 * s['dxy'].values, s['dxx'].values - s['dyy'].values)
        ux, uy = np.cos(theta), np.sin(theta)
        gi = df.groupby(keys, sort=True).ngroup().values
        df['t'] = df['dx'].values * ux[gi] + df['dy'].values * uy[gi]
        q = df.groupby(keys, sort=True)['t'].quantile([0.05, 0.95]).unstack()
        t0, t1 = q[0.05].values, q[0.95].values
        xa, ya = s['X'].values + t0 * ux, s['Y'].values + t0 * uy
        xb, yb = s['X'].values + t1 * ux, s['Y'].values + t1 * uy
        swap = xa > xb
        x0, y0 = np.where(swap, xb, xa), np.where(swap, yb, ya)
        x1, y1 = np.where(swap, xa, xb), np.where(swap, ya, yb)
        deg = np.degrees(np.arctan2(uy, ux))

    idx = s.index.to_frame(index=False)
    return pd.DataFrame({'quad': idx['quad'].values, 'group': idx['GROUP'].values, 'deg': deg,
                         'min_x': x0, 'max_x': x1, 'min_y': y0, 'max_y': y1})[cols]


def reduce_lines_px(lines, min_dist=10, seg_len=10):
    """
    The line reduction of reduce_lines (split every line into segments of seg_len, drop segments
    with a closer neighbour, rebuild each line from the segments that remain), computed for all
    lines at once. Returns quad, group, min_x, max_x, min_y, max_y, L, deg in the point frame.
    """
    from sklearn.neighbors import KDTree

    cols = ['quad', 'group', 'min_x', 'max_x', 'min_y', 'max_y', 'L', 'deg']
    if len(lines) == 0:
        return pd.DataFrame(columns=cols)

    xmin, xmax = lines['min_x'].values.astype(float), lines['max_x'].values.astype(float)
    ymin, ymax = lines['min_y'].values.astype(float), lines['max_y'].values.astype(float)
    with np.errstate(divide='ignore', invalid='ignore'):
        d = np.sqrt((xmax - xmin) ** 2 + (ymax - ymin) ** 2)
        m = (ymax - ymin) / (xmax - xmin)
        c = ymax - m * xmax
        step = (xmax - xmin) / d * seg_len
    ok = (xmax != xmin) & (ymin != ymax)

    parts = []
    for i in np.flatnonzero(ok):
        xs = np.arange(xmin[i], xmax[i] + step[i], step[i])
        if len(xs) < 2:
            continue
        ys = m[i] * xs + c[i]
        parts.append(np.c_[xs[:-1], xs[1:], ys[:-1], ys[1:], np.full(len(xs) - 1, i)])
    if not parts:
        return pd.DataFrame(columns=cols)
    seg = np.concatenate(parts)

    if len(seg) > 10:
        tree = KDTree(seg[:, :4])
        dist, idxs = tree.query(seg[:, :4], k=10, return_distance=True)
        idxs = np.where(dist > min_dist, dist.shape[0] + 1, idxs)
        keep = np.unique(np.sort(idxs, axis=1)[:, 0])
        keep = keep[keep < len(seg)]
        seg = seg[keep]

    line = seg[:, 4].astype(int)
    order = np.lexsort((seg[:, 0], line))
    seg, line = seg[order], line[order]
    first = np.r_[True, line[1:] != line[:-1]]
    last = np.r_[line[1:] != line[:-1], True]
    a, b = seg[first], seg[last]
    li = line[first]
    x0, x1, y0, y1 = a[:, 0], b[:, 1], a[:, 2], b[:, 3]
    with np.errstate(divide='ignore', invalid='ignore'):
        deg = -np.degrees(np.arctan((y1 - y0) / (x1 - x0))) + 90
    return pd.DataFrame({'quad': lines['quad'].values[li], 'group': lines['group'].values[li],
                         'min_x': x0, 'max_x': x1, 'min_y': y0, 'max_y': y1,
                         'L': np.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2), 'deg': deg})[cols]


def raster_frame(im_path):
    """Georeferencing used to map the point frame to map coordinates, identical to the extent
    dem_to_line gets for a tile written by image_splitting. Returns (x0, y0, resX, resY, crs)."""
    with rasterio.open(im_path) as ds:
        left, bottom, right, top = list(ds.bounds)
        if (left == 0.0) and (top == 0.0):
            bottom = -bottom
        resX = (right - left) / ds.width
        resY = (top - bottom) / ds.height
        try:
            crs = ds.crs.to_epsg()
        except Exception:
            crs = None
    # tile transform of image_splitting: translation(l - resX/2, b - resY/2), rows from the south
    return left - resX / 2, bottom - resY / 2, resX, resY, crs


def lines_to_map(lines, im_path, downscale=1):
    """Convert lines from the point frame to map coordinates (columns of LINE_COLUMNS), with the
    mapping dem_to_line uses for an unsplit DEM (pixel x -> x / width * extent width)."""
    x0, y0, resX, resY, crs = raster_frame(im_path)
    with rasterio.open(im_path) as ds:
        H, W = ds.height, ds.width
    Hd, Wd = downscaled_shape((H, W), downscale)
    out = lines.copy()
    for a in ('min_x', 'max_x'):
        out[a] = x0 + lines[a].astype(float) * (W / Wd) * resX
    for a in ('min_y', 'max_y'):
        out[a] = y0 + lines[a].astype(float) * (H / Hd) * resY
    out['length'] = np.sqrt((out['max_x'] - out['min_x']) ** 2 + (out['max_y'] - out['min_y']) ** 2)
    out['crs'] = crs
    return out[LINE_COLUMNS].reset_index(drop=True)


def points_to_lines(points, quad, eps=1.2, thresh=40, line_fit='ols', elev_min=10,
                    elev_max=None):
    """cluster_points followed by fit_lines for the points of one azimuth."""
    return fit_lines(cluster_points(points, quad, eps=eps, thresh=thresh, elev_min=elev_min,
                                    elev_max=elev_max), line_fit=line_fit)


def write_lines_shp(lines, shppath, crs=None):
    """Write lines (LINE_COLUMNS) as a shapefile with the schema of merge_lines_csv_to_shp.
    ``crs`` is an EPSG code, a WKT string or None (EPSG:4326)."""
    schema = {'geometry': 'LineString',
              'properties': [('quad', 'int'), ('group', 'int'), ('deg', 'float'),
                             ('min_x', 'float'), ('max_x', 'float'), ('min_y', 'float'),
                             ('max_y', 'float'), ('length', 'float')]}
    if crs is None or (isinstance(crs, float) and np.isnan(crs)):
        kw = {'crs': 'EPSG:4326'}
    elif isinstance(crs, str) and not crs.isdigit():
        kw = {'crs_wkt': crs}
    else:
        kw = {'crs': f'EPSG:{int(crs)}'}
    with fiona.open(shppath, mode='w', driver='ESRI Shapefile', schema=schema, **kw) as shp:
        for r in lines.itertuples(index=False):
            shp.write({'geometry': {'type': 'LineString',
                                    'coordinates': [(r.min_x, r.min_y), (r.max_x, r.max_y)]},
                       'properties': {'quad': int(r.quad), 'group': int(r.group),
                                      'deg': float(r.deg), 'min_x': float(r.min_x),
                                      'max_x': float(r.max_x), 'min_y': float(r.min_y),
                                      'max_y': float(r.max_y), 'length': float(r.length)}})


def dem_to_lines_global(im_path, eps=1.2, thresh=40, min_dist=10, seg_len=10, split_size=500,
                        z_multip=1, downscale=1, n_jobs=-1, line_fit='ols',
                        azimuths=DEFAULT_AZIMUTHS, edge_method='prewitt', edge_cutoff=None,
                        elev_min=10, elev_max=None):
    """
    Lineament extraction with global clustering: edge points are extracted per tile in parallel,
    then clustered, fitted and reduced on the whole DEM (in parallel over azimuths), so the
    result does not depend on the tile size. Returns a DataFrame with LINE_COLUMNS.
    """
    from joblib import Parallel, delayed

    im_path = os.path.normpath(im_path)
    with rasterio.open(im_path) as ds:
        shape = (ds.height, ds.width)
    tiles = tile_grid(shape, split_size)
    azimuths = tuple(azimuths)

    per_tile = Parallel(n_jobs=n_jobs)(
        delayed(extract_tile_points)(im_path, t, downscale, z_multip, azimuths, 3, edge_method,
                                     edge_cutoff) for t in tiles)
    points = [np.concatenate([p[q] for p in per_tile]) for q in range(len(azimuths))]
    del per_tile

    n_az = len(azimuths) if n_jobs == -1 else max(1, min(n_jobs, len(azimuths)))
    raw = Parallel(n_jobs=n_az)(
        delayed(points_to_lines)(points[q], q, eps, thresh, line_fit, elev_min, elev_max)
        for q in range(len(azimuths)))
    raw = pd.concat(raw, ignore_index=True)
    lines = reduce_lines_px(raw, min_dist=min_dist, seg_len=seg_len)
    return lines_to_map(lines, im_path, downscale)


def dem_to_shp(im_path,
                tempfolder='temp',
                eps=1.2,
                thresh=40,
                min_dist=10,
                seg_len=10,
                split_size=500,
                z_multip=1,
                downscale = 1,
                shp_name = None,
                save_to_file=True,

                keep_intermediate_file = False,
                n_jobs = -1,
                line_fit = 'ols',
                azimuths = DEFAULT_AZIMUTHS,
                clustering = 'global',
                edge_method = 'prewitt',
                edge_cutoff = None,
                elev_min = 10,
                elev_max = None):
    """
    Extract lineaments from a (large) DEM and export results as a shapefile.
    This will involve image splitting, and the use of parallel computing to achieve calculation efficiency.

    Parameters
    ----------
    im_path : str
        Path to input DEM.
    tempfolder : str, optional
        Folder for temporary files (default is 'temp').
    eps : float, optional
        Edge detection sensitivity (default is 1.2).
    thresh : float, optional
        Edge threshold value (default is 40).
    min_dist : float, optional
        Minimum distance between lines (default is 10).
    seg_len : float, optional
        Minimum line segment length (default is 10).
    split_size : int, optional
        DEM tile size for splitting (default is 500).
    z_multip : float, optional
        Vertical exaggeration factor (default is 1).
    downscale : float, optional
        Downscaling factor for DEM (default is 1).
    shp_name : str, optional
        Output shapefile name.
    save_to_file : bool, optional
        Whether to save shapefile to disk (default is True).
    keep_intermediate_file : bool, optional
        Retain temporary files (default is False).
    n_jobs : int, optional
        Number of parallel worker processes passed to joblib (default is -1, all cores).
    line_fit : {'ols', 'tls'}, optional
        Line-fitting method (default 'ols'); see convert_points_to_line.
    azimuths : sequence of float, optional
        Hillshade azimuths (default 0-150 step 30); see extract_lineament_points.
    edge_method, edge_cutoff : optional
        Edge filter and cut-off (default Prewitt > 100); see extract_lineament_points.
    elev_min, elev_max : float or None, optional
        Only edge points with elev_min < elevation <= elev_max are used; None means no limit
        (default above 10, no upper limit, as up to v1.2).
    clustering : {'global', 'tile'}, optional
        'global' (default): tiles are used only for the raster steps; edge points of all tiles
        are clustered and fitted together, so lineaments continue across tile edges and the
        result does not depend on split_size (see dem_to_lines_global).
        'tile' (behaviour up to v1.1): every tile is processed completely on its own
        (dem_to_line), so lineaments are cut at tile edges.

    Returns
    -------
    lines : dataFrame
        Extracted lineament shapefile.
    """

    im_path = os.path.normpath(im_path)

    if clustering == 'global':
        df = dem_to_lines_global(im_path, eps=eps, thresh=thresh, min_dist=min_dist,
                                 seg_len=seg_len, split_size=split_size, z_multip=z_multip,
                                 downscale=downscale, n_jobs=n_jobs, line_fit=line_fit,
                                 azimuths=azimuths, edge_method=edge_method,
                                 edge_cutoff=edge_cutoff, elev_min=elev_min,
                                 elev_max=elev_max)
        if save_to_file:
            if shp_name is None:
                shp_name = os.path.splitext(os.path.basename(im_path))[0]
            with rasterio.open(im_path) as ds:
                crs = ds.crs.to_wkt() if ds.crs else None
            write_lines_shp(df, shp_name, crs)
        return df
    if clustering != 'tile':
        raise ValueError(f"clustering must be 'global' or 'tile', got {clustering!r}")

    if os.path.isdir(tempfolder):
        'delete content' 
        files = glob.glob(f'{tempfolder}/*')
        for f in files:
            os.remove(f)
    else:
        'create new folder'
        os.mkdir(tempfolder)


    image_splitting(im_path=im_path, split_size=split_size, tempfolder=tempfolder)
    if edge_cutoff is None:
        edge_cutoff = edge_cutoff_default(edge_method)

    flist = glob.glob(f'{tempfolder}/*.tiff')
    cases = pd.DataFrame(zip(flist, 
                             [tempfolder]*len(flist), 
                             [eps]*len(flist), 
                             [thresh]*len(flist), 
                             [min_dist]*len(flist), 
                             [seg_len]*len(flist), 
                             [z_multip]*len(flist),
                             [downscale]*len(flist),
                             [True]*len(flist),
                             [line_fit]*len(flist),
                             [tuple(azimuths)]*len(flist),
                             [edge_method]*len(flist),
                             [edge_cutoff]*len(flist),
                             [elev_min]*len(flist),
                             [elev_max]*len(flist))).values

    from joblib import Parallel, delayed
    Parallel(n_jobs=n_jobs)(delayed(dem_to_line)(*c) for c in cases)

    fname = im_path.split('\\')[-1].split('.')[0]
    csv_name  = f'{tempfolder}\\{fname}.csv'
    
    if shp_name == None:
        shp_name  = f'{fname}'

    df = merge_lines_csv_to_shp(tempfolder=tempfolder, 
                                shppath=shp_name, 
                                save_to_file=save_to_file)
    

    if keep_intermediate_file == False:

        if os.path.isdir(tempfolder):
            'delete content' 
            files = glob.glob(f'{tempfolder}/*')
            for f in files:
                os.remove(f)
            os.removedirs(tempfolder)

    return df


def dem_to_shp_small(im_path, 
                     tempfolder='temp', 
                     eps=1.2, 
                     thresh=40, 
                     min_dist=10, 
                     seg_len=10, 
                     z_multip=1,
                     downscale=1,
                     shp_name=None, 
                     save_to_file=True,
                     line_fit='ols',
                     azimuths=DEFAULT_AZIMUTHS,
                     edge_method='prewitt',
                     edge_cutoff=None,
                     elev_min=10,
                     elev_max=None):
    
    """
    Extract lineaments from a (small) DEM and export results as a shapefile. 
    The image will not splited, and be run as single chunk. This process only use single core, 
    therefore calculation for large dataset will took very long time.

    Parameters
    ----------
    im_path : str
        Path to the input DEM file.
    tempfolder : str, optional
        Folder for temporary outputs (default is 'temp').
    eps : float, optional
        Edge detection sensitivity (default is 1.2).
    thresh : float, optional
        Edge threshold value (default is 40).
    min_dist : float, optional
        Minimum distance between line segments (default is 10).
    seg_len : float, optional
        Minimum segment length (default is 10).
    z_multip : float, optional
        Vertical exaggeration multiplier (default is 1).
    downscale : float, optional
        DEM downscaling factor (default is 1).
    shp_name : str, optional
        Output shapefile name.
    save_to_file : bool, optional
        Whether to save shapefile to disk (default is True).

    Returns
    -------
    lines : dataFrame
        Extracted lineament features.
    """

    im_path = os.path.normpath(im_path)
    if os.path.isdir(tempfolder):
        'delete content' 
        files = glob.glob(f'{tempfolder}/*')
        for f in files:
            os.remove(f)
    else:
        'create new folder'
        os.mkdir(tempfolder)
    print(im_path)
    dem, extent, lines, im_prewitt, im_prewitt_clip, container  = dem_to_line(im_path, 
                                                                              tempfolder=tempfolder, 
                                                                              eps=eps, 
                                                                              thresh=thresh, 
                                                                              min_dist=min_dist, 
                                                                              seg_len=seg_len,
                                                                              z_multip=z_multip,
                                                                              downscale=downscale,
                                                                              save_csv=True,
                                                                              line_fit=line_fit,
                                                                              azimuths=azimuths,
                                                                              edge_method=edge_method,
                                                                              edge_cutoff=edge_cutoff,
                                                                              elev_min=elev_min,
                                                                              elev_max=elev_max)
    
    fname = im_path.split('\\')[-1].split('.')[0]
    csv_name  = f'{tempfolder}\\{fname}.csv'
    
    if shp_name == None:
        shp_name  = f'{fname}'


    merge_single_csv_to_shp(csv_name, shp_name, save_to_file)

    if os.path.isdir(tempfolder):
        'delete content' 
        files = glob.glob(f'{tempfolder}/*')
        for f in files:
            os.remove(f)
        os.removedirs(tempfolder)


    return lines

