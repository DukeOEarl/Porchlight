"""Align every downloaded frame for one year and build map tiles for the slider.

  python3 build_year.py <year> <frames dir> <out dir> [--max-error 20]

<frames dir> holds <entityId>.tif|.jpg and <entityId>.json from ee_fetch.py.
Writes:
  <out>/frames/<entityId>.tif      aligned frame (UTM 16N, gray + alpha)
  <out>/frames/<entityId>.json     alignment report (control points, held-out error)
  <out>/tiles/air<year>/{z}/{x}/{y}.webp
  <out>/tiles/air<year>/meta.json  label, frame count, accuracy summary
Frames whose held-out error is worse than --max-error meters are left out of the
mosaic (their reports are kept so they can be fixed by hand or by volunteers).
"""
import glob, json, math, os, shutil, subprocess, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(__file__))

UTM = None


def to_utm(lonlat):
    global UTM
    if UTM is None:
        from osgeo import osr
        a, b = osr.SpatialReference(), osr.SpatialReference()
        a.ImportFromEPSG(4326); b.ImportFromEPSG(32616)
        a.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER); b.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        UTM = osr.CoordinateTransformation(a, b)
    return np.array([UTM.TransformPoint(float(x), float(y))[:2] for x, y in lonlat])


def corners_ul_ur_lr_ll(pts):
    """Order four footprint corners as upper-left, upper-right, lower-right, lower-left (north up)."""
    c = pts.mean(0)
    ang = np.degrees(np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0]))
    want = [135, 45, -45, -135]
    out = []
    for a in want:
        i = int(np.argmin([abs((x - a + 180) % 360 - 180) for x in ang]))
        out.append(pts[i])
    return np.array(out)


def load_frame(path):
    img = cv2.imread(path, cv2.IMREAD_GRAYSCALE | cv2.IMREAD_ANYDEPTH)
    if img is None:
        from osgeo import gdal
        img = gdal.Open(path).GetRasterBand(1).ReadAsArray()
    if img.dtype != np.uint8:
        lo, hi = np.percentile(img, (0.5, 99.5))
        img = np.clip((img - lo) * 255.0 / max(1, hi - lo), 0, 255).astype(np.uint8)
    # work at ~1.5-2 m per pixel: big scans are slower without being more accurate for this
    h, w = img.shape
    if max(h, w) > 4200:
        s = 4200 / max(h, w)
        img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    return img


def one(args):
    path, meta_path, out_dir = args
    import aligner
    eid = os.path.splitext(os.path.basename(path))[0]
    rep_path = os.path.join(out_dir, eid + '.json')
    lines = []
    log = lambda *m: lines.append(' '.join(map(str, m)))
    try:
        meta = json.load(open(meta_path))
        frame = load_frame(path)
        h, w = frame.shape
        preview = bool(meta.get('preview'))
        if preview:
            aligner.BORDER = (0.13, 0.04, 0.13, 0.10)
        C = corners_ul_ur_lr_ll(to_utm(meta['corners_lonlat']))
        H0 = aligner.corners_to_H(C, w, h, box=aligner.inner_box(w, h))
        side = [float(np.hypot(*(C[(i + 1) % 4] - C[i]))) for i in range(4)]
        log(f"published footprint: center {np.round(C.mean(0)).tolist()} m, sides {[round(x) for x in side]} m, frame {w}x{h}px, corners {meta['corners_lonlat']}")
        opts = dict(cell=900, step=450, pad=200, grid_res=4.0) if preview else {}
        fit, rep = aligner.align(frame, H0, ref='doq', log=log, **opts)
        img, geo = aligner.render(frame, fit, res=4.0 if preview else 1.0, inset=0.04)
        aligner.write_geotiff(os.path.join(out_dir, eid + '.tif'), img, geo)
        rep.update(entityId=eid, date=meta.get('date'), dataset=meta.get('dataset'), ok=True, log=lines)
        rep.pop('cells', None)
    except Exception as e:
        rep = dict(entityId=eid, ok=False, error=repr(e), log=lines)
    json.dump(rep, open(rep_path, 'w'), indent=1)
    cv = (rep.get('cv') or {}).get('rms')
    print(f"{eid}: {'ok' if rep['ok'] else 'FAILED'}" + (f', held-out error {cv:.1f} m' if cv else '') + (f" ({rep.get('error')})" if not rep['ok'] else ''), flush=True)
    return rep


def run(*cmd):
    print('+', ' '.join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def main():
    year, src, out = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    max_err = float(sys.argv[sys.argv.index('--max-error') + 1]) if '--max-error' in sys.argv else 20.0
    maxzoom = int(sys.argv[sys.argv.index('--maxzoom') + 1]) if '--maxzoom' in sys.argv else 16
    fdir = os.path.join(out, 'frames')
    os.makedirs(fdir, exist_ok=True)
    jobs = []
    for meta in sorted(glob.glob(os.path.join(src, '*.json'))):
        eid = os.path.splitext(os.path.basename(meta))[0]
        imgs = [p for p in glob.glob(os.path.join(src, eid + '.*')) if not p.endswith('.json')]
        if imgs:
            jobs.append((imgs[0], meta, fdir))
    print(f'{year}: aligning {len(jobs)} frames', flush=True)
    with ProcessPoolExecutor(max_workers=os.cpu_count() or 2) as ex:
        reps = list(ex.map(one, jobs))

    good = [r for r in reps if r.get('ok') and (r.get('cv') or {}).get('rms', 0) <= max_err]
    print(f'{year}: {len(good)} of {len(reps)} frames within {max_err} m', flush=True)
    if not good:
        sys.exit(f'no frames for {year} aligned well enough')
    # worst first, so the best-aligned frames end up on top where frames overlap
    good.sort(key=lambda r: -(r.get('cv') or {}).get('rms', 99))
    vrt = os.path.join(out, f'mosaic{year}.vrt')
    run('gdalbuildvrt', '-q', '-overwrite', vrt, *[os.path.join(fdir, r['entityId'] + '.tif') for r in good])
    merc = os.path.join(out, f'mosaic{year}_3857.vrt')
    run('gdalwarp', '-q', '-overwrite', '-of', 'VRT', '-t_srs', 'EPSG:3857', '-r', 'bilinear', vrt, merc)
    tiles = os.path.join(out, 'tiles', f'air{year}')
    shutil.rmtree(tiles, ignore_errors=True)
    tiler = shutil.which('gdal2tiles.py') or shutil.which('gdal2tiles') or 'gdal2tiles.py'
    run(tiler, '--xyz', '-q', '-z', f'10-{maxzoom}', '-r', 'bilinear', '-w', 'none', f'--processes={os.cpu_count() or 2}',
        '--tiledriver=WEBP', '--webp-quality=70', '--exclude', merc, tiles)
    errs = [r['cv']['rms'] for r in good if r.get('cv')]
    meta = dict(id=f'air{year}', label=str(year), kind='photo', year=year, frames=len(good), frames_total=len(reps),
                sub=f'Aerial photos, {year} (USGS EarthExplorer), aligned by Porchlight',
                accuracy_m=dict(median=round(float(np.median(errs)), 1), worst=round(float(max(errs)), 1)) if errs else None,
                maxzoom=maxzoom)
    json.dump(meta, open(os.path.join(tiles, 'meta.json'), 'w'), indent=1)
    print(json.dumps(meta, indent=1))


if __name__ == '__main__':
    main()
