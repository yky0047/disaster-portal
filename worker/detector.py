"""Runs YOLO + ByteTrack over one video file. No cloud services needed, so the same code
runs on Modal's GPU and on a laptop for testing (`python test_local.py video.mp4`)."""
from __future__ import annotations

import time
from dataclasses import dataclass

import cv2

from tracklogic import TrackCollector

MAX_SECONDS = 60                   # analyse at most the first minute of a video
CONF = 0.25                        # how sure the model must be to count a box


@dataclass
class Analysis:
    fps: float
    stride: int
    width: int
    height: int
    duration: float
    frames_read: int
    people: list
    tid_to_person: dict
    collector: TrackCollector
    crops: dict
    seconds: float


def analyse_video(path: str, model, hinted_duration: float | None = None, on_progress=None,
                  max_imgsz: int = 1920, max_seconds: float = MAX_SECONDS) -> Analysis:
    t0 = time.time()
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError("Could not open this video file (unsupported format?)")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    if fps <= 1 or fps > 240:           # recordings from browsers sometimes report nonsense
        fps = 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if total <= 0 or total > 240 * 600:
        total = int((hinted_duration or 60) * fps)
    max_frames = int(max_seconds * fps)
    total = min(total, max_frames)
    stride = 2 if fps >= 20 else 1       # look at every 2nd frame; the tracker fills the gaps
    min_hits = max(4, int(round(0.5 * fps / stride)))     # seen for at least ~0.5 s
    max_gap = int(round(2.0 * fps))                       # re-join a person lost for up to 2 s

    collector = TrackCollector()
    crops: dict[int, bytes] = {}
    width = height = 0
    frame_idx = -1
    last_report = 0.0

    while True:
        if not cap.grab():
            break
        frame_idx += 1
        if frame_idx >= max_frames:
            frame_idx -= 1
            break
        if frame_idx % stride:
            continue
        ok, frame = cap.retrieve()
        if not ok or frame is None:
            continue
        height, width = frame.shape[:2]
        # People in drone footage are tiny, so look at a big image (up to 1920 px)
        imgsz = min(max_imgsz, max(640, ((max(width, height) + 31) // 32) * 32))

        res = model.track(frame, persist=True, classes=[0], conf=CONF, iou=0.5,
                          imgsz=imgsz, tracker="bytetrack.yaml", verbose=False)[0]
        boxes = []
        if res.boxes is not None and res.boxes.id is not None:
            xyxyn = res.boxes.xyxyn.cpu().numpy()
            ids = res.boxes.id.int().cpu().numpy()
            confs = res.boxes.conf.cpu().numpy()
            for (x1, y1, x2, y2), tid, c in zip(xyxyn, ids, confs):
                boxes.append((int(tid), float(x1), float(y1), float(x2), float(y2), float(c)))
        for tid in collector.add(frame_idx, boxes):
            b = next(b for b in boxes if b[0] == tid)
            crops[tid] = crop_jpeg(frame, b[1:5])

        now = time.time()
        if on_progress and now - last_report > 3:
            last_report = now
            on_progress(min(0.99, frame_idx / max(total, 1)), collector.live_count(min_hits))
    cap.release()

    people, tid_to_person = collector.people(min_hits=min_hits, max_gap_frames=max_gap)
    return Analysis(fps=fps, stride=stride, width=width, height=height,
                    duration=(frame_idx + 1) / fps if frame_idx >= 0 else 0, frames_read=frame_idx + 1,
                    people=people, tid_to_person=tid_to_person, collector=collector, crops=crops,
                    seconds=time.time() - t0)


def crop_jpeg(frame, box) -> bytes:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box
    pw, ph = (x2 - x1) * 0.15, (y2 - y1) * 0.15          # a little margin around the person
    x1, x2 = int(max(0, (x1 - pw) * w)), int(min(w, (x2 + pw) * w))
    y1, y2 = int(max(0, (y1 - ph) * h)), int(min(h, (y2 + ph) * h))
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return b""
    scale = 256 / max(crop.shape[:2])
    if scale < 1:
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
