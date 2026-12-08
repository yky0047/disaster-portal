"""Turns raw tracker output into a count of *distinct people*.

The YOLO model finds a box around every person in every frame ("detections").
The ByteTrack tracker links boxes from frame to frame and gives each person a
track id, so one person seen in 100 frames is 100 detections but 1 track.

Trackers are not perfect on drone footage: when the camera swings or a person
is briefly hidden, the same person can come back with a new id. This module
cleans that up so the count is closer to the truth:

1. Very short tracks (a handful of frames) are usually false alarms -> dropped.
2. A track that starts shortly after another one ended, close to where that one
   ended, is treated as the same person -> merged.

Pure Python, no GPU or model needed, so it can be unit-tested anywhere.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RawTrack:
    tid: int
    first_f: int
    last_f: int
    hits: int = 0
    first_box: tuple = (0, 0, 0, 0)
    last_box: tuple = (0, 0, 0, 0)
    best_score: float = -1.0
    best_conf: float = 0.0
    cx_sum: float = 0.0
    cy_sum: float = 0.0


@dataclass
class Person:
    person_no: int
    tids: list = field(default_factory=list)
    first_f: int = 0
    last_f: int = 0
    hits: int = 0
    best_conf: float = 0.0
    best_tid: int = -1           # raw track whose crop is the best photo of this person
    cx: float = 0.5              # average position in the frame (0..1)
    cy: float = 0.5


class TrackCollector:
    """Feed it one processed frame at a time; ask it for people at the end."""

    def __init__(self):
        self.tracks: dict[int, RawTrack] = {}
        self.frames: list = []        # [(frame_idx, [(tid, x1, y1, x2, y2), ...]), ...]
        self.n_detections = 0

    def add(self, frame_idx: int, boxes: list) -> list:
        """boxes: [(tid, x1, y1, x2, y2, conf)] in 0..1 coordinates.
        Returns the tids whose best photo improved in this frame (crop them now)."""
        improved = []
        kept = []
        for tid, x1, y1, x2, y2, conf in boxes:
            self.n_detections += 1
            kept.append((tid, x1, y1, x2, y2))
            t = self.tracks.get(tid)
            box = (x1, y1, x2, y2)
            if t is None:
                t = RawTrack(tid=tid, first_f=frame_idx, last_f=frame_idx, first_box=box)
                self.tracks[tid] = t
            t.last_f = frame_idx
            t.last_box = box
            t.hits += 1
            t.cx_sum += (x1 + x2) / 2
            t.cy_sum += (y1 + y2) / 2
            area = max(0.0, (x2 - x1) * (y2 - y1))
            score = conf * (area ** 0.5)          # prefer confident AND large views
            if score > t.best_score:
                t.best_score = score
                t.best_conf = max(t.best_conf, conf)
                improved.append(tid)
            else:
                t.best_conf = max(t.best_conf, conf)
        self.frames.append((frame_idx, kept))
        return improved

    def live_count(self, min_hits: int) -> int:
        return sum(1 for t in self.tracks.values() if t.hits >= min_hits)

    def people(self, min_hits: int, max_gap_frames: int, max_jump: float = 1.5, min_jump: float = 0.02) -> tuple[list, dict]:
        """Merge broken tracks and drop short ones.

        min_hits:       a person must be boxed in at least this many processed frames
        max_gap_frames: two tracks can be joined if the gap between them is at most this
        max_jump:       ...and the second starts within this many box-widths of where
                        the first ended (or min_jump of the frame width, for tiny boxes)
        Returns (people sorted by first appearance, {raw tid: person_no}).
        """
        order = sorted(self.tracks.values(), key=lambda t: t.first_f)
        parent: dict[int, int] = {t.tid: t.tid for t in order}
        tail: dict[int, RawTrack] = {}       # group root -> its latest-ending track
        has_successor: set[int] = set()

        def root(tid):
            while parent[tid] != tid:
                parent[tid] = parent[parent[tid]]
                tid = parent[tid]
            return tid

        for b in order:
            best, best_d = None, None
            bx = ((b.first_box[0] + b.first_box[2]) / 2, (b.first_box[1] + b.first_box[3]) / 2)
            bw = max(b.first_box[2] - b.first_box[0], 1e-3)
            for r, a in tail.items():
                if a.tid in has_successor or a.last_f >= b.first_f:
                    continue
                if b.first_f - a.last_f > max_gap_frames:
                    continue
                ax = ((a.last_box[0] + a.last_box[2]) / 2, (a.last_box[1] + a.last_box[3]) / 2)
                aw = max(a.last_box[2] - a.last_box[0], 1e-3)
                d = ((ax[0] - bx[0]) ** 2 + (ax[1] - bx[1]) ** 2) ** 0.5
                if d <= max(max_jump * max(aw, bw), min_jump) and (best_d is None or d < best_d):
                    best, best_d = r, d
            if best is not None:
                has_successor.add(tail[best].tid)
                parent[b.tid] = best
                tail[best] = b
            else:
                tail[b.tid] = b

        groups: dict[int, list[RawTrack]] = {}
        for t in order:
            groups.setdefault(root(t.tid), []).append(t)

        people = []
        for members in groups.values():
            hits = sum(m.hits for m in members)
            if hits < min_hits:
                continue
            best = max(members, key=lambda m: m.best_score)
            people.append(Person(
                person_no=0,
                tids=[m.tid for m in members],
                first_f=min(m.first_f for m in members),
                last_f=max(m.last_f for m in members),
                hits=hits,
                best_conf=max(m.best_conf for m in members),
                best_tid=best.tid,
                cx=sum(m.cx_sum for m in members) / hits,
                cy=sum(m.cy_sum for m in members) / hits,
            ))
        people.sort(key=lambda p: (p.first_f, p.best_tid))
        tid_to_person = {}
        for i, p in enumerate(people, start=1):
            p.person_no = i
            for tid in p.tids:
                tid_to_person[tid] = i
        return people, tid_to_person

    def frames_json(self, tid_to_person: dict) -> list:
        """Per-frame boxes for the browser overlay, using person numbers, rounded."""
        out = []
        for f, boxes in self.frames:
            row = [[tid_to_person[tid], round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)]
                   for tid, x1, y1, x2, y2 in boxes if tid in tid_to_person]
            if row:
                out.append([f, row])
        return out


def offset_point(lat: float, lon: float, east_m: float, north_m: float) -> tuple[float, float]:
    """Move a lat/lon by some metres east and north (fine for distances under a few km)."""
    import math
    dlat = north_m / 111_320.0
    dlon = east_m / (111_320.0 * math.cos(math.radians(lat)))
    return lat + dlat, lon + dlon


def interpolate_track(samples: list, t: float) -> tuple:
    """samples: [(t_offset, lat, lon, heading)] sorted by t. Position of the drone at time t."""
    if not samples:
        return None
    if t <= samples[0][0]:
        return samples[0][1:]
    for (t0, la0, lo0, h0), (t1, la1, lo1, h1) in zip(samples, samples[1:]):
        if t0 <= t <= t1:
            k = 0 if t1 == t0 else (t - t0) / (t1 - t0)
            return la0 + (la1 - la0) * k, lo0 + (lo1 - lo0) * k, (h0 if h0 is not None else h1)
    return samples[-1][1:]


def person_ground_position(drone_lat, drone_lon, heading, cx, cy, person_no):
    """Rough spot on the ground under a person, from where they are in the frame.

    Assumes a camera looking down from ~100 m with a view about 90 m x 60 m wide.
    This is an approximation for the demo, not a survey-grade position.
    """
    import math
    right_m = (cx - 0.5) * 90.0
    ahead_m = (0.5 - cy) * 60.0
    h = math.radians(heading or 0.0)
    east = right_m * math.cos(h) + ahead_m * math.sin(h)
    north = -right_m * math.sin(h) + ahead_m * math.cos(h)
    # small fixed jitter so two people in the same spot don't hide each other on the map
    east += ((person_no * 37) % 11 - 5) * 1.5
    north += ((person_no * 53) % 11 - 5) * 1.5
    return offset_point(drone_lat, drone_lon, east, north)
