# Setup guide — putting the Disaster Management Portal online

You do this once. It takes about 45 minutes. You never need to write code: you copy
keys from one website into another, and run a few commands that are given to you exactly.

**Golden rule for keys and passwords:** paste them only into the websites named below
(Render, Modal). Never into the code, GitHub, or a chat.

Keep a private note open (for example Apple Notes) and collect these 7 values as you go:

| # | Name | Where it comes from |
|---|------|---------------------|
| 1 | `DATABASE_URL` | Supabase (step 1) |
| 2 | `R2_ACCOUNT_ID` | Cloudflare (step 2) |
| 3 | `R2_ACCESS_KEY_ID` | Cloudflare (step 2) |
| 4 | `R2_SECRET_ACCESS_KEY` | Cloudflare (step 2) |
| 5 | `WORKER_SHARED_SECRET` | You make it up (step 3) |
| 6 | `MODAL_START_URL` | Modal (step 4) |
| 7 | Render website address | Render (step 6) |

---

## How the pieces fit

```
Phone / laptop browser  ──►  Vercel (the website: login, MAIN, DATA)
        │  video file goes straight to ──►  Cloudflare R2 (video storage)
        ▼
Render (backend API: login, drones, map, data)  ──►  Supabase (database + PostGIS)
        │  "please analyse video 12"
        ▼
Modal (GPU: YOLO finds people, tracking counts distinct people) ──► writes results to Supabase + R2
```

---

## Step 1 — Supabase: get the database address

1. Open your project at supabase.com.
2. Click the **Connect** button at the top of the page.
3. Choose **Connection string**, type **URI**, and pick **Session pooler** (not "Direct
   connection": Render and Modal can't reach that one).
4. Copy the line. It looks like
   `postgresql://postgres.abcdefgh:[YOUR-PASSWORD]@aws-0-ap-south-1.pooler.supabase.com:5432/postgres`
5. Replace `[YOUR-PASSWORD]` (including the square brackets) with the database password you saved
   when you created the project. → this is **value 1, `DATABASE_URL`**.

   If your password contains `@ : / ? #` characters, it's easier to reset it
   (Project Settings → Database → Reset database password) to one with only letters and numbers.

You do **not** need to create any tables: the backend creates them the first time it starts.

## Step 2 — Cloudflare R2: keys + allow the website to use the bucket

**Keys**
1. Cloudflare dashboard → **R2 Object Storage** → **Manage API tokens** (right side) → **Create API token**.
2. Permissions: **Object Read & Write**. Specify bucket: **disaster-videos**. Create.
3. Copy **Access Key ID** → value 3, and **Secret Access Key** → value 4 (shown only once!).
4. Your **Account ID** is shown on the R2 overview page (right side) → value 2.

**CORS (lets the browser upload videos and play them with the AI boxes)**
1. R2 → **disaster-videos** → **Settings** → **CORS Policy** → **Add CORS policy** / **Edit**.
2. Delete what is there and paste exactly this, then Save:

```json
[
  {
    "AllowedOrigins": ["*"],
    "AllowedMethods": ["GET", "PUT", "HEAD"],
    "AllowedHeaders": ["*"],
    "ExposeHeaders": ["ETag", "Content-Length", "Content-Range"],
    "MaxAgeSeconds": 3600
  }
]
```

(The video files stay private: the website only gets short-lived signed links.)

## Step 3 — make up a shared secret

This is a password the backend uses to prove to Modal that it's really yours.
Open the **Terminal** app on your Mac and paste:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Copy the line it prints → **value 5, `WORKER_SHARED_SECRET`**.

## Step 4 — Modal: deploy the AI detector

**4a. Spending limit first (so you can never be charged by surprise).** modal.com → Settings →
Usage & Billing → set a workspace budget/spend limit. (Adding a card normally raises the free
credit to $30/month; the limit still protects you.)

**4b. The secret.** modal.com → **Secrets** → **Create new secret** → **Custom**. Name it exactly
`disaster-secrets` and add these 6 keys with your values:

```
DATABASE_URL           = value 1
R2_ACCOUNT_ID          = value 2
R2_ACCESS_KEY_ID       = value 3
R2_SECRET_ACCESS_KEY   = value 4
R2_BUCKET              = disaster-videos
WORKER_SHARED_SECRET   = value 5
```

**4c. Deploy.** In Terminal, paste these one at a time:

```bash
pip3 install --upgrade modal
python3 -m modal setup
```

(The second command opens your browser to log in to Modal; approve it.)

```bash
cd ~/PyCharm-Workspace/disaster-portal/worker
python3 -m modal deploy modal_app.py
```

The first deploy takes 3–6 minutes (it builds a machine image with YOLO inside). At the end it
prints a web address ending in **`-start.modal.run`** → **value 6, `MODAL_START_URL`**.

Deploying costs nothing: the GPU only runs while a video is being analysed.

## Step 5 — GitHub: upload the code

1. github.com → **New repository** → name `disaster-portal` → Private is fine → **Create**
   (don't add a README).
2. In Terminal (replace `YOUR-GITHUB-NAME`):

```bash
cd ~/PyCharm-Workspace/disaster-portal
git init -b main
git add .
git commit -m "Disaster Management Portal"
git remote add origin https://github.com/YOUR-GITHUB-NAME/disaster-portal.git
git push -u origin main
```

If it asks you to log in, the easiest way is to install **GitHub Desktop**, sign in, then
File → Add local repository → choose the `disaster-portal` folder → **Publish**.

## Step 6 — Render: start the backend

1. render.com → **New** → **Blueprint** → connect GitHub → choose `disaster-portal`.
2. Render reads `render.yaml` and asks for the secret values. Fill in:
   `DATABASE_URL` (1), `R2_ACCOUNT_ID` (2), `R2_ACCESS_KEY_ID` (3), `R2_SECRET_ACCESS_KEY` (4),
   `MODAL_START_URL` (6), `WORKER_SHARED_SECRET` (5). (`JWT_SECRET` is generated automatically.)
3. **Apply**. Wait for "Live" (3–5 min). Copy the address at the top, like
   `https://disaster-portal-api.onrender.com` → **value 7**.
4. Check it: open `value 7` + `/api/health` in your browser. You should see
   `"database": true, "storage_configured": true, "ai_configured": true`.

## Step 7 — point the website at the backend

Open `frontend/js/config.js` and change the one address to **value 7**. Then in Terminal:

```bash
cd ~/PyCharm-Workspace/disaster-portal
git commit -am "Backend address" && git push
```

## Step 8 — Vercel: publish the website

1. vercel.com → **Add New… → Project** → import `disaster-portal`.
2. **Root Directory:** click Edit → choose `frontend`. Framework preset: **Other**. No build command.
3. **Deploy**. You get an address like `https://disaster-portal-xyz.vercel.app`. That's your app!

## Step 9 — try it

- Sign in as **admin / pass** (MAIN + DATA) or **rescue / pass** (MAIN only).
- **Upload video** → pick one of your sample mp4s (≤ 1 minute). It becomes Drone 1; the AI starts
  (first run: ~30–60 s for the GPU to wake, then ~1–2 min of analysis). Boxes appear on the video,
  people appear on the map and in DATA.
- **Record live video** on your phone (open the Vercel address on the phone; allow camera +
  location). Each minute becomes the next drone automatically if the tick-box is on.
- Uploading the *same* file again reuses the earlier result instantly — no GPU cost. Handy for demos.
- DATA → **Reset demo** clears drones and people (your typed numbers and saved AI results stay).

## If something goes wrong

| What you see | Likely cause |
|---|---|
| "Waking up the server" for ~1 min | Render free plan sleeps after 15 min idle. Normal. Open the site a minute before presenting. |
| Upload fails | R2 CORS policy (step 2) not saved, or R2 keys wrong on Render. |
| Drone status "Failed: Could not start AI" | `MODAL_START_URL` or `WORKER_SHARED_SECRET` differ between Render and Modal. |
| Drone status "Failed: …" with a database message | `DATABASE_URL` in the Modal secret is wrong (use the Session pooler line). |
| Thermal view shows a CORS message | R2 CORS policy (step 2). |
| `/api/health` shows `"database": false` | `DATABASE_URL` on Render is wrong, or the Supabase project is paused (free projects pause after a week of no use: open supabase.com and press Restore). |
| A `.mov` from an iPhone won't play in Chrome on Windows | That browser can't play iPhone (HEVC) video; use Safari/Chrome on Mac, or export as mp4. |
