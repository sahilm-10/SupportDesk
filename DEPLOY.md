# Free Live Deployment Guide (1-Click Render + Neon — No Vercel Needed)

Deploy both the **Backend (`supportdesk-api`)** and **Frontend (`supportdesk-ui`)** 100% free on **Render** using **Neon** for PostgreSQL, so you get a permanent live link for your resume.

---

## Step 1: Push Latest Changes to GitHub
```bash
git add .
git commit -m "Enable 1-click Render Blueprint for frontend and backend"
git push origin main
```

---

## Step 2: Copy Your Neon Database Connection String
1. In the **Neon Console** (`console.neon.tech`), open your project.
2. Click **Connect** → select **Connection string** → copy it (`postgresql://neondb_owner:...@ep-...neon.tech/neondb?sslmode=require`).

---

## Step 3: Deploy Everything in 1 Click on Render
1. Open this Blueprint URL in your browser (sign in with GitHub if prompted):
   **`https://render.com/deploy?repo=https://github.com/sahilm-10/SupportDesk`**
2. Render automatically detects [render.yaml](file:///Users/sahil/Desktop/SupportDesk/render.yaml) and creates both:
   - **`supportdesk-api`** (Free Docker backend, wired to your frontend CORS automatically)
   - **`supportdesk-ui`** (Free Static Site frontend, wired to your backend URL automatically)
3. When prompted for env vars:
   - **`DATABASE_URL`**: paste your Neon connection string.
   - **`LLM_API_KEY`**: leave blank if using `AI_PROVIDER=mock`, or paste a free Groq key from [console.groq.com](https://console.groq.com) and change `AI_PROVIDER` to `openai_compatible`.
4. Click **Deploy Blueprint**!
5. Once finished, open **`supportdesk-ui`** → copy its `https://supportdesk-ui-xxxx.onrender.com` URL and paste it onto your resume!

---

## Optional: Keep the Free Backend Warm for Recruiters
Render's free backend sleeps after 15 minutes of inactivity (~30s wake-up). To keep it instant:
1. Sign up free at [uptimerobot.com](https://uptimerobot.com) or [cron-job.org](https://cron-job.org).
2. Ping `https://<your-supportdesk-api>.onrender.com/health` every **10 minutes**.

---

## Demo Login Credentials (Auto-Seeded on Startup)
- **Admin:** `jordan@supportdesk.local` / `password123`
- **Project Lead:** `maya@supportdesk.local` / `password123`
- **Team Members:** `alex@supportdesk.local` / `password123` | `priya@supportdesk.local` / `password123`
