# Docker Flow: How Twick's Containers Work & What to Run When

Twick has two deployment profiles:

| Profile | Files | Purpose |
|---|---|---|
| **Development** | `Dockerfile`, `docker-compose.yml` | Django `runserver`, PostgreSQL, RustFS |
| **Production-like** | `Dockerfile.prod`, `docker-compose.prod.yml` | Gunicorn, Nginx, PostgreSQL, RustFS, Redis |

## Services

| Service | Image | Responsibility |
|---|---|---|
| `web` | built from `Dockerfile(.prod)` | Django application |
| `db` | `postgres:16-alpine` | Persistent relational database |
| `rustfs` | `rustfs/rustfs:latest` | S3-compatible object storage for uploads |
| `nginx` | `nginx:alpine` (prod only) | Reverse proxy + static/media serving |
| `redis` | `redis:7-alpine` (prod only) | Reserved for caching/sessions |

Ports used by default:

- Django: http://localhost:8500 → container `:8000`
- PostgreSQL: `localhost:5432`
- RustFS S3 API: `localhost:9000` (`S3_API_PORT`)
- RustFS console: `localhost:9001` (`S3_CONSOLE_PORT`)

If another project already owns 9000/9001, override the host ports in `.env`.
The repository's local `.env` uses 9002/9003 for that reason.

## Startup Flow (Development)

```
docker compose up -d --build
              │
              ▼
docker-compose.yml
   │
   ├── db: healthcheck pg_isready
   ├── rustfs: healthcheck /health/live
   └── web: build image, wait for both services to be healthy
              │
              ▼
        start.sh
        1. wait for PostgreSQL
        2. python manage.py migrate
        3. python manage.py seed_demo_data
        4. python manage.py collectstatic
        5. python manage.py runserver
```

Migrations and demo seeding live in `start.sh`, **not** the Dockerfile. An image
is a static build artifact; database state belongs to runtime.

`seed_demo_data` is idempotent. It loads `tweet/fixtures/demo_data.json`, repairs
derived relations, creates the demo account, and uploads any missing files from
`demo_media/` to the configured storage backend.

## Startup Flow (Production-like)

```
docker compose -f docker-compose.prod.yml up -d --build
              │
              ▼
        start.prod.sh
        1. wait for PostgreSQL
        2. python manage.py migrate --noinput
        3. python manage.py seed_demo_data
        4. python manage.py collectstatic --noinput
        5. exec gunicorn twick.wsgi:application
```

Nginx listens on port 80, proxies application requests to `web:8000`, and serves
collected static files from `/var/www/static`.

## Media storage

With `S3_ENDPOINT_URL` set, Django stores every uploaded image/video in RustFS
through `twick/storage.py`. Without it, Django uses local `media/`.

Vercel cannot run the RustFS or PostgreSQL containers. For Vercel, use an
external database (`DATABASE_URL`) and an external S3-compatible bucket. If no
database is configured, Vercel falls back to SQLite in `/tmp` and re-seeds on
each cold start through `twick/middleware.py`.

## Dev vs Prod

| Aspect | Dev | Prod |
|---|---|---|
| Server | `runserver` (hot reload) | Gunicorn |
| Image | Single-stage | Multi-stage, build tools discarded |
| Web layer | Direct `:8500` access | Nginx on `:80` |
| Database | PostgreSQL container | PostgreSQL container / external |
| Object storage | RustFS container | RustFS or external S3 |
| Demo data | Seeded on every start | Seeded on every start |
| Debug | `DEBUG=1` | `DEBUG=0` |

## Command Guide

### Daily development

```bash
docker compose up -d --build
docker compose down
docker compose restart web
docker compose logs -f web
docker compose ps
```

App: http://localhost:8500 · Admin: http://localhost:8500/admin/

### Local debugging without the web container

```bat
start_with_debug.bat
```

This starts PostgreSQL, waits for readiness, runs migrations and
`seed_demo_data`, then runs Django natively on http://127.0.0.1:8000.

### After changing models

```bash
docker compose exec web python manage.py makemigrations
docker compose exec web python manage.py migrate
docker compose restart web
```

### Database access

```bash
docker compose exec db psql -U twick_user -d twick
docker compose exec db pg_dump -U twick_user twick > backup.sql
```

### Demo data

```bash
docker compose exec web python manage.py seed_demo_data
docker compose exec web python manage.py seed_demo_data --skip-media
```

Demo login: `demo` / `twickdemo`. Disable automatic seeding with
`SEED_DEMO_DATA=0`.

### Production-like run

```bash
docker compose -f docker-compose.prod.yml --env-file .env up -d --build
```

### Vercel

```bash
vercel
```

Set at minimum:

```env
DATABASE_URL=postgresql://...
S3_ENDPOINT_URL=https://...
S3_BUCKET=twick-media
S3_ACCESS_KEY=...
S3_SECRET_KEY=...
S3_PUBLIC_DOMAIN=...
S3_PUBLIC_PROTOCOL=https:
```

Vercel automatically runs `collectstatic` and serves static files from its CDN.
The demo fixture is loaded on the first request of each fresh function instance.

### Full reset (⚠️ destroys all data)

```bash
docker compose down -v
docker compose up -d --build
```

This also removes the `s3data` volume, so uploaded media is deleted.
