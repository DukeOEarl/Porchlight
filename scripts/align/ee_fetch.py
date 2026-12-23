"""Find and download USGS EarthExplorer aerial frames over Warren County.

Uses the USGS Machine-to-Machine (M2M) API. Needs an EarthExplorer account with
M2M access and an application token:
  EE_USERNAME   your EarthExplorer user name
  EE_TOKEN      an M2M application token (EarthExplorer profile -> "Application Tokens")
In GitHub these are repository secrets.

  python3 ee_fetch.py search <year> [datasets...]      list frames for a year
  python3 ee_fetch.py download <year> <out dir> [datasets...]
  python3 ee_fetch.py browse <year> <out dir> [datasets...]   public previews only (no download access needed)

Each downloaded frame gets <out>/<entityId>.json with its published footprint
(corner coordinates), date and source, which the aligner uses as its starting guess.
"""
import json, os, sys, time, urllib.error, urllib.request, zipfile, io

API = 'https://m2m.cr.usgs.gov/api/api/json/stable/'
# Warren County, KY with a margin (lon/lat)
WEST, SOUTH, EAST, NORTH = -86.74, 36.78, -86.13, 37.18
# Aerial Photo Single Frames (1937-2014), National High Altitude Photography (1980-89),
# National Aerial Photography Program (1987-2007)
DATASETS = ['aerial_combin', 'napp']
# EE_BBOX="west,south,east,north" narrows the search (e.g. one town for a test run)
if os.environ.get('EE_BBOX'):
    WEST, SOUTH, EAST, NORTH = map(float, os.environ['EE_BBOX'].split(','))


class EE:
    def __init__(self):
        user, token = os.environ.get('EE_USERNAME'), os.environ.get('EE_TOKEN')
        if not user or not token:
            sys.exit('Set EE_USERNAME and EE_TOKEN (EarthExplorer M2M application token).')
        self.key = None
        self.key = self.call('login-token', {'username': user, 'token': token})

    def call(self, endpoint, payload, tries=4):
        data = json.dumps(payload).encode()
        for i in range(tries):
            req = urllib.request.Request(API + endpoint, data=data, headers={'Content-Type': 'application/json'})
            if self.key:
                req.add_header('X-Auth-Token', self.key)
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    out = json.load(r)
                if out.get('errorCode'):
                    raise RuntimeError(f"{endpoint}: {out['errorCode']}: {out.get('errorMessage')}")
                return out['data']
            except urllib.error.HTTPError as e:
                body = e.read()[:400].decode('utf-8', 'replace')
                if e.code in (401, 403):  # permission problems won't fix themselves by retrying
                    raise RuntimeError(f'{endpoint}: HTTP {e.code}: {body}') from None
                if i == tries - 1:
                    raise RuntimeError(f'{endpoint}: HTTP {e.code}: {body}') from None
                print(f'  {endpoint} retry {i+1}: HTTP {e.code}: {body}', flush=True)
            except Exception as e:
                if i == tries - 1:
                    raise
                print(f'  {endpoint} retry {i+1}: {e}', flush=True)
                time.sleep(5 * (i + 1))

    def search(self, dataset, year):
        flt = {
            'spatialFilter': {'filterType': 'mbr', 'lowerLeft': {'latitude': SOUTH, 'longitude': WEST},
                              'upperRight': {'latitude': NORTH, 'longitude': EAST}},
            'acquisitionFilter': {'start': f'{year}-01-01', 'end': f'{year}-12-31'},
        }
        scenes, start = [], 1
        while True:
            d = self.call('scene-search', {'datasetName': dataset, 'sceneFilter': flt, 'maxResults': 1000,
                                           'startingNumber': start, 'metadataType': 'summary'})
            scenes += d.get('results') or []
            nxt = d.get('nextRecord')
            if not nxt or nxt <= start or len(scenes) >= d.get('totalHits', 0):
                return scenes
            start = nxt


def frame_info(s, dataset):
    """Corner coordinates (lon, lat) from the published footprint polygon."""
    geo = s.get('spatialCoverage') or s.get('spatialBounds') or {}
    ring = (geo.get('coordinates') or [[]])[0]
    if ring and ring[0] == ring[-1]:
        ring = ring[:-1]
    date = (s.get('temporalCoverage') or {}).get('startDate') or s.get('acquisitionDate') or ''
    browse = [b.get('browsePath') for b in (s.get('browse') or []) if b.get('browsePath')]
    return dict(entityId=s['entityId'], displayId=s.get('displayId'), dataset=dataset,
                date=str(date)[:10], corners_lonlat=ring[:4], browse=browse[0] if browse else None)


def fetch_previews(frames, out):
    """Public preview JPEGs (no download permission needed; ~800 px per frame)."""
    os.makedirs(out, exist_ok=True)
    got = 0
    for f in frames:
        u = f.get('browse')
        if not u or len(f.get('corners_lonlat') or []) < 4:
            continue
        dest = os.path.join(out, f['entityId'] + '.jpg')
        if not os.path.exists(dest):
            try:
                with urllib.request.urlopen(u, timeout=120) as r:
                    data = r.read()
                if data[:2] != b'\xff\xd8':
                    raise ValueError('not a JPEG')
                open(dest, 'wb').write(data)
            except Exception as e:
                print(f"  {f['entityId']}: preview failed: {e}", flush=True)
                continue
        json.dump(dict(f, preview=True), open(os.path.join(out, f['entityId'] + '.json'), 'w'))
        got += 1
    print(f'{got} preview images saved', flush=True)


def download(ee, frames, out):
    os.makedirs(out, exist_ok=True)
    by_ds = {}
    for f in frames:
        by_ds.setdefault(f['dataset'], []).append(f)
    for ds, fs in by_ds.items():
        ids = [f['entityId'] for f in fs]
        opts = []
        for i in range(0, len(ids), 200):
            opts += ee.call('download-options', {'datasetName': ds, 'entityIds': ids[i:i + 200]}) or []
        pick = {}
        for o in opts:
            if not o.get('available'):
                continue
            name = (o.get('productName') or '').lower()
            rank = 0 if 'medium' in name else 1 if 'high' in name else 2
            if o['entityId'] not in pick or rank < pick[o['entityId']][0]:
                pick[o['entityId']] = (rank, o['id'])
        todo = [f for f in fs if f['entityId'] in pick and not os.path.exists(os.path.join(out, f['entityId'] + '.tif'))]
        print(f'{ds}: {len(fs)} frames, {len(pick)} downloadable, {len(todo)} to fetch', flush=True)
        for i in range(0, len(todo), 50):
            batch = todo[i:i + 50]
            req = ee.call('download-request', {'label': f'porchlight-{int(time.time())}',
                                               'downloads': [{'entityId': f['entityId'], 'productId': pick[f['entityId']][1]} for f in batch]})
            urls = {d['entityId']: d['url'] for d in req.get('availableDownloads', []) if d.get('entityId')}
            waiting = {d.get('entityId') for d in req.get('preparingDownloads', [])}
            for _ in range(60):
                if not waiting:
                    break
                time.sleep(20)
                r = ee.call('download-retrieve', {'label': None}) or {}
                for d in (r.get('available') or []):
                    if d.get('entityId') in waiting:
                        urls[d['entityId']] = d['url']; waiting.discard(d['entityId'])
            for f in batch:
                u = urls.get(f['entityId'])
                if not u:
                    print(f"  {f['entityId']}: not ready, skipped", flush=True)
                    continue
                save(u, os.path.join(out, f['entityId']))
                with open(os.path.join(out, f['entityId'] + '.json'), 'w') as fh:
                    json.dump(f, fh)


def save(url, base):
    with urllib.request.urlopen(url, timeout=900) as r:
        data = r.read()
    if data[:2] == b'PK':  # zipped product: keep the largest image inside
        z = zipfile.ZipFile(io.BytesIO(data))
        names = [n for n in z.namelist() if n.lower().endswith(('.tif', '.tiff', '.jpg', '.jpeg', '.png'))]
        name = max(names, key=lambda n: z.getinfo(n).file_size)
        data = z.read(name)
    ext = '.tif' if data[:4] in (b'II*\x00', b'MM\x00*') else '.jpg' if data[:2] == b'\xff\xd8' else '.img'
    with open(base + ext, 'wb') as f:
        f.write(data)
    print(f'  saved {os.path.basename(base)}{ext} ({len(data)/1e6:.1f} MB)', flush=True)


def catalog(ee):
    """Which aerial collections exist, and how many frames per year cover Warren County and Kentucky."""
    names = {}
    for kw in ['aerial', 'nhap', 'napp', 'doq', 'orthophoto', 'high resolution', 'declass']:
        try:
            for d in ee.call('dataset-search', {'catalog': 'EE', 'datasetName': kw}) or []:
                names[d.get('datasetAlias') or d.get('datasetName')] = d.get('collectionName') or d.get('datasetFullName') or ''
        except Exception as e:
            print(f'dataset-search {kw}: {e}', flush=True)
    print('Aerial-type datasets in EarthExplorer:')
    for k, v in sorted(names.items()):
        print(f'  {k:28s} {v}')
    areas = {'Warren County': (WEST, SOUTH, EAST, NORTH), 'Kentucky': (-89.57, 36.50, -81.96, 39.15)}
    for ds in sorted(names):
        for area, (w, s_, e, n) in areas.items():
            row = []
            for year in range(1930, 2021):
                flt = {'spatialFilter': {'filterType': 'mbr', 'lowerLeft': {'latitude': s_, 'longitude': w},
                                         'upperRight': {'latitude': n, 'longitude': e}},
                       'acquisitionFilter': {'start': f'{year}-01-01', 'end': f'{year}-12-31'}}
                try:
                    d = ee.call('scene-search', {'datasetName': ds, 'sceneFilter': flt, 'maxResults': 1, 'metadataType': 'summary'}, tries=2)
                except Exception as ex:
                    print(f'{ds}: {ex}', flush=True)
                    break
                hits = d.get('totalHits') or 0
                if hits:
                    row.append(f'{year}:{hits}')
            if row:
                print(f'\n{ds} | {area} | ' + ' '.join(row), flush=True)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'catalog':
        return catalog(EE())
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    cmd, year = sys.argv[1], int(sys.argv[2])
    rest = sys.argv[3:]
    out = rest.pop(0) if cmd in ('download', 'browse') else None
    datasets = rest or DATASETS
    ee = EE()
    frames = []
    for ds in datasets:
        try:
            got = [frame_info(s, ds) for s in ee.search(ds, year)]
        except Exception as e:
            print(f'{ds}: search failed: {e}', flush=True)
            continue
        print(f'{ds} {year}: {len(got)} frames', flush=True)
        frames += got
    if cmd == 'search':
        for f in frames:
            print(f"  {f['dataset']:14s} {f['date']} {f['displayId']}  preview: {'yes' if f.get('browse') else 'no'}")
    elif cmd == 'browse':
        fetch_previews(frames, out)
    else:
        download(ee, frames, out)


if __name__ == '__main__':
    main()
