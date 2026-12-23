# Free Live Deployment Guide (Vercel + Render + Neon)

Deploy Support Desk **100% free** so you have a permanent live URL to put on your resume.

---

## Architecture in Production (All Free Tiers)
- **Frontend:** **Vercel** (Free Hobby tier — never sleeps)
- **Backend (`FastAPI`):** **Render** (Free Web Service using `backend/Dockerfile`)
- **Database (`PostgreSQL`):** **Neon** (Free permanent PostgreSQL — never expires)
- **AI (Optional):** **Groq Free API** (`llama-3.1-8b-instant`, \$0) or `AI_PROVIDER=mock`

---

## Step 1: Push Your Code to GitHub
```bash
git add .
git commit -m "Prepare Support Desk for free Vercel + Render + Neon deployment"
git push -u origin main
```
*(Make sure `.env` is NOT committed — `.gitignore` already excludes it.)*

---

## Step 2: Create a Free PostgreSQL Database on Neon
1. Go to [neon.tech](https://neon.tech) and sign in with GitHub (free, no credit card).
2. Create a project named `supportdesk`.
3. Copy the **Connection String** (looks like `postgresql://neondb_owner:...@ep-xxx.aws.neon.tech/neondb?sslmode=require`).

---

## Step 3: Deploy the Backend on Render (Free)
1. Go to [render.com](https://render.com) → **New +** → **Web Service** → connect your GitHub repo.
2. Settings:
   - **Root Directory:** `backend`
   - **Runtime:** `Docker`
   - **Instance Type:** `Free`
   - **Health Check Path:** `/health`
3. Add **Environment Variables**:
   - `DATABASE_URL` = *(paste your Neon connection string)*
   - `AUTH_SECRET` = *(any long random string)*
   - `CORS_ORIGINS` = `http://localhost:5173` *(you'll update this with your Vercel URL in Step 5)*
   - `AI_PROVIDER` = `mock` *(OR set `AI_PROVIDER=openai_compatible` and add a free `LLM_API_KEY` from [console.groq.com](https://console.groq.com))*
4. Click **Deploy Web Service** and copy your Render URL (e.g. `https://supportdesk-api.onrender.com`).
   - Verify `https://supportdesk-api.onrender.com/health` returns `{"status":"ok"}`.

---

## Step 4: Deploy the Frontend on Vercel (Free)
1. Go to [vercel.com](https://vercel.com) → **Add New Project** → import your GitHub repo.
2. Settings:
   - **Root Directory:** `frontend`
   - **Framework Preset:** `Vite`
3. Add **Environment Variable**:
   - `VITE_API_URL` = `https://supportdesk-api.onrender.com` *(your Render URL, no trailing slash)*
4. Click **Deploy** → copy your live Vercel link (e.g. `https://supportdesk-sahil.vercel.app`)!

---

## Step 5: Allow Your Vercel URL in Backend CORS
1. Go back to **Render** → your `supportdesk-api` service → **Environment**.
2. Update `CORS_ORIGINS` to:
   `https://supportdesk-sahil.vercel.app`
3. Save (Render auto-restarts in ~30s).

---

## Optional: Keep Render Awake for Resume Recruiters (Free)
Render's free backend spins down after 15 minutes of inactivity. To keep it warm:
1. Create a free monitor at [uptimerobot.com](https://uptimerobot.com) or [cron-job.org](https://cron-job.org).
2. Ping `https://supportdesk-api.onrender.com/health` every **10 minutes**.

---

## Demo Login Credentials (Auto-Seeded on Startup)
- **Admin:** `jordan@supportdesk.local` / `password123`
- **Project Lead:** `maya@supportdesk.local` / `password123`
- **Team Members:** `alex@supportdesk.local` / `password123` | `priya@supportdesk.local` / `password123`
