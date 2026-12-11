# lead BDE Voice Caller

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


