# Twick — An Open-Source Social Media Platform

A Twitter-style microblogging platform built with **Django 5**, fully containerized with **Docker + PostgreSQL**.

Twick lets users post tweets, like and comment, follow other users, exchange direct messages, get real-time notifications, and discover content through hashtags, trending topics, and search — all in a responsive, mobile-first UI.

## Features

- 📝 **Tweets** — create, edit, delete; threaded replies
- ❤️ **Engagement** — likes, comments, retweet-style sharing
- 👥 **Social graph** — follow / unfollow, personalized feed
- 💬 **Direct messages** — private conversations with file/image sharing
- 🔔 **Notifications** — real-time alerts for likes, comments, follows
- #️⃣ **Discovery** — hashtag support, trending topics, full-text search
- 🖼️ **Profiles** — avatars, cover photos, bio
- 🗄️ **Object storage** — images and videos uploaded to an S3-compatible RustFS bucket
- 🐳 **One-command deployment** — Docker Compose with health-checked startup ordering

## Quick Start

> **Prerequisite:** [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed and running.

```bash
# 1. Create your env config from the template
cp .env.example .env          # Windows: Copy-Item .env.example .env

# 2. Build & start everything (Postgres starts first, Django waits for it)
docker compose up -d --build

# 3. Open the app
#    Web:   http://localhost:8500
#    Admin: http://localhost:8500/admin/
```

Migrations run automatically on container startup. Data persists across restarts in the `postgres_data` volume.

### Media storage (RustFS)

The stack includes a RustFS container (`rustfs/rustfs:latest`), an S3-compatible
object store. Django uploads every image/video (tweets, avatars, covers, DM
attachments, group avatars) to the `twick-media` bucket instead of the local
`media/` directory.

- **S3 API:** http://localhost:9000 (`S3_API_PORT`, default `9000`)
- **Console:** http://localhost:9001 (`S3_CONSOLE_PORT`, default `9001`)
- **Bucket:** `twick-media`, created automatically on the first upload

The bucket is public-read so plain `<img>`/`<video>` tags work. Set
`S3_QUERYSTRING_AUTH=1` if you want signed URLs instead (you will then also need
a publicly reachable storage endpoint; the default `S3_PUBLIC_DOMAIN` assumes a
public bucket).

If another stack already owns ports 9000/9001, set `S3_API_PORT`,
`S3_CONSOLE_PORT`, and `S3_PUBLIC_DOMAIN` in `.env` (the repository's local
`.env` uses 9002/9003 for that reason).

### Demo data is restored on every start

The showcase database is committed as a normal Django fixture:

- `tweet/fixtures/demo_data.json` — users, profiles, tweets, comments, hashtags,
  conversations, messages, notifications, etc.
- `demo_media/` — the images/videos/PDFs referenced by that fixture.

`start.sh` / `start.prod.sh` run `python manage.py seed_demo_data` after every
migration. The command is idempotent: it updates fixture rows, creates missing
profiles, repairs follow/hashtag relations, uploads any missing media to the
configured storage, and creates a demo admin account.

```text
demo / twickdemo          (superuser)
karan / twickdemo         (original showcase users also use twickdemo)
karan_patel / twickdemo
omkar_sahasrabuddhe / twickdemo
testuser / twickdemo
KaranPatel / twickdemo
ansh_jayswal / twickdemo
```

Override with `DEMO_ADMIN_USERNAME`, `DEMO_ADMIN_PASSWORD`,
`DEMO_ADMIN_EMAIL`, or disable demo seeding with `SEED_DEMO_DATA=0`. Set
`DEMO_RESET_PASSWORDS=1` to reset fixture users to `DEMO_USER_PASSWORD` at
startup (useful if you changed a password during a demo).

### Vercel

Vercel cannot run the Postgres or RustFS containers, and its filesystem is
stateless. The project includes `vercel.json` and a Vercel-aware settings path:

1. Add an external database (Vercel Postgres, Neon, Supabase, …) and set
   `DATABASE_URL` in the Vercel project.
2. Add any S3-compatible bucket (RustFS, Cloudflare R2, AWS S3, …) and set
   `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, and
   `S3_PUBLIC_DOMAIN`.
3. Deploy the repository. Vercel detects `manage.py` / `twick/wsgi.py`, runs
   `collectstatic`, and serves static files from its CDN.

If `DATABASE_URL` is absent on Vercel, the app falls back to SQLite under
`/tmp/twick/db.sqlite3`. That database disappears with a cold start, so
`DemoSeedMiddleware` runs migrations + the fixture loader again on the next
cold start. This is what makes the demo survive Vercel's stateless model, but
an external `DATABASE_URL` is strongly recommended for real use.

### Checking if Docker & the app are running

```bash
docker info          # prints system info → Docker engine is running (error → start Docker Desktop)
docker compose ps    # both containers "Up ... (healthy)" → app is live
```

If Docker Desktop isn't started:

```powershell
Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"   # wait ~30s, re-check with docker info
```

### Day-to-day commands

```bash
docker compose up -d --build     # build + start everything (first time / after code changes)
docker compose up -d             # start already-built containers
docker compose restart web       # restart app after config/model changes
docker compose logs -f web       # watch Django output/errors
docker compose ps                # status incl. health
docker compose down              # stop everything (data is kept)
```

> **Data safety:** stopping/removing containers never deletes data — it lives in the `postgres_data` volume. Only `docker compose down -v` destroys it. Use `down -v` only when you want a truly fresh database.

### Local development (without the web container)

```bat
start_with_debug.bat
```

This boots only the Postgres container, waits for it to accept connections, applies migrations, then runs Django's dev server locally on `http://127.0.0.1:8000`.

## Architecture

```
┌──────────────────────┐      ┌───────────────────────────┐
│  twick_postgres      │◄─────│  twick_django             │
│  postgres:16-alpine  │ TCP  │  Django app               │
│  healthcheck:        │ :5432│  start.sh:                │
│    pg_isready        │      │   1. wait for db          │
│  volume:             │      │   2. migrate              │
│    postgres_data     │      │   3. collectstatic        │
└──────────────────────┘      │   4. runserver            │
                              └───────────────────────────┘
```

Startup order is enforced twice for reliability:

1. `depends_on` + `condition: service_healthy` in compose (waits for `pg_isready` healthcheck)
2. A wait-for-database retry loop inside the container's `start.sh`

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, Django 5.1 |
| Database | PostgreSQL 16 (psycopg 3) |
| Media storage | RustFS (S3-compatible) via django-storages + boto3 |
| Frontend | Django templates, Bootstrap 5 |
| Deployment | Docker, Docker Compose, Gunicorn (prod), Nginx (prod) |

## Project Structure

```
twick/
├── README.md
├── manage.py                  # Django entrypoint
├── requirements.txt           # Python dependencies
├── .env.example               # Template for required environment variables
├── Dockerfile                 # Dev image
├── Dockerfile.prod            # Production image (multi-stage, gunicorn)
├── docker-compose.yml         # Dev stack (web + postgres)
├── docker-compose.prod.yml    # Prod stack (web + postgres + nginx + redis)
├── start.sh                   # Container entrypoint (wait-for-db, migrate, seed, serve)
├── start.prod.sh              # Production entrypoint (migrate, seed, gunicorn)
├── vercel.json                # Vercel function bundle configuration
├── demo_media/                # Showcase media uploaded by the seed command
├── infra/postgres/            # Tuned PostgreSQL configuration
├── nginx/                     # Production Nginx reverse proxy config
├── twick/                     # Project configuration (settings, urls, wsgi, middleware)
├── tweet/                     # Main application (models, views, signals, templatetags)
│   └── fixtures/              # demo_data.json showcase fixture
├── templates/                 # Project-level templates
├── static/                    # CSS / images
├── documentation_site/        # Generated HTML documentation
└── docs/                      # Documentation
    ├── postgres-migration.md  # SQLite → PostgreSQL migration deep dive
    ├── report.md              # Full project report (design, testing, deployment)
    └── diagrams/              # Architecture, ER, use-case diagrams & more
```

## Documentation

Deep dives live in [`docs/`](docs/):

| Document | Contents |
|---|---|
| [`docs/report.md`](docs/report.md) | Full project report — architecture, database design, implementation, testing strategy |
| [`docs/postgres-migration.md`](docs/postgres-migration.md) | Why and how the project migrated from SQLite to PostgreSQL, including Docker concepts (healthchecks, volumes, build-vs-runtime) |
| [`docs/docker-flow.md`](docs/docker-flow.md) | How the Docker setup works — file responsibilities, dev vs prod, startup flow, command guide |
| [`docs/line-endings.md`](docs/line-endings.md) | Line-ending management with `core.autocrlf` + `.gitattributes` (and why manual fixing is an anti-pattern) |
| [`docs/diagrams/`](docs/diagrams/) | ER diagrams, system architecture, use-case & activity diagrams, gantt charts |

## Environment Variables

All configuration is environment-driven (see `.env.example`):

| Variable | Default | Description |
|---|---|---|
| `POSTGRES_DB` | `twick` | Database name |
| `POSTGRES_USER` | `twick_user` | Database user |
| `POSTGRES_PASSWORD` | — | Database password (**set your own**) |
| `POSTGRES_HOST` | `localhost` | `db` when running via Docker Compose |
| `POSTGRES_PORT` | `5432` | Postgres port |
| `S3_BUCKET` | `twick-media` | RustFS bucket for uploads |
| `S3_ACCESS_KEY` | `twick` | RustFS access key |
| `S3_SECRET_KEY` | — | RustFS secret key (**set your own**) |
| `S3_API_PORT` | `9000` | Host port for the RustFS S3 API |
| `S3_CONSOLE_PORT` | `9001` | Host port for the RustFS console |
| `S3_PUBLIC_DOMAIN` | `localhost:9000/twick-media` | Browser-facing host/path for media URLs |
| `S3_PUBLIC_PROTOCOL` | `http:` | Protocol used in media URLs |
| `S3_QUERYSTRING_AUTH` | `0` | `1` = signed/private media URLs |
| `SEED_DEMO_DATA` | `1` | Load the committed demo fixture on startup |
| `DEMO_ADMIN_USERNAME` | `demo` | Demo admin username |
| `DEMO_ADMIN_PASSWORD` | `twickdemo` | Demo admin password (**change for public deployments**) |
| `DEMO_RESET_PASSWORDS` | `0` | `1` = reset fixture users to `DEMO_USER_PASSWORD` |
| `DATABASE_URL` | — | External Postgres URL (recommended on Vercel) |

> ⚠️ The real `.env` is gitignored — never commit credentials.
