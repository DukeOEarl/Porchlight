"""Grid aligner: puts a scanned historical aerial frame on the map.

Pipeline for one frame
  1. Start   - rough frame->world mapping from the four corner coordinates USGS
               publishes for each frame (or any rough guess).
  2. Coarse  - match the whole frame against reference imagery (SIFT + RANSAC
               homography), trying all four 90-degree orientations, then repeat
               once at finer resolution.
  3. Grid    - split the footprint into a grid of overlapping cells (default
               600 m every 500 m). In each cell, measure how far the frame is
               still off from the reference (feature matches, falling back to
               phase correlation on edges). Each good cell gives control points.
  4. Clean   - drop cells that disagree with their neighbors (median / MAD test).
  5. Fit     - thin-plate spline through the control points, which absorbs lens
               distortion, tilt and terrain relief. Report the cross-validated
               error in meters so every frame carries an honest accuracy figure.

All world coordinates are UTM 16N meters (EPSG:32616).
"""
import math
import numpy as np
import cv2
from scipy.interpolate import RBFInterpolator

from refs import chip, world_to_px

CLAHE = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))


def prep(img):
    """Grayscale, contrast-normalized, lightly smoothed (film grain off)."""
    if img.ndim == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    img = cv2.GaussianBlur(img, (3, 3), 0)
    return CLAHE.apply(img)


def edges(img):
    """Gradient magnitude: compares structure, not brightness (works across decades)."""
    f = cv2.GaussianBlur(img.astype(np.float32), (0, 0), 1.5)
    gx, gy = cv2.Sobel(f, cv2.CV_32F, 1, 0), cv2.Sobel(f, cv2.CV_32F, 0, 1)
    m = cv2.magnitude(gx, gy)
    return m / (m.mean() + 1e-6)


_sift = {}


def sift(n):
    if n not in _sift:
        _sift[n] = cv2.SIFT_create(nfeatures=n, contrastThreshold=0.015)
    return _sift[n]


def match(a, b, mask_a=None, ratio=0.8, n=12000):
    """SIFT matches a->b. Returns (pts_a, pts_b) float32 arrays."""
    ka, da = sift(n).detectAndCompute(a, mask_a)
    kb, db = sift(n).detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 8 or len(kb) < 8:
        return np.empty((0, 2), np.float32), np.empty((0, 2), np.float32)
    knn = cv2.BFMatcher(cv2.NORM_L2).knnMatch(da, db, k=2)
    good = [m for m, n in (p for p in knn if len(p) == 2) if m.distance < ratio * n.distance]
    pa = np.float32([ka[m.queryIdx].pt for m in good])
    pb = np.float32([kb[m.trainIdx].pt for m in good])
    return pa, pb


def apply(H, pts):
    pts = np.asarray(pts, float).reshape(-1, 2)
    p = np.c_[pts, np.ones(len(pts))] @ H.T
    return p[:, :2] / p[:, 2:3]


def rot90(k, w, h):
    """Frame-pixel transform that rotates the frame by k*90 degrees about its center."""
    c, s = round(math.cos(k * math.pi / 2)), round(math.sin(k * math.pi / 2))
    cx, cy = w / 2, h / 2
    return np.array([[c, -s, cx - c * cx + s * cy], [s, c, cy - s * cx - c * cy], [0, 0, 1]], float)


def footprint(H, w, h, inset=0.0):
    e = inset
    return apply(H, [(w * e, h * e), (w * (1 - e), h * e), (w * (1 - e), h * (1 - e)), (w * e, h * (1 - e))])


def bbox(pts, margin):
    x0, y0 = pts.min(0) - margin
    x1, y1 = pts.max(0) + margin
    return x0, y0, x1, y1


# Film border to ignore, as fractions of width/height: (left, top, right, bottom).
# Full scans: ~3% all round. EarthExplorer previews add black side bars and a USGS banner.
BORDER = (0.03, 0.03, 0.03, 0.03)


def valid_mask(frame):
    """Exclude the film border, fiducial marks and data strip."""
    h, w = frame.shape[:2]
    l, t, r, b = BORDER
    m = np.zeros((h, w), np.uint8)
    m[int(h * t):int(h * (1 - b)), int(w * l):int(w * (1 - r))] = 255
    return m


def inner_box(w, h):
    l, t, r, b = BORDER
    return w * l, h * t, w * (1 - r), h * (1 - b)


def _to3(M):
    return np.vstack([M, [0, 0, 1]]).astype(float)


def edge_search(F, Fm, R, log=print):
    """Backup coarse match: try small rotations/scales of the frame image and find the
    best shift by phase correlation of edge images. Returns 3x3 (F px -> R px) or None."""
    h, w = R.shape
    a = edges(F) * (Fm > 0)
    b = edges(R)
    win = cv2.createHanningWindow((w, h), cv2.CV_32F)
    best = None
    for ang in np.arange(-8, 8.01, 2.0):
        for sc in (0.94, 0.97, 1.0, 1.03, 1.06):
            S = cv2.getRotationMatrix2D((w / 2, h / 2), ang, sc)
            aw = cv2.warpAffine(a, S, (w, h))
            (dx, dy), resp = cv2.phaseCorrelate(aw, b, win)
            if best is None or resp > best[0]:
                best = (resp, ang, sc, dx, dy, S)
    resp, ang, sc, dx, dy, S = best
    log(f'  edge search: rotation {ang:+.0f} deg, scale {sc:.2f}, shift ({dx:+.0f},{dy:+.0f}) px, response {resp:.3f}')
    if resp < 0.03:
        return None
    S = _to3(S)
    S[0, 2] += dx; S[1, 2] += dy
    return S


def _warp_setup(frame, H, ref, res, margin):
    h, w = frame.shape[:2]
    box = bbox(footprint(H, w, h), margin)
    R, geo = chip(ref, *box, res)
    T = world_to_px(geo)
    A = T @ H
    F = cv2.warpPerspective(frame, A, (R.shape[1], R.shape[0]), flags=cv2.INTER_AREA)
    Fm = cv2.warpPerspective(valid_mask(frame), A, (R.shape[1], R.shape[0]), flags=cv2.INTER_NEAREST)
    return R, T, A, F, Fm


# Published footprints can be rough (EarthExplorer often gives a generic square), so search
# a wide range of sizes: 0.75x to 1.35x.
SCALES = (0.75, 0.8, 0.86, 0.92, 0.97, 1.0, 1.03, 1.08, 1.15, 1.23, 1.35)


def place(frame, H0, ref, size, try_rotations=True, log=print):
    """Step 2a: find where the frame sits using road and field outlines, which survive
    decades better than buildings or trees. Tries each 90-degree orientation, small
    rotations (+-14 deg) and scale changes (0.75-1.35x), and finds the shift by phase correlation."""
    h, w = frame.shape[:2]
    res, margin = 6.0, max(1200, 0.4 * size)
    found = {}
    for k in (range(4) if try_rotations else [0]):
        Hk = H0 @ rot90(k, w, h)
        R, T, A, F, Fm = _warp_setup(frame, Hk, ref, res, margin)
        a = edges(F) * (Fm > 0)
        b = edges(R)
        H_, W_ = R.shape
        win = cv2.createHanningWindow((W_, H_), cv2.CV_32F)
        best = None
        for ang in np.arange(-14, 14.01, 2.0):
            for sc in SCALES:
                S = cv2.getRotationMatrix2D((W_ / 2, H_ / 2), ang, sc)
                (dx, dy), resp = cv2.phaseCorrelate(cv2.warpAffine(a, S, (W_, H_)), b, win)
                if best is None or resp > best[0]:
                    best = (resp, ang, sc, dx, dy, S)
        resp, ang, sc, dx, dy, S = best
        S = _to3(S); S[0, 2] += dx; S[1, 2] += dy
        found[k] = (resp, np.linalg.inv(T) @ S @ A)
        log(f'  place rot {k*90:3d}: response {resp:.3f} (turn {ang:+.0f} deg, scale {sc:.2f}, shift {dx*res:+.0f},{-dy*res:+.0f} m)')
    k0 = max(found, key=lambda k: found[k][0])
    if 0 in found and k0 != 0 and found[0][0] >= 0.8 * found[k0][0]:
        k0 = 0  # keep the published orientation unless another is clearly better
    return found[k0]


def refine(frame, H, ref, res, margin, model, log=print):
    """Step 2b: tighten the placement with SIFT features. Keeps H if matches are weak."""
    R, T, A, F, Fm = _warp_setup(frame, H, ref, res, margin)
    pa, pb = match(prep(F), prep(R), mask_a=Fm, ratio=0.85)
    if len(pa) < 12:
        log(f'  refine @ {res:.1f} m: {len(pa)} matches, kept previous placement')
        return H, 0
    if model == 'homography':
        Hc, inl = cv2.findHomography(pa, pb, cv2.USAC_MAGSAC, max(1.5, 4.0 / res), maxIters=20000, confidence=0.9999)
    else:
        M, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=max(1.5, 5.0 / res), maxIters=20000)
        Hc = _to3(M) if M is not None else None
    n = int(inl.sum()) if inl is not None else 0
    need = 40 if model == 'homography' else 15
    if Hc is None or n < need:
        log(f'  refine @ {res:.1f} m ({model}): {len(pa)} matches, {n} inliers, kept previous placement')
        return H, n
    Hn = np.linalg.inv(T) @ Hc @ A
    h, w = frame.shape[:2]
    moved = np.hypot(*(footprint(Hn, w, h, .1) - footprint(H, w, h, .1)).T).max()
    if moved > margin:
        log(f'  refine @ {res:.1f} m: jumped {moved:.0f} m, rejected')
        return H, 0
    log(f'  refine @ {res:.1f} m ({model}): {n} inliers, moved up to {moved:.0f} m')
    return Hn, n


def cell_shift(Fc, Rc, mc):
    """How far (dx, dy) in chip pixels the frame chip must move to sit on the reference chip.
    Returns (dx, dy, quality, method) or None."""
    pa, pb = match(prep(Fc), prep(Rc), mask_a=mc, ratio=0.78, n=2500)
    if len(pa) >= 10:
        M, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=2.5, maxIters=5000)
        n = int(inl.sum()) if inl is not None else 0
        if M is not None and n >= 8:
            c = np.array([Fc.shape[1] / 2, Fc.shape[0] / 2, 1.0])
            d = M @ c - c[:2]
            scale = math.hypot(M[0, 0], M[1, 0])
            if 0.9 < scale < 1.1:
                return d[0], d[1], n, 'features'
    # fall back: phase correlation on gradient images (robust to tone changes)
    a, b = edges(Fc), edges(Rc)
    win = cv2.createHanningWindow(a.shape[::-1], cv2.CV_32F)
    (dx, dy), resp = cv2.phaseCorrelate(a * (mc > 0), b, win)
    if resp > 0.07:
        return dx, dy, resp * 100, 'phase'
    return None


class HomMap:
    """A homography as a frame px <-> world mapping (same interface as Fit)."""
    def __init__(self, H):
        self.H, self.Hi = H, np.linalg.inv(H)
    def fwd(self, p):
        return apply(self.H, p)
    def inv(self, p):
        return apply(self.Hi, p)


def warp_to_grid(img, M, geo, n, lattice=17, interp=cv2.INTER_LINEAR):
    """Sample a frame onto an n x n world grid (top-left x0,y1, res) through mapping M."""
    x0, y1, res = geo
    g = np.linspace(0, n - 1, lattice)
    G = np.array([(x0 + (x + .5) * res, y1 - (y + .5) * res) for y in g for x in g])
    S = M.inv(G).reshape(lattice, lattice, 2).astype(np.float32)
    mx = cv2.resize(S[..., 0], (n, n), interpolation=cv2.INTER_LINEAR)
    my = cv2.resize(S[..., 1], (n, n), interpolation=cv2.INTER_LINEAR)
    return cv2.remap(img, mx, my, interp, borderValue=0)


def frame_outline(M, w, h, inset, k=24):
    t = np.linspace(inset, 1 - inset, k)
    pts = [(x * w, inset * h) for x in t] + [((1 - inset) * w, y * h) for y in t] + \
          [(x * w, (1 - inset) * h) for x in t[::-1]] + [(inset * w, y * h) for y in t[::-1]]
    return M.fwd(np.array(pts))


def grid_refine(frame, M, ref, res, cell, step, pad, log=print):
    """Per-cell offsets on a regular world grid, measured through mapping M (frame px <-> world m).
    Returns control points (frame px, world m) and the per-cell measurements."""
    h, w = frame.shape[:2]
    fp = frame_outline(M, w, h, inset=0.035)
    x0, y0, x1, y1 = bbox(fp, 0)
    xs = np.arange(math.floor(x0 / step) * step, x1, step) + step / 2
    ys = np.arange(math.floor(y0 / step) * step, y1, step) + step / 2
    poly = fp.astype(np.float32).reshape(-1, 1, 2)
    vm = valid_mask(frame)
    R, geo = chip(ref, x0 - cell, y0 - cell, x1 + cell, y1 + cell, res)
    T = world_to_px(geo)
    cells = []
    for cy in ys:
        for cx in xs:
            if cv2.pointPolygonTest(poly, (float(cx), float(cy)), True) < cell * 0.15:
                continue
            half = cell / 2 + pad
            n = int(round(2 * half / res))
            r0 = apply(T, [(cx - half, cy + half)])[0]
            ix, iy = int(round(r0[0])), int(round(r0[1]))
            Rc = R[iy:iy + n, ix:ix + n]
            if Rc.shape != (n, n) or Rc.std() < 4:
                continue
            cgeo = (cx - half, cy + half, res)
            Fc = warp_to_grid(frame, M, cgeo, n, interp=cv2.INTER_AREA)
            mc = warp_to_grid(vm, M, cgeo, n, interp=cv2.INTER_NEAREST)
            if (mc > 0).mean() < 0.45 or Fc.std() < 4:
                continue
            s = cell_shift(Fc, Rc, mc)
            if s is None:
                continue
            dx, dy, q, how = s
            # frame content shown at the chip center (cx, cy) truly lies at (cx + dx*res, cy - dy*res)
            cells.append(dict(cx=cx, cy=cy, dx=dx * res, dy=-dy * res, q=float(q), how=how))
    log(f'  grid: {len(cells)} cells measured ({sum(c["how"]=="features" for c in cells)} by features)')
    cells = reject_outliers(cells, step, log)
    src = M.inv(np.array([(c['cx'], c['cy']) for c in cells])) if cells else np.empty((0, 2))
    dst = np.array([(c['cx'] + c['dx'], c['cy'] + c['dy']) for c in cells]) if cells else np.empty((0, 2))
    return src, dst, cells


def reject_outliers(cells, step, log=print):
    if len(cells) < 5:
        return cells
    P = np.array([(c['cx'], c['cy']) for c in cells])
    D = np.array([(c['dx'], c['dy']) for c in cells])
    keep = []
    for i, p in enumerate(P):
        near = np.where(np.hypot(*(P - p).T) <= 2.01 * step)[0]
        near = near[near != i]
        if len(near) < 2:
            ref = np.median(D, 0)
            spread = np.median(np.hypot(*(D - ref).T))
        else:
            ref = np.median(D[near], 0)
            spread = np.median(np.hypot(*(D[near] - ref).T))
        if np.hypot(*(D[i] - ref)) <= max(6.0, 3.5 * spread):
            keep.append(cells[i])
    log(f'  grid: kept {len(keep)} of {len(cells)} after neighbor check')
    return keep


class Fit:
    """Thin-plate spline frame px <-> world m, with cross-validated error."""

    def __init__(self, src, dst, smoothing=None):
        self.src, self.dst = np.asarray(src, float), np.asarray(dst, float)
        n = len(self.src)
        self.kind = 'tps' if n >= 12 else 'homography'
        if self.kind == 'tps':
            sm = smoothing if smoothing is not None else 0.5 * n
            deg = 3 if n >= 40 else 1
            try:
                self.fwd = RBFInterpolator(self.src, self.dst, kernel='thin_plate_spline', smoothing=sm, degree=deg)
                self.inv = RBFInterpolator(self.dst, self.src, kernel='thin_plate_spline', smoothing=sm, degree=deg)
            except Exception:
                self.kind = 'homography'
        if self.kind != 'tps':
            Hm, _ = cv2.findHomography(self.src, self.dst, 0)
            self.fwd = lambda p, H=Hm: apply(H, p)
            self.inv = lambda p, H=np.linalg.inv(Hm): apply(H, p)
        self.sm = smoothing

    def cv_error(self, folds=5):
        """k-fold error in meters at held-out control points."""
        n = len(self.src)
        if n < 15:
            return None
        idx = np.random.default_rng(0).permutation(n)
        err = []
        for f in range(folds):
            test = idx[f::folds]
            train = np.setdiff1d(idx, test)
            m = Fit(self.src[train], self.dst[train], self.sm)
            err += list(np.hypot(*(m.fwd(self.src[test]) - self.dst[test]).T))
        err = np.array(err)
        return dict(rms=float(np.sqrt((err ** 2).mean())), p50=float(np.median(err)), p90=float(np.percentile(err, 90)))


def align(frame, H0, ref='doq', cell=400, step=250, pad=120, passes=3, grid_res=1.0, log=print, try_rotations=True):
    """Full alignment of one frame (uint8 grayscale). Returns (Fit, report)."""
    h, w = frame.shape[:2]
    size = max(np.ptp(footprint(H0, w, h), 0))
    log(f'frame {w}x{h}px, rough footprint ~{size/1000:.1f} km')
    resp, H = place(frame, H0, ref, size, try_rotations=try_rotations, log=log)
    if resp < 0.02:
        raise RuntimeError(f'could not place frame (best response {resp:.3f})')
    H, n1 = refine(frame, H, ref, 2.5, 200, 'similarity', log)
    H, n2 = refine(frame, H, ref, 1.6, 100, 'homography', log)
    c2 = (max(n1, n2), H)
    M = HomMap(c2[1])
    fit, cells = None, []
    for p in range(passes):
        src, dst, cells_p = grid_refine(frame, M, ref, res=grid_res, cell=cell, step=step, pad=pad if p == 0 else pad / 2, log=log)
        if len(src) < 6:
            if fit is None:
                log('  grid refinement too sparse; using the coarse fit only')
                g = 12
                src = np.array([(x, y) for x in np.linspace(.05, .95, g) * w for y in np.linspace(.05, .95, g) * h])
                dst = M.fwd(src)
                fit = Fit(src, dst)
            break
        fit, cells, M = Fit(src, dst), cells_p, None
        M = fit
        moved = np.median(np.hypot(*np.array([(c['dx'], c['dy']) for c in cells_p]).T))
        log(f'  pass {p+1}: {len(src)} control points, median correction {moved:.1f} m')
        if moved < 0.75 and p > 0:
            break
    report = dict(control_points=int(len(fit.src)), kind=fit.kind, cv=fit.cv_error(),
                  place_response=round(float(resp), 3), coarse_inliers=int(c2[0]),
                  cells=[{k: (round(v, 2) if isinstance(v, float) else v) for k, v in c.items()} for c in cells])
    log(f"  fit: {fit.kind} through {len(fit.src)} control points; held-out error {report['cv']}")
    return fit, report


def corners_to_H(corners_world, w, h, box=None):
    """Rough frame->world homography from 4 world corners (UL, UR, LR, LL) of the photo area
    (box = x0, y0, x1, y1 in frame pixels; default the whole frame)."""
    x0, y0, x1, y1 = box or (0, 0, w, h)
    src = np.float32([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    return cv2.getPerspectiveTransform(src, np.float32(corners_world)).astype(float)


def render(frame, fit, res=1.0, inset=0.03):
    """Resample the frame onto a north-up UTM grid. Returns (rgba uint8, (x0, y1, res))."""
    h, w = frame.shape[:2]
    edge = np.array([(x, y) for x in np.linspace(inset, 1 - inset, 25) * w for y in (inset * h, (1 - inset) * h)] +
                    [(x, y) for y in np.linspace(inset, 1 - inset, 25) * h for x in (inset * w, (1 - inset) * w)])
    wp = fit.fwd(edge)
    x0, y0 = np.floor(wp.min(0) / res) * res
    x1, y1 = np.ceil(wp.max(0) / res) * res
    W, Hh = int((x1 - x0) / res), int((y1 - y0) / res)
    out = np.zeros((Hh, W, 2), np.uint8)
    block = 512
    for by in range(0, Hh, block):
        for bx in range(0, W, block):
            bw, bh = min(block, W - bx), min(block, Hh - by)
            # inverse map on a coarse lattice, then interpolate (TPS evaluation is expensive)
            gx = np.linspace(bx, bx + bw - 1, 17)
            gy = np.linspace(by, by + bh - 1, 17)
            G = np.array([(x0 + (x + .5) * res, y1 - (y + .5) * res) for y in gy for x in gx])
            S = fit.inv(G).reshape(17, 17, 2).astype(np.float32)
            mx = cv2.resize(S[..., 0], (bw, bh), interpolation=cv2.INTER_LINEAR)
            my = cv2.resize(S[..., 1], (bw, bh), interpolation=cv2.INTER_LINEAR)
            out[by:by + bh, bx:bx + bw, 0] = cv2.remap(frame, mx, my, cv2.INTER_LINEAR, borderValue=0)
            l, t, r, b = (max(inset, v) for v in BORDER)
            inside = (mx > l * w) & (mx < (1 - r) * w) & (my > t * h) & (my < (1 - b) * h)
            out[by:by + bh, bx:bx + bw, 1] = inside.astype(np.uint8) * 255
    return out, (x0, y1, res)


def write_geotiff(path, gray_alpha, geo, epsg=32616):
    from osgeo import gdal, osr
    x0, y1, res = geo
    h, w = gray_alpha.shape[:2]
    ds = gdal.GetDriverByName('GTiff').Create(path, w, h, 2, gdal.GDT_Byte, ['COMPRESS=DEFLATE', 'TILED=YES'])
    ds.SetGeoTransform((x0, res, 0, y1, 0, -res))
    sr = osr.SpatialReference(); sr.ImportFromEPSG(epsg)
    ds.SetProjection(sr.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(gray_alpha[..., 0])
    ds.GetRasterBand(2).WriteArray(gray_alpha[..., 1])
    ds.GetRasterBand(2).SetColorInterpretation(gdal.GCI_AlphaBand)
    ds = None
