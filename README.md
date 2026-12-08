# Disaster Management Portal and Drone Interface

Drone footage in, rescue picture out. Each uploaded or live-recorded video (up to 1 minute) becomes a
drone (Drone 1, Drone 2, …). An AI finds people in it, counts **distinct people** (not just detections),
puts them on a satellite map, and adds them to one combined DATA view for the whole disaster.

DIT University, Dehradun · B.Tech CSE · Bikash Saikia, Jay Prakash Verma, Krishna Yadav,
Subas Chandra Verma, Tanmay Bisht.

**To put it online, follow [SETUP_GUIDE.md](SETUP_GUIDE.md).**

## What is where

| Folder | Runs on | What it does |
|---|---|---|
| `frontend/` | Vercel | Sign-in, MAIN (map, live RGB video with AI boxes, simulated thermal view, drone status), DATA (human, logistic, rescue numbers; people detected, newest first), upload and live recording |
| `backend/` | Render | API: sign-in and roles, drones, signed upload links to R2, telemetry, map layers, data, starts AI jobs. Creates the database tables on first start |
| `worker/` | Modal (GPU) | YOLO11 person detection + ByteTrack tracking; writes per-frame boxes, one photo per person, and people with map positions |
| `backend/schema.sql` | Supabase | Postgres + PostGIS tables |

To try the AI on your own computer without any cloud account: `cd worker && pip install ultralytics lap && python test_local.py some_video.mp4 --seconds 10` (slow without a GPU; saves a preview image with the boxes).

## Sign-in

| User | Password | Sees |
|---|---|---|
| `rescue` | `pass` | MAIN only (rescue operator) |
| `admin` | `pass` | MAIN and DATA (office administrator) |

The DATA endpoints refuse operators on the server too, not only by hiding the tab.

## Detections vs distinct people

- A **detection** is one box around one person in one analysed frame.
- A **person** is one track: the tracker follows the same person from frame to frame, so one person seen
  in 100 frames is 100 detections but 1 person.
- `worker/tracklogic.py` also cleans up the tracker: very short tracks (< ~0.5 s) are dropped as false
  alarms, and a track that restarts within 2 s near where another ended is merged back into it.
- Every 2nd frame is analysed (the tracker bridges the gap), at up to 1920 px so small people in aerial
  footage are found.
- People are counted per video. The same person seen by two different drones counts twice (matching people
  across different cameras is out of scope).

## What is real and what is simulated (for demonstration)

- **Real:** AI person detection and tracking, people counts, video storage, database, PostGIS area and
  distance calculations, phone GPS for live recordings.
- **Simulated:** map hazard areas, roads, shelters and rescue teams (random around each drone's spot near
  DIT University); drone flight paths for uploaded videos; the thermal view (a colour filter on the RGB
  video with people shown hot); altitude/battery where the phone does not report them; DATA numbers like
  deceased or property damage (typed in by the administrator — an AI cannot tell these from video).

## Saving GPU credit

Only the Modal worker uses paid GPU time. It shuts down 10 s after each video. Re-uploading the same file
reuses the saved result (matched by a SHA-256 fingerprint) without uploading or using the GPU.
