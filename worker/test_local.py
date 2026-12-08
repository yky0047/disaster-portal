"""Try the AI on your own computer, no cloud needed (slow without a GPU).

    pip install ultralytics lap
    python test_local.py my_video.mp4 --seconds 10

Prints detections vs distinct people and saves my_video.preview.jpg with the boxes drawn.
"""
import argparse
import json
import sys

import cv2
from ultralytics import YOLO

from detector import analyse_video

ap = argparse.ArgumentParser()
ap.add_argument("videos", nargs="+")
ap.add_argument("--seconds", type=float, default=60)
ap.add_argument("--model", default="yolo11s.pt")
args = ap.parse_args()

for path in args.videos:
    model = YOLO(args.model)          # fresh model = fresh tracker for each video
    r = analyse_video(path, model, max_seconds=args.seconds,
                      on_progress=lambda p, n: print(f"  {p * 100:4.0f}%  {n} people so far", file=sys.stderr))
    frames = r.collector.frames_json(r.tid_to_person)
    print(json.dumps({
        "video": path, "seconds_analysed": round(r.duration, 1), "fps": round(r.fps, 2), "size": f"{r.width}x{r.height}",
        "frames_analysed": len(r.collector.frames), "raw_tracks": len(r.collector.tracks),
        "detections_of_people": sum(p.hits for p in r.people), "all_detections": r.collector.n_detections,
        "distinct_people": len(r.people), "time_s": round(r.seconds, 1),
        "boxes_json_kb": round(len(json.dumps(frames, separators=(',', ':'))) / 1024, 1)}))
    # preview: the frame with the most people, boxes drawn
    if frames:
        f, boxes = max(frames, key=lambda x: len(x[1]))
        cap = cv2.VideoCapture(path)
        cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        ok, img = cap.read()
        if ok:
            h, w = img.shape[:2]
            t = max(2, w // 640)
            for pno, x1, y1, x2, y2 in boxes:
                cv2.rectangle(img, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)), (40, 40, 240), t)
                cv2.putText(img, f"#{pno}", (int(x1 * w), int(y1 * h) - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.4 * t, (40, 40, 240), t)
            out = path.rsplit(".", 1)[0] + ".preview.jpg"
            cv2.imwrite(out, cv2.resize(img, (1280, int(1280 * h / w))))
            print("  preview:", out, file=sys.stderr)
