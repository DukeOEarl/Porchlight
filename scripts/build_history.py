#!/usr/bin/env python3
"""Build map tiles from USGS historical topographic maps of Warren County, KY.

For each era it asks The National Map which quadrangle maps exist, keeps the
latest edition of each quad within the era, trims the white map margins (the
"collar") at the quad's neatline, stitches the quads together and cuts
Web Mercator tiles (WebP) for the site.

Output: <out>/tiles/<era>/{z}/{x}/{y}.webp and <out>/tiles/eras.json
Needs GDAL command-line tools (gdalinfo, gdal_translate, gdalwarp,
gdalbuildvrt, gdal2tiles.py) and network access. Runs in GitHub Actions.

Usage: python3 scripts/build_history.py <out dir> [work dir]
"""
import json, math, os, re, shutil, subprocess, sys, urllib.parse, urllib.request
from collections import defaultdict

OUT = sys.argv[1] if len(sys.argv) > 1 else 'history'
WORK = sys.argv[2] if len(sys.argv) > 2 else '/tmp/porchlight-history'

# Warren County, KY, with a little margin (west, south, east, north)
BBOX = (-86.74, 36.78, -86.13, 37.18)

ERAS = [
    # id, years (inclusive), map scales to use, cell size in degrees, max zoom
    dict(id='1920s', lo=1900, hi=1945, scales=(62500,), cell=0.25, maxzoom=15,
         sub='USGS topographic map, 1:62,500 (a drawn map, not a photo)'),
    dict(id='1950s', lo=1946, hi=1958, scales=(24000,), cell=0.125, maxzoom=16,
         sub='USGS topographic maps, 1:24,000 (drawn from aerial photos)'),
    dict(id='1960s', lo=1959, hi=1975, scales=(24000,), cell=0.125, maxzoom=16,
         sub='USGS topographic maps, 1:24,000 (drawn from aerial photos)'),
]

API = 'https://tnmaccess.nationalmap.gov/api/v1/products'
NAME = re.compile(r'/(?P<st>[A-Z]{2})_(?P<name>[^/]+?)_(?P<sid>\d+)_(?P<year>\d{4})_(?P<scale>\d+)_geo\.tif$')


def run(*cmd):
    print('+', ' '.join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def products():
    """All historical topo GeoTIFFs touching the county."""
    items, offset = [], 0
    while True:
        q = urllib.parse.urlencode({
            'datasets': 'Historical Topographic Maps', 'prodFormats': 'GeoTIFF',
            'bbox': ','.join(map(str, BBOX)), 'max': 200, 'offset': offset, 'outputFormat': 'JSON'})
        with urllib.request.urlopen(f'{API}?{q}', timeout=120) as r:
            page = json.load(r)
        batch = page.get('items') or []
        items += batch
        offset += len(batch)
        if not batch or offset >= page.get('total', 0):
            return items


def quads_for(era, items):
    """Latest edition of each quad within the era: {quad name: (year, url)}."""
    best = {}
    for it in items:
        url = it.get('downloadURL') or ''
        m = NAME.search(urllib.parse.unquote(url))
        if not m or m['st'] != 'KY':
            continue
        year, scale = int(m['year']), int(m['scale'])
        if scale not in era['scales'] or not (era['lo'] <= year <= era['hi']):
            continue
        name = m['name']
        if name not in best or year > best[name][0]:
            best[name] = (year, url)
    return best


def download(url, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return
    tmp = dest + '.part'
    with urllib.request.urlopen(url, timeout=600) as r, open(tmp, 'wb') as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    os.replace(tmp, dest)


def info(path):
    return json.loads(subprocess.run(['gdalinfo', '-json', path], check=True, capture_output=True, text=True).stdout)


def neatline(path, cell):
    """The quad's own cell, found from the map's center rounded to the quad grid.
    Old quads are on the NAD27 graticule, so the cut is made in NAD27 (EPSG:4267)."""
    poly = info(path)['wgs84Extent']['coordinates'][0]
    lon = sum(p[0] for p in poly) / len(poly)
    lat = sum(p[1] for p in poly) / len(poly)
    w = math.floor(lon / cell) * cell
    s = math.floor(lat / cell) * cell
    return w, s, w + cell, s + cell


def build_era(era, quads):
    d = os.path.join(WORK, era['id'])
    os.makedirs(d, exist_ok=True)
    parts = []
    for name, (year, url) in sorted(quads.items()):
        src = os.path.join(d, re.sub(r'\W+', '_', name) + f'_{year}.tif')
        try:
            download(url, src)
            rgb = src[:-4] + '_rgb.tif'
            bands = info(src)['bands']
            if bands and bands[0].get('colorInterpretation') == 'Palette':
                run('gdal_translate', '-q', '-expand', 'rgb', '-co', 'COMPRESS=DEFLATE', '-co', 'TILED=YES', src, rgb)
            else:
                rgb = src
            w, s, e, n = neatline(src, era['cell'])
            cut = src[:-4] + '_3857.tif'
            run('gdalwarp', '-q', '-overwrite', '-t_srs', 'EPSG:3857', '-te_srs', 'EPSG:4267',
                '-te', str(w), str(s), str(e), str(n), '-r', 'bilinear', '-dstalpha',
                '-co', 'COMPRESS=DEFLATE', '-co', 'TILED=YES', rgb, cut)
            parts.append(cut)
        except Exception as ex:  # one bad sheet shouldn't sink the whole era
            print(f'!! skipped {name} {year}: {ex}', flush=True)
    if not parts:
        return None
    vrt = os.path.join(d, 'mosaic.vrt')
    run('gdalbuildvrt', '-q', '-overwrite', vrt, *parts)
    out = os.path.join(OUT, 'tiles', era['id'])
    tiler = shutil.which('gdal2tiles.py') or shutil.which('gdal2tiles') or 'gdal2tiles.py'
    run(tiler, '--xyz', '-q', '-z', f"10-{era['maxzoom']}", '-r', 'bilinear', '-w', 'none',
        f'--processes={os.cpu_count() or 2}', '--tiledriver=WEBP', '--webp-quality=72', '--exclude', vrt, out)
    return out


def main():
    items = products()
    print(f'{len(items)} historical topo products found', flush=True)
    eras = []
    for era in ERAS:
        quads = quads_for(era, items)
        print(f"{era['id']}: {len(quads)} quads: " + ', '.join(f'{n} {y}' for n, (y, _) in sorted(quads.items())), flush=True)
        if not quads or not build_era(era, quads):
            continue
        years = sorted({y for y, _ in quads.values()})
        label = str(years[0]) if len(years) == 1 else f'{years[0]}–{str(years[-1])[-2:]}'
        eras.append(dict(id=era['id'], label=label, years=years, sub=era['sub'], maxzoom=era['maxzoom'],
                         quads=sorted(f'{n} {y}' for n, (y, _) in quads.items())))
    os.makedirs(os.path.join(OUT, 'tiles'), exist_ok=True)
    with open(os.path.join(OUT, 'tiles', 'eras.json'), 'w') as f:
        json.dump(eras, f, indent=1)
    print(json.dumps(eras, indent=1))


if __name__ == '__main__':
    main()
