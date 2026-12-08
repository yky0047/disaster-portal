"""Disaster Management Portal - backend API (runs on Render).

Handles sign-in and roles, creates a new drone for every video, gives the
browser a private link to upload straight to Cloudflare R2, starts the AI job on
Modal, stores drone telemetry, and serves everything the MAIN and DATA pages show.

Start locally:  uvicorn main:app --reload
Settings come from environment variables (see .env.example).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import random
import secrets
import threading
import time
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from psycopg_pool import ConnectionPool

import demo_area
from tracklogic import interpolate_track, person_ground_position

# ------------------------------------------------------------------ settings

DATABASE_URL = os.environ.get("DATABASE_URL", "")
JWT_SECRET = os.environ.get("JWT_SECRET", "")
R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID", "")
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID", "")
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY", "")
R2_BUCKET = os.environ.get("R2_BUCKET", "disaster-videos")
MODAL_START_URL = os.environ.get("MODAL_START_URL", "")
WORKER_SHARED_SECRET = os.environ.get("WORKER_SHARED_SECRET", "")
MAX_VIDEO_MB = int(os.environ.get("MAX_VIDEO_MB", "400"))
MAX_VIDEO_SECONDS = 300          # longer uploads are accepted; the AI analyses the first minute

DEMO_USERS = [("rescue", "pass", "operator"), ("admin", "pass", "admin")]

DEMO_METRICS = [
    # key, category, label, value, unit, sort
    ("deceased", "human", "Deceased", 12, None, 1),
    ("displaced", "human", "Displaced", 1230, None, 2),
    ("hospitalised", "human", "Hospitalised", 48, None, 3),
    ("missing", "human", "Missing", 24, None, 4),
    ("requiring_rescue", "human", "Requiring rescue", 54, None, 5),
    ("in_shelter", "human", "In shelter", 320, None, 6),
    ("property_damage", "logistic", "Property damage", 245, "buildings", 1),
    ("roads_blocked", "logistic", "Roads blocked", 12, "roads", 2),
    ("power_stations", "logistic", "Power stations damaged", 3, "stations", 3),
    ("public_infra", "logistic", "Public infrastructure damage", 38, "₹ crore", 4),
    ("private_infra", "logistic", "Private infrastructure damage", 66, "₹ crore", 5),
    ("road_network", "logistic", "Road network affected", 18.5, "km", 6),
    ("est_loss", "logistic", "Estimated loss of property", 104, "₹ crore", 7),
    ("active_medics", "rescue", "Active medics", 18, None, 1),
    ("food", "rescue", "Food", 6500, "packets", 2),
    ("water", "rescue", "Water (clean)", 12000, "litres", 3),
    ("shelter_kits", "rescue", "Shelter", 320, "tents", 4),
    ("medicine", "rescue", "Medicine", 2400, "kits", 5),
]

# ------------------------------------------------------------------ app

@asynccontextmanager
async def lifespan(_app):
    startup()
    yield
    if pool is not None:
        pool.close()


app = FastAPI(title="Disaster Management Portal API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # sign-in uses a token in a header, not cookies, so this is safe
    allow_methods=["*"],
    allow_headers=["*"],
)

pool: ConnectionPool | None = None
_r2_client = None


def _configure(conn):
    conn.execute("set search_path to public, extensions")


def db():
    if pool is None:
        raise HTTPException(503, "Database is not configured (DATABASE_URL missing)")
    return pool.connection()


def r2():
    global _r2_client
    if _r2_client is None:
        import boto3
        from botocore.config import Config
        _r2_client = boto3.client(
            "s3",
            endpoint_url=os.environ.get("R2_ENDPOINT") or f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
            aws_access_key_id=R2_ACCESS_KEY_ID,
            aws_secret_access_key=R2_SECRET_ACCESS_KEY,
            region_name="auto",
            config=Config(signature_version="s3v4",
                          request_checksum_calculation="when_required",
                          response_checksum_validation="when_required"),
        )
    return _r2_client


def signed_get(key: str | None, hours: int = 6) -> str | None:
    if not key:
        return None
    return r2().generate_presigned_url("get_object", Params={"Bucket": R2_BUCKET, "Key": key},
                                       ExpiresIn=hours * 3600)


# ------------------------------------------------------------------ passwords and sign-in tokens

def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000)
    return f"pbkdf2${salt}${dk.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000)
    return hmac.compare_digest(dk.hex(), digest)


def make_token(username: str, role: str) -> str:
    payload = {"sub": username, "role": role, "exp": datetime.now(timezone.utc) + timedelta(hours=12)}
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def current_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Please sign in")
    try:
        data = jwt.decode(authorization[7:], JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Your session expired, please sign in again")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Please sign in")
    return {"username": data["sub"], "role": data["role"]}


def admin_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "Only an office administrator can open this")
    return user


# ------------------------------------------------------------------ start-up: tables + demo data

def startup():
    global pool
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET is not set")
    if not DATABASE_URL:
        print("WARNING: DATABASE_URL not set; only /api/health will work")
        return
    pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=5, open=True, configure=_configure,
                          kwargs={"autocommit": True, "prepare_threshold": None})
    schema = (Path(__file__).parent / "schema.sql").read_text()
    with db() as c:
        c.execute(schema)
        for u, pw, role in DEMO_USERS:
            if not c.execute("select 1 from users where username=%s", (u,)).fetchone():
                c.execute("insert into users (username, password_hash, role) values (%s,%s,%s)",
                          (u, hash_password(pw), role))
        for key, cat, label, val, unit, sort in DEMO_METRICS:
            c.execute("""insert into metrics (key, category, label, value, unit, sort)
                         values (%s,%s,%s,%s,%s,%s) on conflict (key) do nothing""",
                      (key, cat, label, val, unit, sort))
        if not c.execute("select 1 from incidents").fetchone():
            c.execute("""insert into incidents (name, center)
                         values (%s, st_setsrid(st_makepoint(%s,%s),4326))""",
                      ("Dehradun Flash Flood (demo)", demo_area.DIT_LON, demo_area.DIT_LAT))
    print("database ready")


def incident_id(c) -> int:
    return c.execute("select id from incidents order by id limit 1").fetchone()[0]


# ------------------------------------------------------------------ request bodies

class LoginIn(BaseModel):
    username: str
    password: str


class TelemetryIn(BaseModel):
    t: float
    lat: float
    lon: float
    alt: float | None = None
    heading: float | None = None
    speed: float | None = None
    battery: float | None = None


class NewDroneIn(BaseModel):
    source: str = Field(pattern="^(upload|live)$")
    filename: str = "video.mp4"
    content_type: str = "video/mp4"
    size_bytes: int = 0
    duration_s: float = 60
    content_hash: str | None = None
    lat: float | None = None            # phone position for a live recording
    lon: float | None = None
    telemetry: list[TelemetryIn] = []   # phone sensor samples for a live recording


class MetricIn(BaseModel):
    value: float


class PersonStatusIn(BaseModel):
    status: str = Field(pattern="^(Waiting|In progress|Rescued|Hospitalised|Deceased)$")


# ------------------------------------------------------------------ routes: health + sign-in

@app.get("/api/health")
def health():
    ok_db = False
    if pool is not None:
        try:
            with db() as c:
                c.execute("select 1")
            ok_db = True
        except Exception:
            pass
    return {"ok": True, "database": ok_db, "storage_configured": bool(R2_ACCOUNT_ID),
            "ai_configured": bool(MODAL_START_URL)}


@app.post("/api/login")
def login(body: LoginIn):
    with db() as c:
        row = c.execute("select password_hash, role from users where username=%s",
                        (body.username.strip().lower(),)).fetchone()
    if not row or not check_password(body.password, row[0]):
        time.sleep(0.5)
        raise HTTPException(401, "Wrong username or password")
    return {"token": make_token(body.username.strip().lower(), row[1]), "role": row[1],
            "username": body.username.strip().lower()}


@app.get("/api/me")
def me(user: dict = Depends(current_user)):
    return user


# ------------------------------------------------------------------ routes: new drone + upload

@app.post("/api/drones")
def new_drone(body: NewDroneIn, user: dict = Depends(current_user)):
    if body.size_bytes > MAX_VIDEO_MB * 1024 * 1024:
        raise HTTPException(400, f"Video is larger than {MAX_VIDEO_MB} MB")
    if body.duration_s > MAX_VIDEO_SECONDS:
        raise HTTPException(400, "Video must be under 5 minutes (the first minute is analysed)")
    rng = random.Random()
    ext = (os.path.splitext(body.filename)[1] or ".mp4").lower()
    if ext not in (".mp4", ".mov", ".webm", ".m4v"):
        raise HTTPException(400, "Please use an .mp4 or .mov video")

    with db() as c:
        inc = incident_id(c)
        homes = [(la, lo) for la, lo in c.execute(
            "select st_y(home), st_x(home) from drones where incident_id=%s", (inc,)).fetchall()]

        live_fix = body.source == "live" and body.lat is not None and body.lon is not None
        home = (body.lat, body.lon) if live_fix else demo_area.pick_home(homes, rng)

        number = c.execute("select coalesce(max(number),0)+1 from drones where incident_id=%s",
                           (inc,)).fetchone()[0]
        drone_id = c.execute(
            """insert into drones (incident_id, number, name, source, home)
               values (%s,%s,%s,%s, st_setsrid(st_makepoint(%s,%s),4326)) returning id""",
            (inc, number, f"Drone {number}", body.source, home[1], home[0])).fetchone()[0]

        # telemetry: real phone samples if we have them, otherwise a simulated survey flight
        samples = [s.model_dump() for s in body.telemetry] if (live_fix and body.telemetry) else []
        source = "phone" if samples else "simulated"
        if not samples:
            samples = demo_area.simulate_flight(home[0], home[1], body.duration_s, rng)
        else:
            sim = demo_area.simulate_flight(home[0], home[1], body.duration_s, rng)
            for s in samples:                    # phones often can't report altitude or battery
                if s.get("alt") is None:
                    s["alt"] = sim[0]["alt"]
                if s.get("battery") is None:
                    s["battery"] = sim[min(int(s["t"]), len(sim) - 1)]["battery"]
        with c.cursor() as cur:
            cur.executemany(
                """insert into telemetry (drone_id, t_offset, geom, alt_m, heading, speed_mps, battery, source)
                   values (%s,%s, st_setsrid(st_makepoint(%s,%s),4326), %s,%s,%s,%s,%s)""",
                [(drone_id, s["t"], s["lon"], s["lat"], s.get("alt"), s.get("heading"), s.get("speed"),
                  s.get("battery"), source) for s in samples])

            cur.executemany(
                """insert into hazards (incident_id, drone_id, kind, label, geom)
                   values (%s,%s,%s,%s, st_setsrid(st_geomfromgeojson(%s),4326))""",
                [(inc, drone_id, kind, label, json.dumps(g))
                 for kind, label, g in demo_area.make_hazards(home[0], home[1], rng)])

        # The same file was processed before? Reuse the result: no upload, no GPU time.
        cached = None
        if body.content_hash:
            cached = c.execute(
                """select r2_key, boxes_key, fps, width, height, duration_s, frame_stride,
                          n_detections, n_people, people
                   from video_cache where content_hash=%s""", (body.content_hash,)).fetchone()

        if cached:
            r2_key, boxes_key, fps, w, h, dur, stride, n_det, n_ppl, ppl = cached
            video_id = c.execute(
                """insert into videos (drone_id, r2_key, filename, content_type, size_bytes, content_hash,
                                       status, progress, live_people, n_detections, n_people, fps, width, height,
                                       duration_s, frame_stride, boxes_key, processed_at)
                   values (%s,%s,%s,%s,%s,%s,'done',1,%s,%s,%s,%s,%s,%s,%s,%s,%s, now()) returning id""",
                (drone_id, r2_key, body.filename, body.content_type, body.size_bytes, body.content_hash,
                 n_ppl, n_det, n_ppl, fps, w, h, dur, stride, boxes_key)).fetchone()[0]
            _copy_people(c, ppl, video_id, drone_id)
            return {"drone_id": drone_id, "number": number, "video_id": video_id,
                    "cached": True, "upload_url": None}

        r2_key = f"videos/drone-{drone_id}-{secrets.token_hex(4)}/source{ext}"
        video_id = c.execute(
            """insert into videos (drone_id, r2_key, filename, content_type, size_bytes, content_hash, duration_s)
               values (%s,%s,%s,%s,%s,%s,%s) returning id""",
            (drone_id, r2_key, body.filename, body.content_type, body.size_bytes, body.content_hash,
             body.duration_s)).fetchone()[0]

    upload_url = r2().generate_presigned_url(
        "put_object", Params={"Bucket": R2_BUCKET, "Key": r2_key, "ContentType": body.content_type},
        ExpiresIn=3600)
    return {"drone_id": drone_id, "number": number, "video_id": video_id, "cached": False,
            "upload_url": upload_url}


def _copy_people(c, people: list, new_video_id, drone_id):
    """Re-use people found in an earlier identical video, placed along this drone's flight."""
    samples = [(t, la, lo, h) for t, la, lo, h in c.execute(
        "select t_offset, st_y(geom), st_x(geom), heading from telemetry where drone_id=%s order by t_offset",
        (drone_id,)).fetchall()]
    now = datetime.now(timezone.utc)
    for p in people:
        dlat, dlon, heading = interpolate_track(samples, (p["first_t"] + p["last_t"]) / 2)
        lat, lon = person_ground_position(dlat, dlon, heading, p["cx"], p["cy"], p["person_no"])
        c.execute(
            """insert into people (video_id, drone_id, person_no, first_t, last_t, n_detections, best_conf,
                                   cx, cy, crop_key, geom, detected_at)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, st_setsrid(st_makepoint(%s,%s),4326), %s)""",
            (new_video_id, drone_id, p["person_no"], p["first_t"], p["last_t"], p["n_detections"],
             p["best_conf"], p["cx"], p["cy"], p["crop_key"], lon, lat, now + timedelta(seconds=p["last_t"])))


def _trigger_modal(video_id: int):
    """Ask Modal to start the GPU job (runs in the background after we answer the browser)."""
    try:
        if not MODAL_START_URL:
            raise RuntimeError("MODAL_START_URL is not set on the backend")
        req = urllib.request.Request(
            MODAL_START_URL, method="POST",
            data=json.dumps({"video_id": video_id, "secret": WORKER_SHARED_SECRET}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            resp.read()
    except Exception as e:
        with db() as c:
            c.execute("update videos set status='failed', error=%s where id=%s",
                      (f"Could not start AI detection: {e}"[:500], video_id))


@app.post("/api/videos/{video_id}/uploaded")
def video_uploaded(video_id: int, tasks: BackgroundTasks, user: dict = Depends(current_user)):
    with db() as c:
        row = c.execute("update videos set status='queued', progress=0, error=null, recorded_at=now() "
                        "where id=%s and status in ('waiting_upload','failed') returning id",
                        (video_id,)).fetchone()
    if not row:
        raise HTTPException(409, "This video is already being processed")
    tasks.add_task(_trigger_modal, video_id)
    return {"ok": True}


@app.post("/api/videos/{video_id}/retry")
def retry(video_id: int, tasks: BackgroundTasks, user: dict = Depends(current_user)):
    return video_uploaded(video_id, tasks, user)


# ------------------------------------------------------------------ routes: what the pages show

@app.get("/api/overview")
def overview(user: dict = Depends(current_user)):
    """Everything the MAIN page needs: drones, map layers, people on the map, summary numbers."""
    with db() as c:
        inc = incident_id(c)
        name, clat, clon = c.execute(
            "select name, st_y(center), st_x(center) from incidents where id=%s", (inc,)).fetchone()
        drones = []
        for row in c.execute(
            """select d.id, d.number, d.name, d.source, st_y(d.home), st_x(d.home), d.created_at,
                      v.id, v.status, v.progress, v.live_people, v.n_people, v.n_detections, v.error,
                      t.lat, t.lon, t.alt_m, t.battery, t.heading, t.source
               from drones d
               left join lateral (select * from videos where drone_id=d.id order by id desc limit 1) v on true
               left join lateral (select st_y(geom) lat, st_x(geom) lon, alt_m, battery, heading, source
                                  from telemetry where drone_id=d.id order by t_offset desc limit 1) t on true
               where d.incident_id=%s order by d.number""", (inc,)).fetchall():
            (did, num, dname, src, hl, ho, created, vid, status, prog, live, nppl, ndet, err,
             tla, tlo, alt, batt, hdg, tsrc) = row
            drones.append({"id": did, "number": num, "name": dname, "source": src, "home": [hl, ho],
                           "created_at": created.isoformat(),
                           "video": None if vid is None else {
                               "id": vid, "status": status, "progress": prog, "live_people": live,
                               "n_people": nppl, "n_detections": ndet, "error": err},
                           "position": None if tla is None else [tla, tlo], "altitude": alt,
                           "battery": batt, "heading": hdg, "telemetry_source": tsrc})

        features = [{"type": "Feature", "geometry": json.loads(g),
                     "properties": {"id": hid, "kind": kind, "label": label, "drone_id": d}}
                    for hid, kind, label, d, g in c.execute(
                        "select id, kind, label, drone_id, st_asgeojson(geom) from hazards where incident_id=%s",
                        (inc,)).fetchall()]

        people = [{"id": pid, "person_no": pno, "drone_id": did, "drone": dnum, "lat": la, "lon": lo,
                   "status": st, "detected_at": dt.isoformat()}
                  for pid, pno, did, dnum, la, lo, st, dt in c.execute(
                      """select p.id, p.person_no, p.drone_id, d.number, st_y(p.geom), st_x(p.geom), p.status,
                                p.detected_at
                         from people p join drones d on d.id=p.drone_id
                         where d.incident_id=%s order by p.detected_at desc""", (inc,)).fetchall()]

        summary = _summary(c, inc)
    return {"incident": {"id": inc, "name": name, "center": [clat, clon]}, "drones": drones,
            "hazards": {"type": "FeatureCollection", "features": features}, "people": people,
            "summary": summary, "role": user["role"]}


def _summary(c, inc):
    metrics = {k: float(v) for k, v in c.execute("select key, value from metrics").fetchall()}
    # PostGIS: real area of all hazard/flood/landslide polygons, overlaps counted once
    area_km2 = c.execute(
        """select coalesce(st_area(st_union(geom)::geography), 0) / 1e6 from hazards
           where incident_id=%s and kind in ('hazard_zone','flooded_area','landslide_area')""",
        (inc,)).fetchone()[0]
    detected, detections = c.execute(
        """select count(*), coalesce(sum(p.n_detections),0) from people p
           join drones d on d.id=p.drone_id where d.incident_id=%s""", (inc,)).fetchone()
    # PostGIS: each drone's flight line, widened by the camera's ~90 m view, as an area
    scanned_km2 = c.execute(
        """select coalesce(sum(st_area(st_buffer(line::geography, 45))), 0) / 1e6
           from (select st_makeline(t.geom order by t.t_offset) as line
                 from telemetry t join drones d on d.id=t.drone_id
                 where d.incident_id=%s group by t.drone_id) x
           where line is not null and st_npoints(line) > 1""", (inc,)).fetchone()[0]
    return {"area_affected_km2": round(float(area_km2), 2),
            "area_scanned_km2": round(float(scanned_km2), 2),
            "est_loss_crore": metrics.get("est_loss", 0),
            "deceased": metrics.get("deceased", 0), "displaced": metrics.get("displaced", 0),
            "hospitalised": metrics.get("hospitalised", 0), "missing": metrics.get("missing", 0),
            "people_detected": detected, "detections": int(detections)}


@app.get("/api/drones/{drone_id}")
def drone_detail(drone_id: int, user: dict = Depends(current_user)):
    """One drone: its video (+ AI boxes file) and full telemetry, for the video panels."""
    with db() as c:
        d = c.execute("select id, number, name, source from drones where id=%s", (drone_id,)).fetchone()
        if not d:
            raise HTTPException(404, "No such drone")
        v = c.execute(
            """select id, r2_key, boxes_key, status, progress, live_people, n_people, n_detections, fps,
                      duration_s, error, content_type
               from videos where drone_id=%s order by id desc limit 1""", (drone_id,)).fetchone()
        tel = [{"t": t, "lat": la, "lon": lo, "alt": a, "heading": h, "speed": s, "battery": b, "source": src}
               for t, la, lo, a, h, s, b, src in c.execute(
                   """select t_offset, st_y(geom), st_x(geom), alt_m, heading, speed_mps, battery, source
                      from telemetry where drone_id=%s order by t_offset""", (drone_id,)).fetchall()]
    video = None
    if v:
        (vid, key, bkey, status, prog, live, nppl, ndet, fps, dur, err, ctype) = v
        video = {"id": vid, "status": status, "progress": prog, "live_people": live, "n_people": nppl,
                 "n_detections": ndet, "fps": fps, "duration_s": dur, "error": err, "content_type": ctype,
                 "video_url": signed_get(key) if status != "waiting_upload" else None,
                 "boxes_url": signed_get(bkey) if status == "done" else None}
    return {"id": d[0], "number": d[1], "name": d[2], "source": d[3], "video": video, "telemetry": tel}


@app.get("/api/data")
def data_page(user: dict = Depends(admin_only)):
    """The DATA page (administrators only): totals across every drone + people, newest first."""
    with db() as c:
        inc = incident_id(c)
        metrics = [{"key": k, "category": cat, "label": lab, "value": float(v), "unit": u}
                   for k, cat, lab, v, u in c.execute(
                       "select key, category, label, value, unit from metrics order by category, sort").fetchall()]
        people = []
        for row in c.execute(
            """select p.id, p.person_no, d.number, d.name, st_y(p.geom), st_x(p.geom), p.status, p.detected_at,
                      p.n_detections, p.best_conf, p.crop_key, p.first_t, p.last_t, s.label, s.dist
               from people p
               join drones d on d.id = p.drone_id
               left join lateral (
                   select h.label, st_distance(h.geom::geography, p.geom::geography) as dist
                   from hazards h where h.kind='shelter' and h.incident_id=d.incident_id
                   order by h.geom <-> p.geom limit 1) s on true
               where d.incident_id=%s
               order by p.detected_at desc""", (inc,)).fetchall():
            (pid, pno, dnum, dname, la, lo, st, dt, ndet, conf, crop, ft, lt, shelter, dist) = row
            people.append({"id": pid, "person_no": pno, "drone": dnum, "drone_name": dname, "lat": la, "lon": lo,
                           "status": st, "detected_at": dt.isoformat(), "n_detections": ndet,
                           "confidence": round(conf, 2), "photo_url": signed_get(crop),
                           "seen_from": round(ft, 1), "seen_to": round(lt, 1),
                           "nearest_shelter": shelter, "shelter_distance_m": None if dist is None else round(dist)})
        summary = _summary(c, inc)
        drones = c.execute("select count(*) from drones where incident_id=%s", (inc,)).fetchone()[0]
    return {"metrics": metrics, "people": people, "summary": summary, "drones": drones}


@app.patch("/api/metrics/{key}")
def set_metric(key: str, body: MetricIn, user: dict = Depends(admin_only)):
    with db() as c:
        row = c.execute("update metrics set value=%s, updated_at=now() where key=%s returning key",
                        (body.value, key)).fetchone()
    if not row:
        raise HTTPException(404, "No such number")
    return {"ok": True}


@app.patch("/api/people/{person_id}")
def set_person_status(person_id: int, body: PersonStatusIn, user: dict = Depends(admin_only)):
    with db() as c:
        row = c.execute("update people set status=%s where id=%s returning id",
                        (body.status, person_id)).fetchone()
    if not row:
        raise HTTPException(404, "No such person")
    return {"ok": True}


@app.post("/api/reset")
def reset_demo(user: dict = Depends(admin_only)):
    """Start a fresh demo: removes all drones, their videos, people and map features.
    Video files stay in R2, so re-uploading a sample video is instant and costs no GPU time."""
    with db() as c:
        c.execute("delete from drones")
        c.execute("delete from hazards")
    return {"ok": True}
