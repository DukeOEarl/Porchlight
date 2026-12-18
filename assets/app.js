/* Porchlight · Warren County, KY
   A static page: Leaflet map on Kentucky's public aerial imagery,
   landmark pins from data/places.json and approved community stories
   from data/stories.json (built from GitHub issues at deploy time). */
(() => {
'use strict';

const REPO = 'DukeOEarl/Porchlight';
const KY = 'https://kyraster.ky.gov/arcgis/rest/services/ImageServices/';

/* Aerial layers, oldest first. `svc` is a Kentucky ArcGIS ImageServer. */
const LAYERS = [
  {id:'1990s', label:'1990s', sub:'USGS black-and-white photos (exact year varies by area)', svc:'Ky_DOQ_BW_PHASE1_1M', from:1990, to:1999},
  {id:'2004',  label:'2004',  sub:'USDA NAIP, 1-meter', svc:'Ky_NAIP_2004_1M', from:2000, to:2005},
  {id:'2008',  label:'2008',  sub:'USDA NAIP, 1-meter', svc:'Ky_NAIP_2008_1M', from:2006, to:2009},
  {id:'2012',  label:'2012–14', sub:'KyFromAbove Phase 1', svc:'Ky_KYAPED_Imagery_WGS84WM', from:2010, to:2014},
  {id:'2016',  label:'2016',  sub:'USDA NAIP', svc:'Ky_NAIP_2016_2FT', from:2015, to:2017},
  {id:'2020',  label:'2019–22', sub:'KyFromAbove Phase 2', svc:'Ky_KYAPED_Phase2_6IN_WGS84WM', from:2018, to:2021},
  {id:'2024',  label:'2022–24', sub:'KyFromAbove Phase 3, 3-inch', svc:'Ky_KYAPED_Phase3_3IN_WGS84WM', from:2022, to:9999}
];
const layerFor = year => LAYERS.find(l => year <= l.to) || LAYERS[0];

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

/* ---------- map ---------- */
const map = L.map('map', {
  center:[36.985,-86.44], zoom:13, minZoom:10, maxZoom:20, zoomControl:true,
  maxBounds:[[36.55,-86.95],[37.40,-85.90]], maxBoundsViscosity:.8
});
map.createPane('aerialA').style.zIndex = 200;
map.createPane('aerialB').style.zIndex = 210;
map.createPane('labels').style.zIndex = 420;
map.getPane('labels').style.pointerEvents = 'none';

L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager_nolabels/{z}/{x}/{y}{r}.png', {
  maxZoom:20, attribution:'© OpenStreetMap contributors © CARTO'
}).addTo(map);

/* An ArcGIS ImageServer drawn as 256px Web Mercator tiles via exportImage. */
const R = 20037508.342789244;
const KyImage = L.TileLayer.extend({
  getTileUrl(c) {
    const size = 2 * R / Math.pow(2, c.z), minx = -R + c.x * size, maxy = R - c.y * size;
    return `${KY}${this.options.svc}/ImageServer/exportImage?bbox=${minx},${maxy - size},${minx + size},${maxy}` +
      `&bboxSR=3857&imageSR=3857&size=256,256&format=jpgpng&transparent=true&f=image`;
  }
});
const tiles = {};
const aerial = (l, pane) => (tiles[l.id + pane] ||= new KyImage('', {
  svc:l.svc, pane, maxZoom:20, maxNativeZoom:20, keepBuffer:1,
  attribution:'Aerials: KyFromAbove / USDA NAIP, Kentucky Division of Geographic Information'
}));
const labels = L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager_only_labels/{z}/{x}/{y}{r}.png', {pane:'labels', maxZoom:20}).addTo(map);

/* ---------- state ---------- */
let cur = LAYERS[LAYERS.length - 1], left = LAYERS[0], right = cur;
let compare = false, split = .5, adding = false, query = '', selId = null;
let items = [];
const markers = new Map();

/* ---------- years ---------- */
$('chips').innerHTML = LAYERS.map(l => `<button type="button" role="radio" data-id="${l.id}">${esc(l.label)}</button>`).join('');
const opts = LAYERS.map(l => `<option value="${l.id}">${esc(l.label)}</option>`).join('');
$('selA').innerHTML = opts; $('selB').innerHTML = opts;

function show() {
  for (const k in tiles) if (map.hasLayer(tiles[k])) map.removeLayer(tiles[k]);
  if (compare) {
    aerial(left, 'aerialA').addTo(map); aerial(right, 'aerialB').addTo(map);
    $('bA').textContent = '◀ ' + left.label; $('bB').textContent = right.label + ' ▶';
    $('yLabel').textContent = `${left.label} vs ${right.label}`; $('ySub').textContent = 'Drag the divider to compare';
  } else {
    aerial(cur, 'aerialA').addTo(map);
    $('bA').textContent = 'Aerial · ' + cur.label;
    $('yLabel').textContent = cur.label; $('ySub').textContent = cur.sub;
  }
  $('bB').hidden = $('handle').hidden = !compare; $('cmpPick').hidden = !compare;
  $('selA').value = left.id; $('selB').value = right.id;
  for (const b of $('chips').children) b.setAttribute('aria-checked', String(!compare && b.dataset.id === cur.id));
  clip();
}
$('chips').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  cur = LAYERS.find(l => l.id === b.dataset.id);
  if (compare) { compare = false; $('cmpBtn').setAttribute('aria-pressed', 'false'); }
  show();
});
$('cmpBtn').onclick = () => {
  compare = !compare; $('cmpBtn').setAttribute('aria-pressed', String(compare));
  if (compare) { right = LAYERS[LAYERS.length - 1]; left = cur === right ? LAYERS[0] : cur; }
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
  if (s.year && !compare) { const l = layerFor(+s.year); if (l !== cur && +s.year >= 1990) { cur = l; show(); } }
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

show();
})();
