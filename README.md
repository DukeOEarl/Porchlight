# Porchlight

An open map of family stories, photos and memories, pinned to the places where they happened. It covers **all of Kentucky** from 1900 to today.

Slide through real aerial photos of the county from the 1990s to today, compare any two years side by side, and read the stories neighbors have shared about each place.

## What's here (v0.1)

- **Historical maps, statewide:** 1900, 1920, 1940, 1955, 1970 and 1985, each showing the newest USGS topographic map in print by that year. They load live from Esri's public image service of the USGS Historical Topographic Map Collection (public-domain maps). `scripts/build_history.py` can instead build self-hosted tiles for an area (used for the Warren County pilot); statewide self-hosting needs ~20–30 GB of storage, e.g. Cloudflare R2.
- **Live map** on Kentucky's public-domain aerial imagery, loaded straight from the state's image services:
  - 1990s USGS black-and-white photos (exact year varies by area)
  - USDA NAIP: 2004, 2008, 2016
  - KyFromAbove: 2012–14, 2019–22, 2022–24 (3-inch)
- **Time slider:** drag it and the whole landscape cross-fades from one year's photos into the next. **Play** runs through every year on its own.
- **Compare two years** with a swipe divider.
- **Place pins** for a few landmarks, with sources (`data/places.json`). Their locations are approximate and should be checked.
- **Story submissions** through a GitHub issue form, with a reviewer approving each one before it appears.

## How stories work

1. A visitor taps **Add a story**, picks a spot on the map and continues to a GitHub issue form with the location filled in. They can attach photos there.
2. The issue arrives with the `story` label.
3. A reviewer reads it. To publish it, add the `approved` label. To take it down, remove the label.
4. The deploy workflow rebuilds the site and turns approved issues into `data/stories.json` (`scripts/build-stories.mjs`).

Visitors need a free GitHub account to submit for now. A plain web form with photo and video uploads is the next step (see `docs/ROADMAP.md`).

## One-time setup

1. **Settings → Pages → Build and deployment → Source: GitHub Actions.**
2. Create two labels: `story` and `approved`.
3. Push to `main`, or run **Actions → Build and deploy site → Run workflow**.

The site will be at `https://dukeoearl.github.io/Porchlight/`.

## Run it locally

Any static server works:

```sh
python3 -m http.server 8000
```

Then open http://localhost:8000.

## Older aerials

HistoricAerials.com has Warren County photos going back further, but its FAQ says redistribution isn't permitted without written authorization, and it offers no tile service. Ask them about a partnership before using any of it. The free route is USGS EarthExplorer and USDA aerial frames, which need georeferencing (see `docs/ROADMAP.md`).

## Data and credits

- Aerial imagery: KyFromAbove and USDA NAIP via the Kentucky Division of Geographic Information (`kyraster.ky.gov`), public domain.
- Background map and road names: USGS The National Map (public domain).
- Map library: Leaflet.
