-- Disaster Management Portal: database schema (Supabase Postgres + PostGIS)
-- The backend runs this automatically on start-up. Every statement is safe to run
-- again: it only creates what is missing.

create extension if not exists postgis with schema extensions;
set search_path to public, extensions;

-- Who can sign in. role: 'operator' sees MAIN only, 'admin' sees MAIN and DATA.
create table if not exists users (
    id            serial primary key,
    username      text unique not null,
    password_hash text not null,
    role          text not null check (role in ('operator', 'admin')),
    created_at    timestamptz not null default now()
);

-- One disaster event. Everything else belongs to it.
create table if not exists incidents (
    id          serial primary key,
    name        text not null,
    created_at  timestamptz not null default now(),
    center      geometry(Point, 4326) not null
);

-- Drone 1, Drone 2, ... : one per uploaded or recorded video.
create table if not exists drones (
    id           serial primary key,
    incident_id  int not null references incidents(id) on delete cascade,
    number       int not null,
    name         text not null,
    source       text not null check (source in ('upload', 'live')),
    home         geometry(Point, 4326) not null,      -- centre of this drone's area
    created_at   timestamptz not null default now(),
    unique (incident_id, number)
);

-- The footage each drone sent.
create table if not exists videos (
    id             serial primary key,
    drone_id       int not null references drones(id) on delete cascade,
    r2_key         text not null,
    filename       text,
    content_type   text,
    size_bytes     bigint,
    content_hash   text,                -- SHA-256, so the same file is never processed twice
    recorded_at    timestamptz not null default now(),
    status         text not null default 'waiting_upload'
                   check (status in ('waiting_upload', 'queued', 'processing', 'done', 'failed')),
    progress       real not null default 0,      -- 0..1
    live_people    int  not null default 0,      -- distinct people found so far (while processing)
    n_detections   int  not null default 0,      -- every box in every frame
    n_people       int  not null default 0,      -- distinct tracked people
    fps            real,
    width          int,
    height         int,
    duration_s     real,
    frame_stride   int,
    boxes_key      text,                -- R2 key of per-frame boxes JSON
    error          text,
    created_at     timestamptz not null default now(),
    processed_at   timestamptz
);
create index if not exists videos_hash_idx on videos (content_hash) where status = 'done';

-- Drone telemetry: one row per second. From the phone's sensors (live) or simulated (upload).
create table if not exists telemetry (
    id          bigserial primary key,
    drone_id    int not null references drones(id) on delete cascade,
    t_offset    real not null,               -- seconds from start of the drone's video
    ts          timestamptz not null default now(),
    geom        geometry(Point, 4326) not null,
    alt_m       real,
    heading     real,
    speed_mps   real,
    battery     real,                         -- 0..100
    source      text not null check (source in ('phone', 'simulated'))
);
create index if not exists telemetry_drone_idx on telemetry (drone_id, t_offset);

-- Distinct people found by the tracker. One row = one person (however many frames they appear in).
create table if not exists people (
    id            serial primary key,
    video_id      int not null references videos(id) on delete cascade,
    drone_id      int not null references drones(id) on delete cascade,
    person_no     int not null,               -- 1..N within the video, matches the box labels
    first_t       real not null,              -- seconds into the video
    last_t        real not null,
    n_detections  int not null,               -- frames this person was boxed in
    best_conf     real not null,
    cx            real not null default 0.5,  -- average position in the frame (0..1)
    cy            real not null default 0.5,
    crop_key      text,                       -- R2 key of a cropped photo
    geom          geometry(Point, 4326) not null,
    detected_at   timestamptz not null,       -- time of the latest sighting
    status        text not null default 'Waiting'
                  check (status in ('Waiting', 'In progress', 'Rescued', 'Hospitalised', 'Deceased')),
    created_at    timestamptz not null default now()
);
create index if not exists people_detected_idx on people (detected_at desc);
create index if not exists people_geom_idx on people using gist (geom);

-- Map features: hazard zones, flooded areas, roads, shelters, rescue teams ...
create table if not exists hazards (
    id          serial primary key,
    incident_id int not null references incidents(id) on delete cascade,
    drone_id    int references drones(id) on delete cascade,
    kind        text not null check (kind in ('hazard_zone', 'flooded_area', 'landslide_area', 'fire',
                                              'blocked_road', 'available_road', 'shelter', 'rescue_team')),
    label       text,
    geom        geometry(Geometry, 4326) not null,
    created_at  timestamptz not null default now()
);
create index if not exists hazards_geom_idx on hazards using gist (geom);

-- Numbers on the DATA page that a person types in (an AI can't tell these from video).
create table if not exists metrics (
    key         text primary key,
    category    text not null check (category in ('human', 'logistic', 'rescue')),
    label       text not null,
    value       numeric not null default 0,
    unit        text,
    sort        int not null default 0,
    updated_at  timestamptz not null default now()
);

-- Results of every video ever processed, by file fingerprint. Re-uploading the same
-- file (for example a sample video in a demo) reuses these: no upload, no GPU time.
-- Kept even when the demo is reset.
create table if not exists video_cache (
    content_hash  text primary key,
    r2_key        text not null,
    boxes_key     text not null,
    fps           real, width int, height int, duration_s real, frame_stride int,
    n_detections  int not null,
    n_people      int not null,
    people        jsonb not null,      -- [{person_no, first_t, last_t, n_detections, best_conf, cx, cy, crop_key}]
    created_at    timestamptz not null default now()
);
