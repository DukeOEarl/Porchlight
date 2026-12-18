"""Reference imagery for alignment: chips from Kentucky's public image services,
in UTM zone 16N (EPSG:32616, meters), cached on disk.

A chip is (img: uint8 grayscale array, (x0, y1, res)) where (x0, y1) is the
top-left corner in meters and res is meters per pixel.
"""
import hashlib, os, subprocess, time, urllib.error, urllib.request
import numpy as np
import cv2

KY = 'https://kyraster.ky.gov/arcgis/rest/services/ImageServices/'
REFS = {
    # 1990s USGS black-and-white orthophotos: looks most like old film
    'doq': 'Ky_DOQ_BW_PHASE1_1M',
    # 2004 USDA NAIP, color, 1 m
    'naip2004': 'Ky_NAIP_2004_1M',
    'naip2008': 'Ky_NAIP_2008_1M',
}
EPSG = 32616
CACHE = os.environ.get('ALIGN_CACHE', '/tmp/align-cache')
MAXPX = 2000


def _get(url, tries=4):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + '.png')
    if os.path.exists(path):
        img = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        if img is not None:
            return img
    last = None
    for i in range(tries):
        try:
            if i % 2 == 0:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Porchlight aligner; github.com/DukeOEarl/Porchlight)',
                                                           'Accept': 'image/png,image/*;q=0.9,*/*;q=0.5'})
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
            else:  # alternate with curl, which some servers treat differently
                data = subprocess.run(['curl', '-sSfL', '--max-time', '120', '-A', 'Mozilla/5.0 (Porchlight aligner)', url],
                                      check=True, capture_output=True).stdout
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
            if img is None:
                raise ValueError(f'not an image: {data[:300]!r}')
            cv2.imwrite(path, img)
            return img
        except urllib.error.HTTPError as e:
            body = e.read()[:300]
            last = f'HTTP {e.code} {body!r}'
        except Exception as e:
            last = repr(e)
        print(f'  fetch retry {i+1}/{tries}: {last}\n    {url}', flush=True)
        time.sleep(2 + 3 * i)
    raise RuntimeError(f'could not fetch reference image: {last}')


def chip(ref, x0, y0, x1, y1, res):
    """Grayscale reference chip covering [x0,x1]x[y0,y1] (UTM meters) at res m/px."""
    svc = REFS.get(ref, ref)
    W, H = int(round((x1 - x0) / res)), int(round((y1 - y0) / res))
    out = np.zeros((H, W), np.uint8)
    for ty in range(0, H, MAXPX):
        for tx in range(0, W, MAXPX):
            w, h = min(MAXPX, W - tx), min(MAXPX, H - ty)
            bx0, by1 = x0 + tx * res, y1 - ty * res
            bx1, by0 = bx0 + w * res, by1 - h * res
            url = (f'{KY}{svc}/ImageServer/exportImage?bbox={bx0:.2f},{by0:.2f},{bx1:.2f},{by1:.2f}'
                   f'&bboxSR={EPSG}&imageSR={EPSG}&size={w},{h}&format=png&interpolation=RSP_BilinearInterpolation&f=image')
            img = _get(url)
            if img.shape != (h, w):
                img = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)
            out[ty:ty + h, tx:tx + w] = img
    return out, (x0, y1, res)


def world_to_px(geo):
    """3x3 matrix: UTM meters -> chip pixels."""
    x0, y1, res = geo
    return np.array([[1 / res, 0, -x0 / res], [0, -1 / res, y1 / res], [0, 0, 1]], float)
