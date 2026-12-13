"""
Panel effects — the KNOB "workflows", run in-process.

These used to be Conductor OSS workflows (fired by cron, each task an HTTP POST
back to this panel). They're now plain async functions that call the panel's
own update functions directly: same instruments, same values, same ticker
messages, same blink channels, same cadence. The original Conductor
definitions live in git history (workflows/definitions/, removed in the
no-conductor change).

Translation rules used:
  - sequential HTTP task  -> one awaited call, then a STEP_SECS pause
  - FORK_JOIN             -> asyncio.gather over the branches
  - DO_WHILE              -> a for-loop (Conductor iterations count from 1)

STEP_SECS stands in for the per-task latency Conductor naturally added; it's
what makes the gauge sweeps visibly sweep. Tune with EFFECT_STEP_SECS.
"""
import asyncio
import os
import time
from dataclasses import dataclass
from typing import Awaitable, Callable

import httpx

STEP_SECS     = float(os.getenv("EFFECT_STEP_SECS", "0.25"))
RADIO_API_URL = os.getenv("RADIO_API_URL", "http://localhost:8081")
ICECAST_URL   = os.getenv("ICECAST_URL", "http://localhost:8000/status-json.xsl")
# knob-ha-watchdog used to ask noisebridge-status (:8099 /health/ha), which just
# fetched {HA_URL}/manifest.json. We do that check here directly.
HA_URL        = os.getenv("HA_URL", "http://homeassistant.local:8123")


class Panel:
    """What an effect can do to the panel. Wired up by main.py."""
    update: Callable[[str, str, dict], Awaitable]   # (kind, id, body)
    ticker: Callable[[str, str], Awaitable]         # (message, source)
    blink:  Callable[[int, str], Awaitable]         # (channel, color)


panel = Panel()


async def step():
    await asyncio.sleep(STEP_SECS)


def _meta(label, section):
    return {"label": label, "section": section}


async def lamp(id, label, section, color, state="on"):
    await panel.update("lamp", id, {"_meta": _meta(label, section), "color": color, "state": state})

async def gauge(id, label, section, value):
    await panel.update("gauge", id, {"_meta": _meta(label, section), "value": value})

async def blink_seq(*pairs):
    """A fork branch of consecutive blink tasks."""
    for ch, color in pairs:
        await panel.blink(ch, color)
        await step()

async def fork(*coros):
    await asyncio.gather(*coros)
    await step()


# Shared instrument shorthands
def tx(letter, color):
    names = {"alpha": "TX Alpha", "bravo": "TX Bravo", "charlie": "TX Charlie", "delta": "TX Delta"}
    return lamp(f"tx-{letter}", names[letter], "TRANSMITTERS", color)

def snr(v):       return gauge("snr-meter", "SNR", "RF MONITORING", v)
def mod_idx(v):   return gauge("modulation-idx", "Modulation Index", "RF MONITORING", v)
def freq(v):      return gauge("freq-scanner", "Frequency Scanner", "RF MONITORING", v)
def route_autodj(c): return lamp("route-autodj", "AUTODJ", "STREAM", c)
def route_node(n, c): return lamp(f"route-node-{n}", f"Node {n.upper()}", "AUDIO ROUTING", c)
def route_output(c):  return lamp("route-output", "Output", "AUDIO ROUTING", c)


# ---------------------------------------------------------------------------
# The effects (one per former Conductor workflow)
# ---------------------------------------------------------------------------

async def stream_pulse():
    """Poll Icecast, blink stream LED."""
    async with httpx.AsyncClient() as c:
        await c.get(ICECAST_URL, timeout=5.0)
    await step()
    await panel.blink(0, "blue")


async def radio_sync():
    """Poll radio API, blink radio LED."""
    async with httpx.AsyncClient() as c:
        await c.get(f"{RADIO_API_URL}/api/now-playing", timeout=5.0)
    await step()
    await panel.blink(1, "green")


async def signal_route():
    """Simulated audio signal routing through node chain."""
    await route_autodj("green"); await step()
    await fork(route_node("a", "blue"), route_node("b", "blue"))
    await route_output("green"); await step()
    await fork(blink_seq((16, "amber")), blink_seq((17, "blue")),
               blink_seq((18, "blue")), blink_seq((19, "green")))
    await mod_idx(73)


async def freq_scan():
    """Simulated RF frequency scan — gauge sweep."""
    await lamp("freq-scan-active", "Freq Scan", "RF MONITORING", "amber", "on"); await step()
    for i in range(1, 21):                       # iteration 1..20
        await freq(i * 5); await step()
        await panel.blink(4, "amber"); await step()
    await freq(100); await step()
    await lamp("freq-scan-active", "Freq Scan", "RF MONITORING", "amber", "off"); await step()
    await panel.ticker("📡  RF SCAN COMPLETE — 88–108 MHz nominal", "RF")


async def carrier_check():
    """Check all transmitters, update SNR gauge."""
    await panel.ticker("🔬  CARRIER CHECK INITIATED", "RF"); await step()
    await fork(
        tx("alpha", "green"), tx("bravo", "green"),
        tx("charlie", "blue"), tx("delta", "blue"),
        snr(87),
        blink_seq((8, "green"), (9, "green"), (10, "blue"), (11, "blue")),
    )
    await panel.ticker("✅  CARRIER LOCKED — all transmitters nominal", "RF")


async def ha_watchdog():
    """Check HA health, set the HA lamp + ticker."""
    try:
        async with httpx.AsyncClient() as c:
            r = await c.get(f"{HA_URL}/manifest.json", timeout=5.0)
        up = r.status_code == 200
    except Exception:
        up = False
    color   = "green" if up else "red"
    message = "Home Assistant up" if up else "Home Assistant DOWN"
    await step()
    await lamp("ha-status", "HA Status", "NB INFRA", color); await step()
    await panel.ticker(f"HA: {message}", "HA")


async def modulation():
    """Modulation index sweep and analysis."""
    await panel.ticker("📊  MODULATION ANALYSIS STARTED", "RF"); await step()
    for i in range(1, 31):                       # iteration 1..30
        await mod_idx(i * 3 + 10); await step()
    await mod_idx(78); await step()
    await panel.ticker("📊  MODULATION NOMINAL — 78% index", "RF")


async def storm():
    """Full-panel chaos burst — all channels fire, then recover."""
    await fork(
        freq(95), snr(42), mod_idx(99),
        tx("alpha", "red"), tx("bravo", "red"), tx("charlie", "amber"), tx("delta", "amber"),
        route_autodj("red"), route_node("a", "red"), route_node("b", "red"), route_output("red"),
        blink_seq((20, "red"), (21, "red"), (22, "amber"), (23, "amber"),
                  (28, "blue"), (29, "blue"), (30, "red"), (31, "amber")),
    )
    await panel.ticker("⚡  SIGNAL ANOMALY DETECTED — SYSTEMS RECOVERING", "ALERT"); await step()
    await fork(
        tx("alpha", "green"), tx("bravo", "green"), tx("charlie", "blue"), tx("delta", "blue"),
        route_autodj("green"), route_output("green"),
        snr(85), mod_idx(75),
    )
    await panel.ticker("✅  SYSTEMS NOMINAL — BROADCAST RESTORED", "ALERT")


async def ebs_check():
    """EBS weekly test sequence — knife, coil, all clear. (Not scheduled; manual.)"""
    relay = _meta("EBS Relay", "AUDIO ROUTING")
    coil  = _meta("EBS Coil", "AUDIO ROUTING")
    await panel.ticker("🚨  EBS TEST SEQUENCE INITIATED", "EBS"); await step()
    await panel.update("knife", "ebs-relay", {"_meta": dict(relay), "position": "closed"}); await step()
    await panel.update("coil", "ebs-coil", {"_meta": dict(coil), "state": "on"}); await step()
    await fork(
        lamp("ebs-alert-r", "EBS Alert", "TRANSMITTERS", "red", "on"),
        lamp("ebs-alert-a", "EBS Alert", "TRANSMITTERS", "amber", "on"),
        blink_seq((24, "red")), blink_seq((25, "red")), blink_seq((26, "amber")),
    )
    await panel.update("coil", "ebs-coil", {"_meta": dict(coil), "state": "off"}); await step()
    await panel.update("knife", "ebs-relay", {"_meta": dict(relay), "position": "open"}); await step()
    await lamp("ebs-alert-r", "EBS Alert", "TRANSMITTERS", "red", "off"); await step()
    await lamp("ebs-alert-a", "EBS Alert", "TRANSMITTERS", "amber", "off"); await step()
    await panel.ticker("✅  EBS TEST COMPLETE — ALL CLEAR — BROADCAST NOMINAL", "EBS")


# ---------------------------------------------------------------------------
# Registry + scheduler
# ---------------------------------------------------------------------------

@dataclass
class Effect:
    name: str
    fn: Callable[[], Awaitable]
    every_min: int | None          # cron "*/N"; None = manual only
    paused: bool = False
    running: bool = False
    last_run: float = 0.0
    last_error: str | None = None


# Names keep the old workflow names so anything that referred to them
# (an instrument's conductor_ref, docs, muscle memory) still lines up.
EFFECTS: dict[str, Effect] = {e.name: e for e in [
    Effect("knob-stream-pulse",  stream_pulse,  1),
    Effect("knob-radio-sync",    radio_sync,    1),
    Effect("knob-signal-route",  signal_route,  2),
    Effect("knob-freq-scan",     freq_scan,     3),
    Effect("knob-carrier-check", carrier_check, 5),
    Effect("knob-ha-watchdog",   ha_watchdog,   5),
    Effect("knob-modulation",    modulation,    7),
    Effect("knob-storm",         storm,         10),
    Effect("knob-ebs-check",     ebs_check,     None),
]}


def get(name: str) -> Effect | None:
    return EFFECTS.get(name) or EFFECTS.get(f"knob-{name}")


async def _run(e: Effect):
    if e.running:                 # never overlap a still-running instance
        return
    e.running = True
    e.last_run = time.time()
    try:
        await e.fn()
        e.last_error = None
    except Exception as ex:       # an effect failing must never take down the panel
        e.last_error = f"{type(ex).__name__}: {ex}"
    finally:
        e.running = False


def trigger(name: str) -> bool:
    """Fire an effect now (ignores pause, like a manual Conductor start)."""
    e = get(name)
    if not e:
        return False
    asyncio.create_task(_run(e))
    return True


async def scheduler():
    """Cron-equivalent: at the top of each minute, fire every effect whose
    interval divides the minute (same as `*/N * * * *`)."""
    while True:
        now = time.time()
        await asyncio.sleep(60 - (now % 60) + 0.05)
        minute = time.localtime().tm_min
        for e in EFFECTS.values():
            if e.every_min and not e.paused and minute % e.every_min == 0:
                asyncio.create_task(_run(e))


def status() -> list[dict]:
    return [{
        "name": e.name, "every_min": e.every_min, "paused": e.paused,
        "running": e.running, "last_run": e.last_run, "last_error": e.last_error,
    } for e in EFFECTS.values()]
