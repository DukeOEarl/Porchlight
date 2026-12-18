// Builds data/stories.json from GitHub issues labeled both "story" and "approved".
// Runs in GitHub Actions: node scripts/build-stories.mjs <output path>
// Env: GITHUB_TOKEN, GITHUB_REPOSITORY (owner/repo)
import { writeFileSync, mkdirSync } from 'node:fs';
import { dirname } from 'node:path';

const out = process.argv[2] || 'data/stories.json';
const repo = process.env.GITHUB_REPOSITORY;
const headers = { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' };
if (process.env.GITHUB_TOKEN) headers.Authorization = `Bearer ${process.env.GITHUB_TOKEN}`;

// Warren County with a generous margin; stories outside are skipped.
const BOUNDS = { s: 36.55, n: 37.40, w: -86.95, e: -85.90 };
const FIELDS = { 'Year': 'year', 'Place name': 'place', 'Latitude': 'lat', 'Longitude': 'lng', 'Kind': 'kind', 'The story': 'text', 'Photos': 'photos', 'Your name or initials': 'name' };
const PHOTO = /https:\/\/(?:github\.com\/user-attachments\/assets\/|user-images\.githubusercontent\.com\/|private-user-images\.githubusercontent\.com\/)[^\s)"'<>]+/g;

function parse(body = '') {
  const f = {};
  const parts = body.replace(/\r/g, '').split(/^### /m).slice(1);
  for (const p of parts) {
    const nl = p.indexOf('\n');
    const head = p.slice(0, nl).trim(), val = p.slice(nl + 1).trim();
    const key = FIELDS[head];
    if (key) f[key] = val === '_No response_' ? '' : val;
  }
  return f;
}

async function issues() {
  const all = [];
  for (let page = 1; page < 50; page++) {
    const r = await fetch(`https://api.github.com/repos/${repo}/issues?labels=story,approved&state=all&per_page=100&page=${page}`, { headers });
    if (!r.ok) throw new Error(`GitHub API ${r.status}: ${await r.text()}`);
    const batch = await r.json();
    all.push(...batch.filter(i => !i.pull_request));
    if (batch.length < 100) break;
  }
  return all;
}

const clip = (s, n) => String(s || '').trim().slice(0, n);
const stories = [];
for (const i of await issues()) {
  const f = parse(i.body);
  const lat = parseFloat(f.lat), lng = parseFloat(f.lng), year = parseInt(f.year, 10);
  if (!(lat >= BOUNDS.s && lat <= BOUNDS.n && lng >= BOUNDS.w && lng <= BOUNDS.e)) { console.warn(`#${i.number}: location missing or outside the county, skipped`); continue; }
  const photos = [...new Set(((f.photos || '') + '\n' + (f.text || '')).match(PHOTO) || [])].slice(0, 8);
  const text = (f.text || '').replace(/!\[[^\]]*\]\([^)]*\)/g, '').replace(/<img[^>]*>/gi, '').trim();
  stories.push({
    id: i.number,
    title: clip(i.title.replace(/^\[Story\]\s*/i, ''), 90) || 'Untitled story',
    year: year >= 1700 && year <= 2100 ? year : null,
    place: clip(f.place, 80),
    lat: +lat.toFixed(5), lng: +lng.toFixed(5),
    kind: /^mystery/i.test(f.kind || '') ? 'mystery' : 'memory',
    text: clip(text, 4000),
    name: clip(f.name, 60),
    photos,
    url: i.html_url
  });
}
mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, JSON.stringify(stories, null, 1) + '\n');
console.log(`Wrote ${stories.length} approved stories to ${out}`);
