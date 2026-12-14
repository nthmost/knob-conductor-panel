# knob-conductor-panel

A real-time radio station monitoring panel built on FastAPI. Designed for display on a dedicated screen at the station — no mouse or keyboard required.

Originally built for **KNOB 87.9 FM** at [Noisebridge](https://www.noisebridge.net/), San Francisco's hackerspace.

Live at **knob.nthmost.net**

![Blade Runner theme](docs/screenshot.png)

## What it does

- **Noisebridge open/closed** — prominent header widget showing whether the space is open or closed, with duration, powered by [noisebell](https://noisebell.extremist.software/status)
- **Now Playing** — live track info, artist, progress bar, source badge (AutoDJ / Pandora's Box / Noisefloor / Live DJ), in-browser stream playback with auto-reconnect
- **Live DJ detection** — pulsing red badge when a DJ connects via Icecast/Shoutcast
- **Genre Mode** — green pulsing badge in now-playing card, program bar shows active genre, lamp indicator in STREAM section; controllable from `/control` panel
- **Listener LEDs** — channels 0-7 on rack A glow green, one LED per active listener
- **Activity monitor** — scrolling log of track changes, DJ events, space open/closed, infrastructure alerts, and panel effect events
- **Cover Art** — album art for the playing track (embedded picture, or a cover image in its folder), first box in the instruments row; shows NO ART when there is none
- **Entropy scope** — Lissajous oscilloscope reflecting composite system activity (CPU, memory, event velocity, listeners, DJ status)
- **Site health heartbeats** — three-tier monitoring of noisebridge.net and noisebridge.eu (UP / IMPACTED / DOWN) with ECG-style waveforms
- **WiFi signal monitor** — signal quality bars from `/proc/net/wireless`
- **Network blinken** — LEDs 8-15 (rx, blue) and 16-31 (tx, amber) driven by real network traffic
- **Instrument panel** — gauges, lamps, knife switches, tesla coils, and blinken-lights driven by the panel effects
- **Panel effects** — radio-themed sequences (RF scanning, carrier checks, signal routing, storms) that keep the panel looking alive, run in-process on a cron-like schedule (`panel/effects.py`)
- **LLM-discoverable** — HTML comments, meta tags, and `/api` discovery endpoint guide LLMs to the radio API spec

## Architecture

```
Icecast / Liquidsoap
       |
       v
  radio HTTP API  -->  FastAPI panel (port 8082)  -->  Browser (SSE)
                              |
                        SQLite (WAL)
                              |
                  effects.py (in-process scheduler)
```

### Backend pollers

| Poller | Interval | Data source | Drives |
|--------|----------|-------------|--------|
| `radio_poller` | 3s | Radio API `/api/now-playing` | Now Playing card, track history, activity log |
| `dj_watcher` | 5s | radio-api `/api/now-playing` (`dj_connected`) | DJ badge, route lamps |
| `icecast_poller` | 30s | Icecast `/status-json.xsl` | Stream uptime counter |
| `listener_blinken_poller` | 100ms | `_radio_now` cache | Green LEDs 0-7 (1 per listener) |
| `site_health_poller` | 60s | HTTP GET to monitored sites | Heartbeat cards, activity log |
| `wifi_poller` | 10s | `/proc/net/wireless` | Signal bars card |
| `net_blinken_poller` | 2s | `/proc/net/dev` | Network LEDs (8-15 rx, 16-31 tx) |
| `entropy_poller` | 2s | Composite calculation | Lissajous scope |
| `noisebell_poller` | 30s | noisebell.extremist.software/status | Open/closed widget, activity log |

### Blinken LED layout

| Rack | Channels | Purpose | Color |
|------|----------|---------|-------|
| A (LISTENERS // NODE CLUSTER) | 0-7 | Active listeners (steady) | Green |
| A (LISTENERS // NODE CLUSTER) | 8-15 | Network RX traffic | Blue |
| B (SECTOR B // RELAY NET) | 16-31 | Network TX traffic | Amber |

### Heartbeat states

| State | HTTP Status | Waveform | Color | Label | Activity log |
|-------|-------------|----------|-------|-------|-------------|
| UP | 2xx/3xx | Full ECG pulse | Green | `142ms` | "is back UP (142ms)" |
| IMPACTED | 4xx | Low weak pulse | Yellow | `IMPACTED (429)` | "IMPACTED (429)" |
| DOWN | 5xx/timeout | Flatline | Red | `DOWN` | "is DOWN (503)" or "is DOWN (timeout)" |

## Requirements

- Python 3.11+
- Icecast 2.x streaming server
- A radio HTTP API that returns now-playing JSON (see [API contract](#radio-api-contract))
- Linux host (pollers read `/proc/net/dev` and `/proc/net/wireless`)

## Setup

### 1. Install the panel

```bash
git clone https://github.com/nthmost/knob-conductor-panel
cd knob-conductor-panel

python3 -m venv panel-env
source panel-env/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env with your URLs
```

### 2. Run the panel

```bash
cd panel
uvicorn main:app --host 0.0.0.0 --port 8082
```

Or run as a systemd service — see [docs/systemd.md](docs/systemd.md).

### 3. Effects

Nothing to set up: the panel's effects (see [Panel effects](#panel-effects)) start with the
app and fire on their own schedule. `GET /api/effects` shows their state.

### 4. Expose publicly (optional)

See [docs/apache-proxy.md](docs/apache-proxy.md) to proxy through Apache with Let's Encrypt TLS.

### 5. Continuous deployment (optional)

`deploy.sh` runs via cron every minute on the host (expects the clone at `/home/nthmost/projects/git/knob-conductor-panel` with its venv at `venv/` inside it; override with `VENV=`) — pulls `origin/main`, restarts the service if there are new commits, and reinstalls deps if `requirements.txt` changed.

## Configuration

All config is via environment variables (or `.env` file):

| Variable | Default | Description |
|----------|---------|-------------|
| `HA_URL` | `http://homeassistant.local:8123` | Home Assistant checked by `knob-ha-watchdog` (no auth; GETs `/manifest.json`) |
| `EFFECT_STEP_SECS` | `0.25` | Pause between effect steps (paces gauge sweeps) |
| `PANEL_DB` | `/home/nthmost/panel/panel.db` | SQLite database path |
| `RADIO_API_URL` | `http://localhost:8081` | Radio control API (empty string disables radio features) |
| `ICECAST_URL` | `http://localhost:8000/status-json.xsl` | Icecast status endpoint |
| `ICECAST_STREAM_URL` | `http://localhost:8000/stream.ogg` | Icecast stream (proxied at `/stream`) |
| `WIFI_INTERFACE` | `wlo1` | Network interface for WiFi signal monitoring |

## Adapting for your station

### Radio API contract

The panel expects `GET $RADIO_API_URL/api/now-playing` to return:

```json
{
  "artist": "Daft Punk",
  "title": "Harder, Better, Faster, Stronger",
  "remaining": 183,
  "source": "AutoDJ",
  "listeners": 3,
  "next_source": "AutoDJ",
  "next_hour_fmt": "5pm",
  "genre_override": null
}
```

When `genre_override` is set (e.g. `{"genre": "Dubstep", "subgenre": "Deep"}`), the now-playing card shows a green GENRE MODE badge and the program bar displays the genre.

### Live DJ detection

Live-DJ state comes from radio-api's `/api/now-playing` (`dj_connected`, `dj_client_ip`), which liquidsoap keeps current by pushing harbor connect/disconnect events. The panel never talks to liquidsoap's telnet port.

If you don't use Liquidsoap, remove the `dj_watcher()` call from `lifespan()` — everything else will still work.

### Theming

The panel ships with two themes:

- **Blade Runner** — dark cyan on near-black, beveled cards, scan-line overlays, neon flicker LEDs, fast 120ms blink decay
- **Steampunk** — brass on dark wood, rounded cards with rivet details, soft circular LEDs, slow 380ms blink decay

Themes are CSS custom-property files in `panel/static/themes/`. Add your own by following the same variable structure. To lock to a single theme, set `data-theme` on `<html>` and remove the switcher buttons.

### Panel effects

`panel/effects.py` holds the effects that keep the panel alive. Each is a short async
function that updates instruments directly, scheduled like cron (`*/N` minutes, aligned to
the clock). They were Conductor OSS workflows until the 2026-12 beyla rebuild; the port is
1:1 (same instruments, values, ticker messages, blink channels and cadence). The old
Conductor definitions are in git history under `workflows/definitions/`.

| Effect | Every | What it does |
|---|---|---|
| `knob-stream-pulse` | 1 min | GET Icecast status, blink LED 0 |
| `knob-radio-sync` | 1 min | GET radio API now-playing, blink LED 1 |
| `knob-signal-route` | 2 min | AUTODJ → Node A/B → Output lamps, blinks 16–19, modulation 73 |
| `knob-freq-scan` | 3 min | Freq Scan lamp, frequency gauge sweep 5→100 (blink 4 each step), ticker |
| `knob-carrier-check` | 5 min | TX α/β/γ/δ lamps + SNR 87 + blinks 8–11 in parallel, tickers |
| `knob-ha-watchdog` | 5 min | HA liveness → HA Status lamp green/red + ticker |
| `knob-modulation` | 7 min | Modulation index sweep 13→100, settle at 78, tickers |
| `knob-storm` | 10 min | Everything red/amber at once, then recover to nominal |
| `knob-ebs-check` | manual | EBS relay closes, coil fires, alert lamps, all clear |

Control: `POST /api/effects/{name}` fires one now; `…/pause` and `…/resume` toggle its
schedule (the `knob-` prefix is optional). An instrument whose `conductor_ref` column names
an effect is bound to it: that switch/knife pauses/resumes it and `/api/action/trigger/{id}`
fires it. (The column keeps its old name so existing `panel.db` files still work.)

## Performance & kiosk tuning

The panel is deliberately animation-heavy: a full-window background effect
(rain/gears), a Lissajous entropy scope with a phosphor trail, per-instrument
Tesla-coil lightning, and an arc-storm overlay. Each is an HTML canvas redrawn
on its own `requestAnimationFrame` loop. On a desktop GPU this is free; on a
**low-power / fanless kiosk host** (e.g. an Intel N100 mini-PC driving an HDMI
wall display) it can peg the CPU, because Firefox paints Canvas2D in **software
(Skia) on the CPU by default on Linux** — the GPU compositor never touches the
per-frame drawing.

Two in-page knobs keep that in check (both default to the low-power choice):

| URL param | Default | Effect |
|---|---|---|
| `?fps=NN` | `12` | Frame cap for **all** decorative loops, applied via the shared `rafDeco()` throttle. Raise (e.g. `?fps=30`) on a machine with headroom. |
| `?bg=anim` | *(static)* | The full-window background canvas is the most expensive (it repaints the whole screen every frame), so it's drawn **once as a static backdrop** by default. `?bg=anim` restores the animation. |

All decorative loops route through `rafDeco()` (in `panel/templates/index.html`)
rather than calling `requestAnimationFrame` directly — add new ones the same way
so they inherit the cap.

### Getting Canvas2D onto the GPU

To move canvas drawing off the CPU, set these in the kiosk browser's Firefox
profile `user.js` (then restart the browser):

```js
user_pref("layout.frame_rate", 30);                 // Firefox-wide fps cap
user_pref("gfx.canvas.accelerated", true);
user_pref("gfx.canvas.accelerated.force-enabled", true);  // bypass the blocklist
user_pref("gfx.webrender.all", true);
user_pref("webgl.force-enabled", true);
```

Caveat for single-chip hosts: on an SoC where the CPU and iGPU share one power/
thermal budget (like the N100), GPU-accelerating the canvas shifts *which block*
does the work but keeps the heat in the same package — the thermal win is modest.
On those hosts, reducing the work (`?fps`, `?bg`) matters more than moving it.

## API endpoints

### Read

| Endpoint | Description |
|----------|-------------|
| `GET /` | Dashboard |
| `GET /control` | Admin control panel |
| `GET /events` | SSE stream (all real-time updates) |
| `GET /api/radio` | Now-playing + DJ status + stream start time |
| `GET /api/radio/history` | Last 50 tracks |
| `GET /api/cover/{cover_key}` | Cover art for a recent track (JPEG, ≤400 px; `cover_key` is in `/api/radio`). Embedded picture (ID3/FLAC/MP4/Ogg) via mutagen, else `cover`/`folder`/`front`/`album`.jpg/png in the track's folder; 404 if none. The panel needs read access to the music files. |
| `GET /api/state` | All instruments + ticker log |
| `GET /api/sysmetrics` | CPU %, memory %, event velocity |
| `GET /api/entropy` | Current entropy value (0-1) |
| `GET /api/noisebridge` | Noisebridge open/closed status (from noisebell) |
| `GET /api` | API discovery endpoint (for LLMs and developers) |
| `GET /stream` | Icecast stream proxy (avoids mixed-content) |

### Write (instrument state)

| Endpoint | Body |
|----------|------|
| `POST /api/lamp/{id}` | `{"state": "on\|off", "color": "green\|red\|amber\|blue"}` |
| `POST /api/gauge/{id}` | `{"value": 0-100}` |
| `POST /api/knob/{id}` | `{"value": 0-100}` |
| `POST /api/switch/{id}` | `{"position": "up\|down"}` |
| `POST /api/knife/{id}` | `{"position": "open\|closed"}` |
| `POST /api/coil/{id}` | `{"state": "on\|off"}` |
| `POST /api/heartbeat/{id}` | `{"response_ms": float, "status_code": int}` |
| `POST /api/signal/{id}` | `{"quality": 0-100, "dbm": int}` |
| `POST /api/blink/{channel}` | `{"color": "blue\|green\|amber\|red"}` |
| `POST /api/ticker` | `{"message": "...", "source": "..."}` |

All instrument endpoints accept an optional `_meta` object: `{"label": "...", "section": "..."}` which controls how the widget is labelled and grouped in the UI. Instruments are auto-registered on first POST.

### Admin

| Endpoint | Description |
|----------|-------------|
| `POST /api/storm` | Fire the knob-storm effect |
| `GET /api/effects` | Effect schedule + last run/error |
| `POST /api/effects/{name}` | Fire an effect now |
| `POST /api/effects/{name}/pause` · `/resume` | Pause/resume an effect's schedule |
| `POST /api/reset` | Clear all state and ticker |
| `DELETE /api/instrument/{id}` | Remove an instrument |

## Project structure

```
knob-conductor-panel/
  panel/
    main.py                       # FastAPI app + background pollers
    effects.py                    # Panel effects + their schedule
    templates/
      index.html                  # Main dashboard (SSE, canvas rendering)
      control.html                # Admin control panel
    static/
      base.css                    # Layout (no colors — all CSS variables)
      themes/
        bladerunner.css           # Cyan neon theme
        steampunk.css             # Brass/wood theme
  components/
    nowplaying-card.html          # Reusable now-playing component
  docs/
    systemd.md                    # Service setup
    apache-proxy.md               # HTTPS proxy config
  deploy.sh                       # Auto-deploy (cron, git pull, restart)
  requirements.txt                # Python deps (fastapi, uvicorn, httpx)
  .env.example                    # Config template
```

## Deployment

Deployed on **beyla** (10.100.0.2, RNA Lounge at Noisebridge) as `knob-panel.service` on port 8082. Reverse-proxied via Apache at `knob.nthmost.net`.

Continuous deployment: `deploy.sh` runs every minute via cron, pulls from `origin/main`, and restarts the service on changes.

## License

MIT
