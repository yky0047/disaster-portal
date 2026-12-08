"""Made-up disaster areas and drone flights for demonstrations.

Every uploaded video becomes a drone flying over its own, different spot near
DIT University, Dehradun. Around that spot we draw a random hazard zone, a
flooded or landslide area, a fire, blocked and open roads, a shelter and a
rescue team. None of it is real data.
"""
from __future__ import annotations

import math
import random

DIT_LAT, DIT_LON = 30.3992, 78.0753          # DIT University, Dehradun


def offset(lat, lon, east_m, north_m):
    return (lat + north_m / 111_320.0,
            lon + east_m / (111_320.0 * math.cos(math.radians(lat))))


def distance_m(a, b):
    dy = (a[0] - b[0]) * 111_320.0
    dx = (a[1] - b[1]) * 111_320.0 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def pick_home(existing: list[tuple[float, float]], rng: random.Random) -> tuple[float, float]:
    """A random spot 0.6-3.5 km from DIT, at least 900 m from every other drone's spot."""
    best, best_gap = None, -1.0
    for _ in range(300):
        ang = rng.uniform(0, 2 * math.pi)
        r = rng.uniform(600, 3500)
        p = offset(DIT_LAT, DIT_LON, r * math.cos(ang), r * math.sin(ang))
        gap = min((distance_m(p, e) for e in existing), default=1e9)
        if gap >= 900:
            return p
        if gap > best_gap:
            best, best_gap = p, gap
    return best


def _blob(lat, lon, radius_m, rng, points=14, stretch=1.0, rot=0.0):
    """An irregular closed polygon, as GeoJSON."""
    ring = []
    for i in range(points):
        a = 2 * math.pi * i / points
        r = radius_m * rng.uniform(0.65, 1.15)
        x, y = r * math.cos(a) * stretch, r * math.sin(a)
        x, y = x * math.cos(rot) - y * math.sin(rot), x * math.sin(rot) + y * math.cos(rot)
        la, lo = offset(lat, lon, x, y)
        ring.append([lo, la])
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def _point(lat, lon):
    return {"type": "Point", "coordinates": [lon, lat]}


def _wiggly_line(a, b, rng, n=7, wiggle_m=60):
    pts = []
    for i in range(n + 1):
        k = i / n
        la = a[0] + (b[0] - a[0]) * k
        lo = a[1] + (b[1] - a[1]) * k
        if 0 < i < n:
            la, lo = offset(la, lo, rng.uniform(-wiggle_m, wiggle_m), rng.uniform(-wiggle_m, wiggle_m))
        pts.append([lo, la])
    return {"type": "LineString", "coordinates": pts}


def make_hazards(lat, lon, rng: random.Random) -> list[tuple[str, str, dict]]:
    """[(kind, label, geojson geometry)] around (lat, lon)."""
    out = []
    hz = offset(lat, lon, rng.uniform(-80, 80), rng.uniform(-80, 80))
    out.append(("hazard_zone", "Hazard zone", _blob(*hz, rng.uniform(220, 380), rng)))

    kinds = rng.sample(["flooded_area", "landslide_area", "fire"], 2)
    for k in kinds:
        ang = rng.uniform(0, 2 * math.pi)
        c = offset(lat, lon, 280 * math.cos(ang), 280 * math.sin(ang))
        if k == "flooded_area":
            out.append((k, "Flooded area", _blob(*c, rng.uniform(160, 260), rng, stretch=2.2,
                                                  rot=rng.uniform(0, math.pi))))
        elif k == "landslide_area":
            out.append((k, "Landslide area", _blob(*c, rng.uniform(90, 150), rng)))
        else:
            out.append((k, "Fire (hotspot)", _point(*c)))

    # a road running through the area; part of it is blocked
    ang = rng.uniform(0, math.pi)
    a = offset(lat, lon, -900 * math.cos(ang), -900 * math.sin(ang))
    b = offset(lat, lon, 900 * math.cos(ang), 900 * math.sin(ang))
    road = _wiggly_line(a, b, rng, n=10, wiggle_m=40)
    coords = road["coordinates"]
    out.append(("available_road", "Open road", {"type": "LineString", "coordinates": coords[:4]}))
    out.append(("blocked_road", "Blocked road", {"type": "LineString", "coordinates": coords[3:8]}))
    out.append(("available_road", "Open road", {"type": "LineString", "coordinates": coords[7:]}))

    sh = offset(lat, lon, rng.uniform(500, 800) * rng.choice([-1, 1]), rng.uniform(400, 700) * rng.choice([-1, 1]))
    out.append(("shelter", "Relief shelter", _point(*sh)))
    out.append(("available_road", "Route to shelter", _wiggly_line(sh, offset(lat, lon, 0, 0), rng, n=6)))
    rt = offset(lat, lon, rng.uniform(-450, 450), rng.uniform(-450, 450))
    out.append(("rescue_team", "NDRF rescue team", _point(*rt)))
    return out


def simulate_flight(lat, lon, duration_s: float, rng: random.Random) -> list[dict]:
    """One telemetry sample per second: an oval survey loop over the area."""
    n = max(2, int(math.ceil(duration_s)) + 1)
    rx, ry = rng.uniform(150, 260), rng.uniform(100, 180)
    start = rng.uniform(0, 2 * math.pi)
    turns = rng.uniform(0.6, 1.0)
    alt = rng.uniform(110, 150)
    battery = rng.uniform(88, 99)
    out, prev = [], None
    for i in range(n):
        a = start + 2 * math.pi * turns * i / (n - 1)
        la, lo = offset(lat, lon, rx * math.cos(a), ry * math.sin(a))
        if prev:
            dx = (lo - prev[1]) * 111_320.0 * math.cos(math.radians(la))
            dy = (la - prev[0]) * 111_320.0
            heading = (math.degrees(math.atan2(dx, dy)) + 360) % 360
            speed = math.hypot(dx, dy)
        else:
            heading, speed = None, 0.0
        out.append({"t": float(i), "lat": la, "lon": lo,
                    "alt": round(alt + rng.uniform(-2, 2), 1),
                    "heading": None if heading is None else round(heading, 1),
                    "speed": round(speed, 2),
                    "battery": round(battery - i * 0.08, 1)})
        prev = (la, lo)
    if len(out) > 1:
        out[0]["heading"] = out[1]["heading"]
    return out
