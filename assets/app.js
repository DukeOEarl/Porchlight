/* Porchlight · Warren County, KY
   A static page: Leaflet map on Kentucky's public aerial imagery,
   landmark pins from data/places.json and approved community stories
   from data/stories.json (built from GitHub issues at deploy time). */
(() => {
'use strict';

const REPO = 'DukeOEarl/Porchlight';
const KY = 'https://kyraster.ky.gov/arcgis/rest/services/ImageServices/';

/* Aerial layers, oldest first. `svc` is a Kentucky ArcGIS ImageServer. */
let LAYERS = [
  {id:'1990s', label:'1990s', sub:'USGS black-and-white photos (exact year varies by area)', svc:'Ky_DOQ_BW_PHASE1_1M', from:1976, to:1999},
  {id:'2004',  label:'2004',  sub:'USDA NAIP, 1-meter', svc:'Ky_NAIP_2004_1M', from:2000, to:2005},
  {id:'2008',  label:'2008',  sub:'USDA NAIP, 1-meter', svc:'Ky_NAIP_2008_1M', from:2006, to:2009},
  {id:'2012',  label:'2012–14', tick:'’12–14', sub:'KyFromAbove Phase 1', svc:'Ky_KYAPED_Imagery_WGS84WM', from:2010, to:2014},
  {id:'2016',  label:'2016',  sub:'USDA NAIP', svc:'Ky_NAIP_2016_2FT', from:2015, to:2017},
  {id:'2020',  label:'2019–22', tick:'’19–22', sub:'KyFromAbove Phase 2', svc:'Ky_KYAPED_Phase2_6IN_WGS84WM', from:2018, to:2021},
  {id:'2024',  label:'2022–24', tick:'’22–24', sub:'KyFromAbove Phase 3, 3-inch', svc:'Ky_KYAPED_Phase3_3IN_WGS84WM', from:2022, to:9999}
];
/* Historical USGS topographic maps, statewide, from Esri's public image service of the USGS
   Historical Topographic Map Collection. Each stop shows the newest map in print by that year;
   where an area wasn't resurveyed, its older map carries forward. */
const TOPO = 'https://historical1.arcgis.com/arcgis/rest/services/USA_Historical_Topo_Maps/ImageServer/exportImage';
const MAP_YEARS = [1900, 1925, 1940, 1955, 1970, 1985];
const mapRule = y => '&mosaicRule=' + encodeURIComponent(JSON.stringify({
  mosaicMethod:'esriMosaicAttribute', sortField:'DateCurrent', sortValue:y, ascending:true, where:`DateCurrent <= ${y}`}));
LAYERS = [...MAP_YEARS.map((y, i) => ({
  id:'map' + y, kind:'map', label:String(y), topo:y,
  sub:`USGS topographic maps in print by ${y} (drawn maps, newest edition shown)`,
  from:i ? MAP_YEARS[i - 1] + 1 : 0, to:y + (MAP_YEARS[i + 1] ? Math.floor((MAP_YEARS[i + 1] - y) / 2) : 4)
})), ...LAYERS];
LAYERS.find(l => l.id === '1990s').from = 1990;
const layerFor = year => LAYERS.find(l => year <= l.to) || LAYERS[LAYERS.length - 1];
const word = l => l.kind === 'map' ? 'Map' : 'Aerial';

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

/* ---------- map ---------- */
const map = L.map('map', {
  center:[36.985,-86.44], zoom:13, minZoom:7, maxZoom:20, zoomControl:true,
  maxBounds:[[36.2,-90.0],[39.4,-81.5]], maxBoundsViscosity:.8
});
map.createPane('aerialA').style.zIndex = 200;
map.createPane('aerialB').style.zIndex = 210;
map.createPane('labels').style.zIndex = 420;
map.getPane('labels').style.pointerEvents = 'none';

// Background where an aerial year has gaps: USGS topo (public domain).
L.tileLayer('https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}', {
  maxZoom:20, maxNativeZoom:16, attribution:'USGS The National Map'
}).addTo(map);

/* An ArcGIS ImageServer (exportImage) or MapServer (export) drawn as Web Mercator tiles. */
const R = 20037508.342789244;
const ArcTiles = L.TileLayer.extend({
  getTileUrl(c) {
    const n = Math.pow(2, c.z) * 256 / this.options.tileSize;  // tiles across the world at this zoom
    const size = 2 * R / n, minx = -R + c.x * size, maxy = R - c.y * size, px = this.options.tileSize;
    return `${this.options.base}?bbox=${minx},${maxy - size},${minx + size},${maxy}` +
      `&bboxSR=3857&imageSR=3857&size=${px},${px}&format=${this.options.fmt}&transparent=true&f=image${this.options.extra || ''}`;
  }
});
const KyImage = (svc, o) => new ArcTiles('', {base:`${KY}${svc}/ImageServer/exportImage`, fmt:'jpgpng', svc, ...o});
const tiles = {};
const BLANK = 'data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==';
const aerial = (l, pane) => (tiles[l.id + pane] ||= l.topo
  ? new ArcTiles('', {base:TOPO, fmt:'jpgpng', extra:mapRule(l.topo), lid:l.id, pane, maxZoom:20, maxNativeZoom:17, minNativeZoom:9,
      keepBuffer:1, errorTileUrl:BLANK, attribution:'Historical maps: USGS Historical Topographic Map Collection, Esri'})
  : l.url
  ? L.tileLayer(l.url, {lid:l.id, pane, maxZoom:20, maxNativeZoom:l.maxzoom, minNativeZoom:10, keepBuffer:1, errorTileUrl:BLANK,
      attribution:'Historical maps: USGS Historical Topographic Map Collection'})
  : KyImage(l.svc, {lid:l.id,
  pane, maxZoom:20, maxNativeZoom:20, keepBuffer:1,
  attribution:'Aerials: KyFromAbove / USDA NAIP, Kentucky Division of Geographic Information'
}));
// Road names and route numbers: USGS National Transportation Dataset (public domain), 512px tiles so fewer labels are cut at tile edges.
const labels = new ArcTiles('', {base:'https://carto.nationalmap.gov/arcgis/rest/services/transportation/MapServer/export', fmt:'png32',
  pane:'labels', tileSize:512, minZoom:10, maxZoom:20, attribution:'Roads: USGS The National Map'});  // off by default; the Road names button turns it on

/* ---------- state ---------- */
let N = LAYERS.length;
let pos = N - 1;                 // slider position: 0 = oldest layer, N-1 = newest; fractions blend
let left = LAYERS[0], right = LAYERS[N - 1];
let compare = false, split = .5, adding = false, query = '', selId = null;
let items = [];
const markers = new Map();
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

/* ---------- the time slider ----------
   Position p between layers i and i+1 shows layer i fully and layer i+1 on top
   at opacity (p - i), so dragging cross-fades the whole landscape. The layers
   just before and after are kept loaded at opacity 0 so the next fade is ready. */
function blend() {
  const i = Math.min(N - 2, Math.floor(pos)), t = pos - i;
  const want = new Map([[i, 1], [i + 1, t]]);
  if (i > 0) want.set(i - 1, 0);
  if (i + 2 < N) want.set(i + 2, 0);
  for (const k in tiles) {
    const lyr = tiles[k];
    if (lyr.options.pane !== 'aerialA' || !map.hasLayer(lyr)) continue;
    if (!want.has(LAYERS.findIndex(l => l.id === lyr.options.lid))) map.removeLayer(lyr);
  }
  want.forEach((op, idx) => {
    const lyr = aerial(LAYERS[idx], 'aerialA');
    lyr.setZIndex(idx).setOpacity(op);
    if (!map.hasLayer(lyr)) lyr.addTo(map);
  });
  const near = LAYERS[Math.round(pos)];
  $('yLabel').textContent = t > .12 && t < .88 ? `${LAYERS[i].label} → ${LAYERS[i + 1].label}` : near.label;
  $('ySub').textContent = near.sub;
  $('bA').textContent = word(near) + ' · ' + near.label;
  $('yr').value = Math.round(pos / (N - 1) * 1000);
  $('yr').setAttribute('aria-valuetext', near.label);
  [...$('ticks').children].forEach((b, k) => b.classList.toggle('on', k === Math.round(pos)));
}

function show() {
  for (const k in tiles) if (map.hasLayer(tiles[k])) map.removeLayer(tiles[k]);
  if (compare) {
    stop();
    aerial(left, 'aerialA').setZIndex(0).setOpacity(1).addTo(map);
    aerial(right, 'aerialB').setZIndex(0).setOpacity(1).addTo(map);
    $('bA').textContent = '◀ ' + left.label; $('bB').textContent = right.label + ' ▶';
    $('yLabel').textContent = `${left.label} vs ${right.label}`; $('ySub').textContent = 'Drag the divider to compare';
  } else blend();
  $('bB').hidden = $('handle').hidden = !compare; $('cmpPick').hidden = !compare;
  $('years').querySelector('.slide').hidden = compare;
  $('selA').value = left.id; $('selB').value = right.id;
  clip();
}

function buildYears() {
  N = LAYERS.length;
  $('ticks').innerHTML = LAYERS.map((l, k) => `<button type="button" data-k="${k}" style="left:${k / (N - 1) * 100}%" aria-label="${esc(l.label)}">${esc(l.tick || l.label)}</button>`).join('');
  const opts = LAYERS.map(l => `<option value="${l.id}">${esc(l.label)}</option>`).join('');
  $('selA').innerHTML = opts; $('selB').innerHTML = opts;
}
$('ticks').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { stop(); glideTo(+b.dataset.k); } });
$('yr').addEventListener('input', e => { stop(); pos = e.target.value / 1000 * (N - 1); blend(); });

/* glide smoothly to a layer, e.g. when a tick or a story is chosen */
let glide = null;
function glideTo(target) {
  cancelAnimationFrame(glide);
  if (reduced) { pos = target; blend(); return; }
  const from = pos, t0 = performance.now(), dur = 300 + 350 * Math.abs(target - from);
  const step = now => {
    const k = Math.min(1, (now - t0) / dur), e = k < .5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
    pos = from + (target - from) * e; blend();
    if (k < 1) glide = requestAnimationFrame(step);
  };
  glide = requestAnimationFrame(step);
}

/* Play: hold on each year, then fade to the next; loops back to the start */
let playing = false, raf = null;
const HOLD = 900, FADE = 1600;
function play() {
  if (compare) { compare = false; $('cmpBtn').setAttribute('aria-pressed', 'false'); show(); }
  cancelAnimationFrame(glide);
  if (pos >= N - 1.001) { pos = 0; blend(); }
  playing = true; $('playBtn').textContent = '❚❚'; $('playBtn').setAttribute('aria-label', 'Pause');
  let base = Math.floor(pos), t0 = performance.now() - (pos - base) * FADE - HOLD;
  const step = now => {
    if (!playing) return;
    const el = now - t0;
    if (el < HOLD) pos = base;
    else if (el < HOLD + FADE) { const k = (el - HOLD) / FADE; pos = base + (reduced ? (k > .5 ? 1 : 0) : k * k * (3 - 2 * k)); }
    else { base++; pos = base; t0 = now; if (base >= N - 1) { blend(); stop(); return; } }
    blend(); raf = requestAnimationFrame(step);
  };
  raf = requestAnimationFrame(step);
}
function stop() {
  playing = false; cancelAnimationFrame(raf);
  $('playBtn').textContent = '▶'; $('playBtn').setAttribute('aria-label', 'Play through the years');
}
$('playBtn').onclick = () => playing ? stop() : play();

$('cmpBtn').onclick = () => {
  compare = !compare; $('cmpBtn').setAttribute('aria-pressed', String(compare));
  if (compare) { right = LAYERS[N - 1]; const near = LAYERS[Math.round(pos)]; left = near === right ? LAYERS[0] : near; }
  show();
};
$('selA').onchange = e => { left = LAYERS.find(l => l.id === e.target.value); show(); };
$('selB').onchange = e => { right = LAYERS.find(l => l.id === e.target.value); show(); };
$('lblBtn').onclick = () => {
  const on = !map.hasLayer(labels); on ? labels.addTo(map) : map.removeLayer(labels);
  $('lblBtn').setAttribute('aria-pressed', String(on));
};

/* swipe divider: clip the right-hand pane */
function clip() {
  const pane = map.getPane('aerialB');
  if (!compare) { pane.style.clip = ''; return; }
  const size = map.getSize(), nw = map.containerPointToLayerPoint([0, 0]), se = map.containerPointToLayerPoint(size);
  const x = map.containerPointToLayerPoint([size.x * split, 0]).x;
  pane.style.clip = `rect(${nw.y}px, ${se.x}px, ${se.y}px, ${x}px)`;
  $('handle').style.left = (split * 100) + '%';
}
map.on('move zoom zoomend resize', clip);
const H = $('handle');
H.addEventListener('pointerdown', e => { e.stopPropagation(); H.setPointerCapture(e.pointerId); });
H.addEventListener('pointermove', e => {
  if (!H.hasPointerCapture(e.pointerId)) return;
  const b = $('mapwrap').getBoundingClientRect();
  split = Math.min(.97, Math.max(.03, (e.clientX - b.left) / b.width)); clip();
});
H.addEventListener('keydown', e => {
  if (e.key === 'ArrowLeft') split = Math.max(.03, split - .04);
  if (e.key === 'ArrowRight') split = Math.min(.97, split + .04);
  clip();
});
L.DomEvent.disableClickPropagation(H);

/* ---------- stories and places ---------- */
const kindOf = s => s.kind === 'place' ? 'place' : s.kind === 'mystery' ? 'mystery' : 'memory';
const matches = s => !query || [s.title, s.text, s.place, s.name, s.year].join(' ').toLowerCase().includes(query);

function drawMarkers() {
  markers.forEach(m => map.removeLayer(m)); markers.clear();
  for (const s of items.filter(matches)) {
    const k = kindOf(s);
    const icon = L.divIcon({className:'', iconSize:[22,22], iconAnchor:[11,11],
      html:`<div class="pin ${k}${selId === s.id ? ' sel' : ''}">${k === 'mystery' ? '?' : ''}</div>`});
    const m = L.marker([s.lat, s.lng], {icon, title:s.title, keyboard:true}).addTo(map);
    m.on('click', () => { if (!adding) openStory(s.id); });
    markers.set(s.id, m);
  }
}
function renderList() {
  const l = items.filter(matches).sort((a, b) => (a.year || 0) - (b.year || 0));
  $('list').innerHTML = l.length ? l.map(s => {
    const k = kindOf(s);
    return `<li><button type="button" data-id="${esc(s.id)}"><span class="yr ${k}">${esc(s.year || '—')}</span><span><b>${esc(s.title)}</b><small>${esc(s.place || 'Warren County')}${k === 'place' ? ' · Place' : k === 'mystery' ? ' · Mystery' : ''}</small></span></button></li>`;
  }).join('') : '<li class="note">Nothing matches that search.</li>';
}
$('list').addEventListener('click', e => {
  const b = e.target.closest('button[data-id]'); if (!b) return;
  const s = items.find(x => String(x.id) === b.dataset.id); if (!s) return;
  map.setView([s.lat, s.lng], Math.max(map.getZoom(), 16));
  $('mapwrap').scrollIntoView({behavior:'smooth', block:'start'});
  openStory(s.id);
});
$('q').addEventListener('input', e => { query = e.target.value.trim().toLowerCase(); renderList(); drawMarkers(); });

const okPhoto = u => typeof u === 'string' && /^https:\/\/(github\.com\/user-attachments\/|user-images\.githubusercontent\.com\/|private-user-images\.githubusercontent\.com\/)/.test(u);
const okLink = u => typeof u === 'string' && /^https:\/\//.test(u);

function openStory(id) {
  const s = items.find(x => x.id === id); if (!s) return;
  selId = id; drawMarkers(); closeAdd();
  const k = kindOf(s);
  if (s.year && !compare) { stop(); glideTo(LAYERS.indexOf(layerFor(+s.year))); }
  const photos = (s.photos || []).filter(okPhoto);
  $('sheetIn').innerHTML = `<button class="x" type="button" data-close aria-label="Close">×</button>
    ${k === 'mystery' ? '<span class="tag">Mystery · can you help?</span>' : k === 'place' ? '<span class="tag" style="background:#f2d27a">Place</span>' : ''}
    <div class="meta">${esc(s.year || '')}${s.year ? ' · ' : ''}${esc(s.place || 'Warren County')}</div>
    <h3>${esc(s.title)}</h3>
    ${photos.length ? `<div class="photos">${photos.map(u => `<img src="${esc(u)}" alt="Photo shared with this story" loading="lazy">`).join('')}</div>` : ''}
    ${String(s.text || '').split(/\n{2,}/).map(p => `<p>${esc(p)}</p>`).join('')}
    <p class="note">${k === 'place' ? 'Place note' : 'Shared by ' + esc(s.name || 'a neighbor')}${s.approx ? ' · location approximate' : ''}
      ${okLink(s.source) ? ` · <a href="${esc(s.source)}" target="_blank" rel="noopener">Source</a>` : ''}
      ${okLink(s.url) ? ` · <a href="${esc(s.url)}" target="_blank" rel="noopener">Discussion</a>` : ''}</p>
    <button class="btn${k === 'mystery' ? ' pri' : ''}" type="button" data-here>${k === 'mystery' ? 'I know something about this' : 'Share a story from here'}</button>`;
  $('sheet').classList.add('open');
  $('sheetIn').querySelector('[data-close]').onclick = closeStory;
  $('sheetIn').querySelector('[data-here]').onclick = () => openAdd({lat:s.lat, lng:s.lng}, s.place, k === 'mystery' ? 'Re: ' + s.title : '');
}
function closeStory() { $('sheet').classList.remove('open'); selId = null; drawMarkers(); }

/* ---------- add a story (GitHub issue form) ---------- */
function setAdding(on) { adding = on; $('map').classList.toggle('adding', on); $('banner').hidden = !on; }
$('addBtn').onclick = () => { closeStory(); setAdding(true); $('mapwrap').scrollIntoView({behavior:'smooth', block:'start'}); };
$('cancelAdd').onclick = e => { e.stopPropagation(); setAdding(false); };
map.on('click', e => { if (adding) { setAdding(false); openAdd(e.latlng); } });
let addPin = null;
function openAdd(ll, place = '', title = '') {
  closeStory();
  const lat = (+ll.lat).toFixed(5), lng = (+ll.lng).toFixed(5);
  if (addPin) map.removeLayer(addPin);
  addPin = L.circleMarker([lat, lng], {radius:9, color:'#ff6a4d', weight:4, fillColor:'#fff', fillOpacity:1}).addTo(map);
  const p = new URLSearchParams({template:'story.yml', title:'[Story] ' + (title || ''), lat, lng});
  if (place) p.set('place', place);
  $('ghLink').href = `https://github.com/${REPO}/issues/new?${p}`;
  $('addWhere').textContent = `Pinned at ${lat}, ${lng}.`;
  $('addSheet').classList.add('open');
}
function closeAdd() { $('addSheet').classList.remove('open'); if (addPin) { map.removeLayer(addPin); addPin = null; } }
$('addClose').onclick = closeAdd;
addEventListener('keydown', e => { if (e.key === 'Escape') { closeStory(); closeAdd(); setAdding(false); } });

/* ---------- load data ---------- */
const load = url => fetch(url, {cache:'no-cache'}).then(r => r.ok ? r.json() : []).catch(() => []);
const valid = s => s && typeof s.title === 'string' && Number.isFinite(+s.lat) && Number.isFinite(+s.lng);
Promise.all([load('data/places.json'), load('data/stories.json')]).then(([places, stories]) => {
  items = [...places.map(p => ({...p, kind:'place', id:'p-' + p.id})), ...stories.map(s => ({...s, id:'s-' + s.id}))]
    .filter(valid).map(s => ({...s, lat:+s.lat, lng:+s.lng}));
  renderList(); drawMarkers();
});

pos = LAYERS.length - 1; left = LAYERS[0]; right = LAYERS[LAYERS.length - 1];
buildYears(); show();
})();
