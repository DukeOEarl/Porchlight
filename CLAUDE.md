# Notes for Claude

- Static site, no build step: `index.html`, `assets/app.js`, `assets/style.css`, `data/*.json`. Leaflet 1.9.4 from cdnjs.
- Aerial layers are Kentucky ArcGIS ImageServers at `https://kyraster.ky.gov/arcgis/rest/services/ImageServices/<name>/ImageServer`, drawn as tiles through `exportImage` with a Web Mercator bbox (see `KyImage` in `app.js`). Layer list: `LAYERS` in `app.js`.
- Stories come from GitHub issues labeled `story` + `approved`. `scripts/build-stories.mjs` parses the issue-form headings, so field labels in `.github/ISSUE_TEMPLATE/story.yml` and `FIELDS` in the script must match.
- Deploy: `.github/workflows/deploy.yml` builds `_site/` and publishes to GitHub Pages on push and on story-issue changes.
- Every value from issues is untrusted: escape it in the page, and only show photo URLs from GitHub's attachment hosts.
- Place pins in `data/places.json` cite a source; keep facts tied to a source and mark guessed coordinates `"approx": true`.
- Style: deep green ground `#10231e`, coral accent `#ff6a4d`, Fraunces headings, Public Sans body.
