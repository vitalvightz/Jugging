# UNLXCK Content OS (`unlxck-content`)

Lightweight content production, automated slide/Reel-cover renderer, SQLite review queue, and authenticated mobile-friendly dashboard for UNLXCK's approved **Corner Telemetry × Fight IQ** Instagram strategy.

Like `outreach/` and `sourcing/`, `content/` runs as an isolated Docker Compose project (`unlxck-content`) with **zero third-party Python pip dependencies** (pure Python 3.11+ standard library + headless Chromium) and shares nothing with `unlxck-backend`, `unlxck-outreach`, `unlxck-sourcing`, or `unlxck-instagram`.

## Approved Visual & Content System

- **Core Aesthetic:** Obsidian Studio (`#050506` / `#090A0C`), Carbon Panel (`#14161A`), Crimson Signal (`#E0354F`), Amber Flag (`#E5A93C`), Chalk White (`#F5F6F8`), Steel Muted (`#8A909E`).
- **Bundled Typography (`content/assets/fonts/`):** Local `.woff2` Industrial DIN (`UNLXCK DIN`), `UNLXCK Mono` (`JetBrains Mono`), and `UNLXCK Sans` (`Inter`) — zero external CDN calls at render or dashboard load time.
- **4 Parameterized Templates (`content/templates.py`):**
  - **T1 (`hud-photo-minimal`):** Full-bleed combat photography + 1px tactical HUD corner brackets + DIN headline + single telemetry bar.
  - **T2 (`fight-iq-lab` / `ab-poll-lab`):** Native `UNLXCK / IQ` 5-segment progress & 3-option dark-lab cards + A/B Corner Debate cards.
  - **T3 (`tactical-diagram` / `phase-curve`):** Segmented DIN tick-meters and `GPP → SPP → TAPER` volume/sharpness curves.
  - **T4 (`ui-natural`):** Matte `White UNLXCK Graffiti` backdrop (`content/assets/media/white_graffiti.webp`) + physically accurate 3D slender titanium black iPhone (`9:19` silhouette) showcasing real UNLXCK Coach Workspace & fighter UI screenshots (`web/public/brand/`).
- **Outputs per post (`data/packages/<content_id>/`):**
  - `slide_01.png` … `slide_0N.png` (`1080×1350` 4:5 feed/carousel PNGs)
  - `reel_cover.png` (`1080×1920` 9:16 Reel cover with 4:5 grid-safe center framing, for `reel` posts)
  - `caption.txt` (verbatim caption; Story polls are never appended automatically)
  - `script.txt` (Reel beat sheet / script, when present)
  - `poll.txt` (optional Story poll question & options, when present)
  - `reel.mp4` (raw attached Reel copied byte-for-byte and verified via SHA-256)
  - `manifest.json`

## Architecture & Files

| File | Purpose |
| --- | --- |
| `run.py` | CLI runner (`init`, `status`, `render`, `import-bank`, `report`, `hash-password`, `health`, `serve`) |
| `db.py` | SQLite operational source of truth (`content.db`), audit log, `NULL`-safe 24h/72h insights, CSV import/export, weekly Markdown report |
| `templates.py` | Self-contained `1080×1350` and `1080×1920` HTML/CSS template builder |
| `renderer.py` | Headless Chromium PNG renderer, PNG `IHDR` dimension check, raw video SHA-256 guard, and `.zip` bundler |
| `auth.py` | PBKDF2-SHA256 password verification, HMAC-signed 14-day `HttpOnly` session cookies, CSRF token derivation, per-IP login rate limit |
| `server.py` | Dependency-free `ThreadingHTTPServer` with HTTP `Range` (`206 Partial Content`) video streaming for iOS/Android playback |
| `ui.html` | Self-contained mobile-first web dashboard (4:5 Instagram grid, touch-swipe carousels, Reel video player, inline slide editor + live regeneration, approve/reject, ZIP download, 24h/72h metrics) |
| `bank/approved_18_posts.json` | Canonical 18-post (6-week @ 3x/week) commercial + combat starter bank |
| `Dockerfile`, `compose.yaml`, `.env.example` | Hardened standalone VPS container configuration (`read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`) |

## VPS Deployment Guide

### 1. Build the image (from repository root)

```bash
docker build -f content/Dockerfile \
  --build-arg UID=$(id -u) \
  --build-arg GID=$(id -g) \
  -t unlxck-content:1.0 .
```

### 2. Set up the deploy directory (`~/unlxck-content`)

```bash
mkdir -p ~/unlxck-content/data
cp content/compose.yaml ~/unlxck-content/compose.yaml
cp content/.env.example ~/unlxck-content/.env
```

Generate a PBKDF2 password hash and a persistent session secret:

```bash
docker run --rm -i unlxck-content:1.0 hash-password --password 'YOUR-STRONG-PASSWORD'
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Edit `~/unlxck-content/.env` and set:
- `CONTENT_DASHBOARD_PASSWORD_HASH=<pbkdf2_sha256$...>`
- `CONTENT_SESSION_SECRET=<64-char-hex>`
- `DEPLOY_UID=$(id -u)` and `DEPLOY_GID=$(id -g)`

*(Note: in `.env` files parsed by Docker Compose, if putting `CONTENT_DASHBOARD_PASSWORD_HASH` inside `compose.yaml` directly, escape `$` as `$$`; inside `env_file: .env`, literal `$` values are passed straight into the container without expansion.)*

### 3. Start & seed the 18-post bank

```bash
cd ~/unlxck-content
docker compose up -d
docker compose exec dashboard python -m content.run render --all
docker compose ps
```

### 4. Accessing the Private Dashboard from Phone or Laptop

By default, `compose.yaml` binds to VPS loopback (`127.0.0.1:8090:8090`) so nothing is exposed publicly unless you choose:

- **Option A — Tailscale (Recommended for zero public surface on phone & laptop):**
  Reach `http://<vps-tailscale-ip>:8090` over your tailnet (or run `tailscale serve https / http://127.0.0.1:8090` on the VPS for automatic HTTPS).
- **Option B — Subdomain via Caddy (e.g. `content.unlxck.com`):**
  Point a DNS A record (`content.unlxck.com`) to the VPS and add a separate site block in your host proxy forwarding to `127.0.0.1:8090` with `CONTENT_COOKIE_SECURE=1` in `.env` (do not modify `unlxck-backend`'s API `Caddyfile` unless intentionally sharing that proxy instance).
- **Option C — SSH Tunnel from Laptop:**
  `ssh -L 8090:127.0.0.1:8090 unlxck-deploy@<vps>` and open `http://127.0.0.1:8090`.

## Ongoing Weekly Workflow (3 Posts / Week · ~30 Min)

1. **Open Dashboard on Phone/Laptop:** Tap **Review** filter on the 4:5 `@unlxckperformance` grid to preview upcoming Monday (Fight IQ / Corner Debate), Wednesday (Camp Architecture / Coach Scale Carousel), and Friday (Product Walkthrough Reel / Natural Proof) posts.
2. **Edit & Regenerate (if needed):** Switch to **Edit & Regenerate**, tweak any headline, kicker, option, bar, UI screenshot, or caption, and tap **Save & Regenerate PNGs ↻** (~2s render).
3. **Attach Raw Reel Video (for Reels):** Tap **+ Attach Reel .mp4** to upload your screen recording or gym clip. Raw video bytes are preserved verbatim and verified via SHA-256.
4. **Approve & Publish Manually:** Tap **Approve ✓**, tap **Copy Caption** and **⬇ Download ZIP** (or save the `1080×1350` PNGs / `1080×1920` Reel cover), and post manually on Instagram (including native **Trial Reels**).
5. **Log 24h & 72h Performance:** Open **Publish & Metrics**, tap **Mark as Published ✓**, and enter 24h / 72h reach, views, follows, shares, saves, plus coach profile visits, coach DMs, and booked demos. Blank fields remain `NULL` (never coerced to `0`). Export `Report .md` or `Insights .csv` weekly.

## Maintenance & Backups

- **SQLite Backup:** Back up `~/unlxck-content/data/content.db` off-host weekly:
  ```bash
  sqlite3 ~/unlxck-content/data/content.db ".backup '/path/to/backups/content-$(date +%F).db'"
  ```
- **Importing Legacy `unlxck-content` Banks or CSVs:**
  ```bash
  docker compose exec dashboard python -m content.run import-bank /data/legacy_bank.json
  ```
- **Local Verification Tests:**
  ```bash
  pytest tests/test_content_system.py -q
  ```
