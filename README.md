# LCO Desk

Billing, collection and field-staff app for cable TV and broadband operators (LCOs) in India.
Website: https://lcodesk.in · API: https://api.lcodesk.in

Levels: platform admin → distributor → operator (owner) → manager / collection agent / technician.
Customers have their own app to see bills, pay online and raise complaints.

## What's in this repo

| Folder | What |
|---|---|
| `src/` | Operator, staff, customer and superadmin app: React 18 + TypeScript + Vite + Zustand + Tailwind + i18next (installable PWA) |
| `public/` | App icons, manifest, push service worker, translations (`public/locales/*.json`), import templates |
| `site/` | Public website (home, features, pricing, tour, legal), built by `scripts/build-site.mjs` into static pages in 6 languages |
| `backend/` | Django 5.2 + Django REST Framework + SimpleJWT + PostgreSQL, scheduler for bills, SMS and WhatsApp |
| `scripts/` | Website build, translation check (`check-locales.mjs`), frontend deploy to S3 (`deploy-frontend.ps1`) |

Languages: English, Tamil, Hindi, Telugu, Kannada, Malayalam.

## Run on your laptop

Backend (terminal 1):
```bash
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
DJANGO_DEBUG=true python manage.py migrate
DJANGO_DEBUG=true python manage.py seed_demo
DJANGO_DEBUG=true python manage.py runserver 8000
```

Frontend (terminal 2, repo root), with `.env.local`:
```
VITE_USE_MOCK_API=false
VITE_API_BASE_URL=/api
```
```bash
npm install
npm run dev
```
Vite sends `/api` to Django on port 8000.

Demo mode without the backend: set `VITE_USE_MOCK_API=true` (sample data in the browser only).

## Checks (CI runs these on every push)

```bash
npm run build                      # tsc + app build + website build
node scripts/check-locales.mjs     # every text in all 6 languages
cd backend && DJANGO_DEBUG=true python manage.py test
```

## Deploy

- Frontend and website: `.\scripts\deploy-frontend.ps1` (builds, then uploads to the S3 bucket behind Cloudflare)
- Backend: `DEPLOY_AWS.md` (EC2 + Docker Compose, `backend/docker-compose.aws.yml`)
- Backend details, SMS, WhatsApp, payments and backups: `backend/README.md` and `backend/docs/`

Secrets live only in the server `backend/.env`. Never commit `.env` files or keys.

Rules for changes (tenant isolation, payments, SMS, languages): `CLAUDE.md`.
