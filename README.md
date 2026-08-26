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
├── start.sh                   # Container entrypoint (wait-for-db, migrate, serve)
├── twick/                     # Project configuration (settings, urls, wsgi)
├── tweet/                     # Main application (models, views, signals, templatetags)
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

> ⚠️ The real `.env` is gitignored — never commit credentials.
