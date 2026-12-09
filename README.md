# Zodiac BDE Voice Caller

Single-admin outreach console for **Zodiac HR Consultants**:
- **Frontend**: React + Vite + TypeScript (dark 2027 UI, Zodiac gold accent)
- **Backend**: FastAPI + LangGraph + Sarvam Voice Agents + Supabase
- **WhatsApp**: Internal `whatsapp-web.js` service with persistent session & 12s rate guard
- **Hosting**: AWS Lightsail (Ubuntu 24.04, 2 GB RAM + 2 GB swap) with Docker Compose + Nginx

---

## 1. First-Time Supabase Setup (Required)

1. Open **Supabase Dashboard → SQL Editor** and execute [supabase/setup_permissions_and_seed.sql](supabase/setup_permissions_and_seed.sql).
   - Grants `service_role` privileges on `public.*` tables.
   - Seeds default `settings` and `message_templates`.
2. Create the first Admin user in **Supabase Dashboard → Authentication → Users → Add user** (auto-confirm enabled), copy its UUID, and run:
   ```sql
   INSERT INTO public.app_users (id, full_name, role, active)
   VALUES ('<AUTH_USER_UUID>', 'Sanket Patil', 'admin', true);
   ```

---

## 2. Local Development

```bash
# Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# Frontend (in another terminal)
cd frontend
npm install
npm run dev
```

Or run the entire stack with Docker:
```bash
docker compose up --build
```

---

## 3. Lightsail Production Deployment (`https://sanketpatil.duckdns.org`)

1. SSH into Lightsail (`13.54.75.94`), pull the repo, and create `.env` from `.env.example` with production values (`PUBLIC_URL=https://sanketpatil.duckdns.org`).
2. Merge [nginx/sanketpatil.duckdns.org.conf](nginx/sanketpatil.duckdns.org.conf) into `/etc/nginx/sites-available/sanketpatil.duckdns.org` inside the existing Certbot `443` `server` block:
   ```bash
   sudo nginx -t && sudo systemctl reload nginx
   ```
3. Build and start containers:
   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   ```
4. View logs:
   ```bash
   docker compose -f docker-compose.prod.yml logs -f --tail=100
   ```
5. Enable Docker on boot (containers use `restart: unless-stopped`):
   ```bash
   sudo systemctl enable docker
   ```

---

## 4. Manual Test Checklist (Prompt 12)

1. **Login**: Open `/login`, confirm no sign-up route exists, sign in with the seeded admin email/password.
2. **User Creation**: Open `/users`, create a test user, deactivate and re-activate them; verify deactivated users are blocked on `/api/me`.
3. **Batch Sheet Parsing**: Open `/batch`, paste 5 leads including 1 invalid phone/missing name and 1 number present in `do_not_call`. Verify errors/DNC badges appear, skip the bad row, export CSV & PDF.
4. **Real Calls (2 leads)**: Click **Start Batch** for 2 friendly numbers. Watch `/run/:batchId` transition `queued → dialing → in_progress → completed`.
5. **Webhook, Transcript & Recording**: After Sarvam calls finish, open `/calls/:callId` and verify status, outcome note, transcript turns, and signed audio playback.
6. **History & Master Sheet**: Open `/history`, test all 8 outcome category filters, switch to **Master Leads Sheet**, and download CSV & PDF.
7. **Follow-ups (Approval & Auto)**:
   - In `approval` mode, inspect `/history?tab=approvals`, edit a draft, click **Approve & Send**, verify email arrives via SMTP and WhatsApp sends via `/whatsapp`.
   - Switch `followup_mode` to `auto` in `/settings`, trigger another call, and verify automatic sending with `do_not_call` leads strictly skipped.
8. **WhatsApp Persistence**: Scan QR on `/whatsapp`, restart with `docker compose -f docker-compose.prod.yml restart whatsapp`, verify session reconnects without rescanning.
9. **Stop Mid-Run**: Start a 5-lead batch and click **Stop Batch**; verify queued leads are halted immediately.

