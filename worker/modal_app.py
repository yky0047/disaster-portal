"""AI human detection service (runs on Modal, on a GPU only while a video is processed).

What it does for one video:
  1. downloads the video from Cloudflare R2
  2. runs YOLO (people only) + ByteTrack tracking on every 2nd frame
  3. separates *detections* (boxes in frames) from *distinct people* (tracks)
  4. saves per-frame boxes (for the overlay in the browser) and one photo per person to R2
  5. writes the people, their map positions and the counts to the Supabase database

Deploy (from this folder):   modal deploy modal_app.py
The backend on Render calls the URL that `modal deploy` prints for `start`.

Secrets come from a Modal secret named "disaster-secrets" (see SETUP_GUIDE.md).
"""
from __future__ import annotations

import os

import modal

APP_NAME = "disaster-detector"
MODEL_FILE = "yolo11s.pt"          # small and fast; good enough for people from a drone

detect_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libgl1", "libglib2.0-0", "ffmpeg")
    .pip_install(
        "ultralytics==8.3.*",
        "lap>=0.5.12",              # needed by ByteTrack
        "psycopg[binary]>=3.2",
        "boto3>=1.36",
    )
    # download the model weights once, when the image is built, not on every run
    .run_commands(f"mkdir -p /models && cd /models && python -c \"from ultralytics import YOLO; YOLO('{MODEL_FILE}')\"")
    .add_local_python_source("tracklogic", "detector")
)

web_image = modal.Image.debian_slim(python_version="3.11").pip_install("fastapi[standard]")

app = modal.App(APP_NAME)
secrets = [modal.Secret.from_name("disaster-secrets")]


# ---------------------------------------------------------------- helpers

def _db():
    import psycopg
    conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, prepare_threshold=None)
    conn.execute("set search_path to public, extensions")
    return conn


def _r2():
    import boto3
    from botocore.config import Config
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("R2_ENDPOINT") or f"https://{os.environ['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
        config=Config(signature_version="s3v4",
                      request_checksum_calculation="when_required",
                      response_checksum_validation="when_required"),
    )


# ---------------------------------------------------------------- the GPU job

@app.function(
    image=detect_image,
    gpu="T4",                 # cheapest Modal GPU
    cpu=4.0,                  # decoding 4K video is CPU work; 4 cores keeps the GPU busy
    memory=4096,
    timeout=20 * 60,
    scaledown_window=10,      # shut the GPU down 10 s after the job, to save credit
    max_containers=2,
    secrets=secrets,
)
def process_video(video_id: int):
    import json
    import tempfile
    import time
    from datetime import timedelta

    from ultralytics import YOLO

    from detector import analyse_video
    from tracklogic import interpolate_track, person_ground_position

    bucket = os.environ["R2_BUCKET"]
    db = _db()
    r2 = _r2()

    row = db.execute(
        "select v.r2_key, v.drone_id, v.recorded_at, v.duration_s, v.content_hash from videos v where v.id = %s",
        (video_id,)).fetchone()
    if row is None:
        print(f"video {video_id} not found")
        return
    r2_key, drone_id, recorded_at, hinted_duration, content_hash = row
    db.execute("update videos set status='processing', progress=0, error=null where id=%s", (video_id,))

    try:
        t_start = time.time()
        workdir = tempfile.mkdtemp()
        local = os.path.join(workdir, "input" + os.path.splitext(r2_key)[1])
        r2.download_file(bucket, r2_key, local)
        print(f"downloaded {r2_key} in {time.time() - t_start:.1f}s")

        def report(progress, live_people):
            db.execute("update videos set progress=%s, live_people=%s where id=%s",
                       (progress, live_people, video_id))

        model = YOLO(os.environ.get("MODEL_PATH", f"/models/{MODEL_FILE}"))
        res = analyse_video(local, model, hinted_duration, on_progress=report)
        fps, stride, width, height, duration = res.fps, res.stride, res.width, res.height, res.duration
        people, tid_to_person, collector, crops = res.people, res.tid_to_person, res.collector, res.crops
        print(f"{res.frames_read} frames, {collector.n_detections} detections, {len(people)} distinct people, "
              f"{time.time() - t_start:.1f}s")

        # 1) per-frame boxes for the overlay
        boxes_key = f"videos/{video_id}/boxes.json"
        payload = {"fps": fps, "stride": stride, "w": width, "h": height,
                   "n_people": len(people), "frames": collector.frames_json(tid_to_person)}
        r2.put_object(Bucket=bucket, Key=boxes_key, Body=json.dumps(payload, separators=(",", ":")),
                      ContentType="application/json")

        # 2) where the drone was, to place each person on the map
        samples = [(t, la, lo, h) for t, la, lo, h in db.execute(
            "select t_offset, st_y(geom), st_x(geom), heading from telemetry where drone_id=%s order by t_offset",
            (drone_id,)).fetchall()]
        if not samples:
            la, lo = db.execute("select st_y(home), st_x(home) from drones where id=%s", (drone_id,)).fetchone()
            samples = [(0.0, la, lo, 0.0)]

        # 3) one photo + one database row per person
        db.execute("delete from people where video_id=%s", (video_id,))
        cache_people = []
        for p in people:
            crop_key = None
            if p.best_tid in crops:
                crop_key = f"videos/{video_id}/people/{p.person_no}.jpg"
                r2.put_object(Bucket=bucket, Key=crop_key, Body=crops[p.best_tid], ContentType="image/jpeg")
            first_t, last_t = p.first_f / fps, p.last_f / fps
            dlat, dlon, heading = interpolate_track(samples, (first_t + last_t) / 2)
            lat, lon = person_ground_position(dlat, dlon, heading, p.cx, p.cy, p.person_no)
            db.execute(
                """insert into people (video_id, drone_id, person_no, first_t, last_t, n_detections, best_conf,
                                       cx, cy, crop_key, geom, detected_at)
                   values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, st_setsrid(st_makepoint(%s,%s),4326), %s)""",
                (video_id, drone_id, p.person_no, first_t, last_t, p.hits, p.best_conf, p.cx, p.cy, crop_key,
                 lon, lat, recorded_at + timedelta(seconds=last_t)))
            cache_people.append({"person_no": p.person_no, "first_t": first_t, "last_t": last_t,
                                 "n_detections": p.hits, "best_conf": p.best_conf, "cx": p.cx, "cy": p.cy,
                                 "crop_key": crop_key})

        db.execute(
            """update videos set status='done', progress=1, live_people=%s, n_detections=%s, n_people=%s,
                      fps=%s, width=%s, height=%s, duration_s=%s, frame_stride=%s, boxes_key=%s,
                      processed_at=now() where id=%s""",
            (len(people), sum(p.hits for p in people), len(people), fps, width, height, duration, stride,
             boxes_key, video_id))
        if content_hash:
            db.execute(
                """insert into video_cache (content_hash, r2_key, boxes_key, fps, width, height, duration_s,
                                          frame_stride, n_detections, n_people, people)
                   values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   on conflict (content_hash) do nothing""",
                (content_hash, r2_key, boxes_key, fps, width, height, duration, stride,
                 sum(p.hits for p in people), len(people), json.dumps(cache_people)))
    except Exception as e:  # report the problem to the website instead of failing silently
        db.execute("update videos set status='failed', error=%s where id=%s", (str(e)[:500], video_id))
        raise


# ---------------------------------------------------------------- the trigger URL (no GPU)

@app.function(image=web_image, secrets=secrets, scaledown_window=60)
@modal.fastapi_endpoint(method="POST")
def start(body: dict):
    """The backend calls this with {"video_id": 12, "secret": "..."}; it queues the GPU job and returns."""
    from fastapi import HTTPException

    if body.get("secret") != os.environ["WORKER_SHARED_SECRET"]:
        raise HTTPException(status_code=403, detail="bad secret")
    video_id = int(body["video_id"])
    call = process_video.spawn(video_id)
    return {"ok": True, "video_id": video_id, "call_id": call.object_id}


@app.local_entrypoint()
def main(video_id: int):
    """Manual test: modal run modal_app.py --video-id 1"""
    process_video.remote(video_id)
