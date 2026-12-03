# SQLite → PostgreSQL Migration Guide

This document explains the complete migration of the Twick project from SQLite to PostgreSQL (running in a Docker container) — what was changed, why each change was made, what you can learn from it, and how to operate the project going forward.

> **Historical note:** this guide describes the original SQLite → PostgreSQL
> migration. The stack has since gained RustFS object storage, idempotent demo
> seeding, PostgreSQL tuning (`infra/postgres/postgresql.dev.conf`), and a
> Vercel deployment path. See [`docker-flow.md`](docker-flow.md) and the
> repository `README.md` for the current architecture.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Architecture: Before vs After](#2-architecture-before-vs-after)
3. [File-by-File Changes & Reasons](#3-file-by-file-changes--reasons)
4. [The Data Migration (One-Time)](#4-the-data-migration-one-time)
5. [Issues Hit During Migration & Fixes](#5-issues-hit-during-migration--fixes)
6. [What You Learn From This](#6-what-you-learn-from-this)
7. [Command Cheat-Sheet](#7-command-cheat-sheet)
8. [Recommended Follow-Ups](#8-recommended-follow-ups)

---

## 1. Overview

**Goal:** Replace the file-based SQLite database with a real PostgreSQL server running inside its own Docker container, which must be fully up and ready *before* the Django web container starts.

**Why migrate at all?**

| Aspect | SQLite | PostgreSQL |
|---|---|---|
| Concurrency | Single writer at a time | Many concurrent readers/writers |
| Production readiness | Dev/testing only | Industry standard for production |
| Data types | Loose typing | Strict typing, constraints, indexes, JSONB |
| Network access | File-only, can't share between containers | Native TCP, perfect for multi-container setups |
| Backups/scaling | Copy the file | `pg_dump`, replication, point-in-time recovery |

Since Twick already ships as Docker containers, a database that is *itself* a container fits the architecture naturally.

---

## 2. Architecture: Before vs After

### Before

```
┌─────────────────────────────┐
│   twick_django container    │
│                             │
│   Django app ──► db.sqlite3 │  ← database is just a file
│                 (mounted    │     inside the container
│                  from host) │
└─────────────────────────────┘

docker-compose.yml: single `web` service.
No ordering guarantees needed — DB travels with the app.
```

### After

```
        docker network (twick_default)
┌──────────────────────┐      ┌───────────────────────────┐
│  twick_postgres      │      │  twick_django             │
│  postgres:16-alpine  │◄─────│  Django app               │
│                      │ TCP  │                           │
│  healthcheck:        │ :5432│  start.sh:                │
│   pg_isready         │      │   1. wait for db          │
│  volume:             │      │   2. migrate              │
│   postgres_data      │      │   3. collectstatic        │
└──────────────────────┘      │   4. runserver            │
                              └───────────────────────────┘
                               host port: 8500 → container 8000

Startup order enforced twice:
  1. compose: depends_on + condition: service_healthy
  2. start.sh: wait-for-db loop (defense in depth)
```

---

## 3. File-by-File Changes & Reasons

### 3.1 `requirements.txt`

```diff
 gunicorn==21.2.0
+psycopg[binary]~=3.2
```

**Why:** Django cannot talk to PostgreSQL by itself — it needs a database driver. `psycopg` (version 3) is the modern official Python driver for Postgres.

- The `[binary]` extra installs `psycopg-binary`, a pre-compiled wheel, so **no C compiler is needed** during `pip install` inside the Docker image (faster, more reliable builds).
- Version pin `~=3.2` means "3.2 or any compatible newer 3.x" — allows patch updates, blocks breaking major versions.

> **Lesson:** SQLite support is built into Python's stdlib (`sqlite3` module), which is why it "just works". Every other database needs an explicit driver package.

### 3.2 `twick/settings.py`

```python
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "twick"),
        "USER": os.environ.get("POSTGRES_USER", "twick_user"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "twick_password"),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}
```

**Why:** Previously the DB was hardcoded to `BASE_DIR / "db.sqlite3"`. Now every connection parameter comes from an environment variable with a sane default.

Reasons for this pattern:

- **Same code, different environments:** the container sets `POSTGRES_HOST=db` (the compose service name), while your local `.bat` script uses the default `localhost`. No code changes needed anywhere.
- **12-Factor App principle:** configuration belongs in the environment, not in code. Secrets (passwords) should never be committed to git.
- **Defaults match `.env`:** so both compose and local runs work out of the box.

> **Lesson:** `os.environ.get("KEY", "default")` is the simplest form of environment-driven config. Bigger projects use `django-environ` or pydantic-settings, but the concept is identical.

### 3.3 `start.sh` (container entrypoint)

Added a wait-for-db loop at the top:

```bash
until python - <<'EOF'
import os, sys
import psycopg
try:
    psycopg.connect(..., connect_timeout=3).close()
except Exception:
    sys.exit(1)
sys.exit(0)
EOF
do
  echo "Database unavailable - sleeping 2s..."
  sleep 2
done
```

Then the existing flow runs: `makemigrations` → `migrate` → `collectstatic` → `runserver`.

**Why the wait loop?** Even though compose waits for the Postgres *healthcheck* to pass, this loop adds defense in depth:

1. It makes the script work even when run outside compose (e.g., `docker run` manually).
2. Healthchecks pass when Postgres accepts connections — but there are edge cases (container restarts, slow first-time init on a fresh volume) where an extra retry loop saves you from a crash-looping web container.

> **Lesson:** In distributed systems, "the dependency says it's ready" and "my connection actually succeeds" are different moments. Retry loops are cheap insurance.

### 3.4 `Dockerfile`

```diff
 # Run database migrations
-RUN python manage.py makemigrations
-RUN python manage.py migrate
```

**Why removed:** These lines ran migrations **at image build time**, i.e., during `docker build`.

- At build time there is **no database running** — no Postgres container exists yet.
- With SQLite this accidentally "worked" because SQLite just creates a file. But that file was baked into the image and thrown away anyway (migrations were applied to a throwaway DB).
- With Postgres, `migrate` would try to open a TCP connection to a server that doesn't exist → build fails immediately.
- **Migrations belong to runtime, not build time.** An image should be an inert artifact; databases are runtime state. That's why `start.sh` now owns migration execution at container startup.

Kept at build time: `collectstatic` — it doesn't touch the database, so it's safe (and better cached) during build.

> **Lesson:** Separate *build time* (creating the immutable image) from *run time* (starting containers). Anything needing external state (DB, APIs, secrets) must happen at run time.

### 3.5 `docker-compose.yml` (development)

Complete restructure:

```yaml
services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: ${POSTGRES_DB:-twick}          # reads .env, falls back to default
    volumes:
      - postgres_data:/var/lib/postgresql/data    # ← persistence!
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U $${POSTGRES_USER} -d $${POSTGRES_DB}"]
      interval: 5s
      timeout: 5s
      retries: 10
  web:
    depends_on:
      db:
        condition: service_healthy                # ← THE key line
```

Key decisions explained:

| Change | Reason |
|---|---|
| `postgres:16-alpine` | Current stable major version; `-alpine` variant is ~10x smaller than the full image |
| Named volume `postgres_data` | Without it, all data dies when the container is removed. Named volumes live independently of containers |
| `healthcheck` with `pg_isready` | Compose can now know the DB is *actually accepting connections*, not just that the process started |
| `depends_on: condition: service_healthy` | Plain `depends_on` only waits for container *start*. This condition waits until the healthcheck passes — this is precisely your requirement: "Postgres activated before the twick container" |
| Removed `./db.sqlite3:/app/db.sqlite3` mount | No longer relevant; would just confuse things |
| `env_file: .env` + `POSTGRES_HOST=db` override | Credentials come from one file; hostname forced to the compose service name since DNS inside the Docker network resolves `db` to the Postgres container |
| Host port mapping `8500:8000` | Port 8000 is unusable on this machine (see §5.1) |

The commented-out placeholder `db` service was replaced with a real, working one.

> **Lesson:** `${VAR:-default}` syntax in compose = read env var `VAR` with fallback. `$${...}` (double dollar) escapes the variable so the *Postgres container's shell* expands it at healthcheck time, not compose.

### 3.6 `.env` (new file)

```
POSTGRES_DB=twick
POSTGRES_USER=twick_user
POSTGRES_PASSWORD=twick_password
POSTGRES_HOST=db
POSTGRES_PORT=5432
```

**Why:** One source of truth for credentials, shared by dev and prod compose files via `env_file:`.

- Already covered by `.gitignore` (`\.env`) — passwords never enter version control.
- ⚠️ The current password is fine for local dev but **must be changed before any real deployment** (see §8).

### 3.7 `docker-compose.prod.yml` (production)

- `db` service upgraded from `15-alpine` → `16-alpine` for parity with dev.
- Added the same `healthcheck` + `condition: service_healthy`.
- `web` service now gets DB credentials via `env_file` and `POSTGRES_HOST=db` (previously the prod compose had a `db` service, but `settings.py` still pointed at SQLite — meaning prod was silently using a file DB!).
- Redis/nginx services untouched.

> **Lesson:** A compose file defining a database service does nothing unless the application is actually configured to use it. Config drift between files is a classic source of "works in dev" bugs.

### 3.8 `start_with_debug.bat` (local Windows development)

Added a pre-step that boots only the database service and waits for it:

```bat
docker compose up -d db
:waitdb
docker compose exec -T db pg_isready -U twick_user -d twick >nul 2>&1
if %errorlevel% neq 0 (
    timeout /t 2 /nobreak >nul
    goto waitdb
)
```

**Why:** You chose "Postgres always" — even local non-Docker development uses Postgres. Since you picked Postgres-always, this script ensures the DB container is up before `manage.py migrate` runs locally. `docker compose up -d db` starts *only* the db service (not the web container, avoiding port conflicts with your local runserver).

---

## 4. The Data Migration (One-Time)

Existing data lived in `db.sqlite3` (~6 users, tweets, profiles, conversations). Steps taken, in order:

### Step 1 — Dump BEFORE touching settings

```bash
python manage.py dumpdata --natural-foreign --natural-primary \
    -e contenttypes -e auth.permission -e sessions \
    --indent 2 -o data.json
```

Done while settings still pointed at SQLite. Produced `data.json` (~32 KB).

Flag meanings:
- `--natural-foreign --natural-primary` — serialize references by natural keys (e.g., username) instead of numeric PKs, making the fixture portable across databases
- `-e contenttypes -e auth.permission` — excluded because these tables are auto-created by migrations; importing them causes conflicts
- `-e sessions` — old login sessions are worthless after a DB swap

### Step 2 — Switch config, boot the stack

`docker compose up -d --build` → Postgres became healthy → `start.sh` applied all 12 migration sets to the fresh empty Postgres DB.

### Step 3 — Load the dump (with signals disabled)

```python
post_save.disconnect(signals.create_user_profile, sender=User)
post_save.disconnect(signals.save_user_profile, sender=User)
m2m_changed.disconnect(signals.tweet_like_notification)
call_command('loaddata', 'data.json')   # → Installed 88 object(s)
```

Signals had to be disconnected first — see §5.2.

### Step 4 — Verify

- Container status: `web (healthy)`, `db (healthy)`
- `GET http://localhost:8500/` → HTTP 200
- User count in Postgres matches the SQLite original ✓

`db.sqlite3` remains on disk as a permanent backup of the pre-migration state.

---

## 5. Issues Hit During Migration & Fixes

### 5.1 Windows blocked port 8000 (and 8300)

**Symptom:** `Error response from daemon: ... bind: An attempt was made to access a socket in a way forbidden by its access permissions.`

**Diagnosis:**

```
netsh interface ipv4 show excludedportrange protocol=tcp
→ 7978–8077, 8278–8377, ... reserved
```

Windows/Hyper-V reserves dynamic ranges of ports for its own use. Anything in those ranges **cannot be bound**, even if nothing is listening on it — and `netstat` shows nothing using it, which makes it extra confusing.

**Fix:** Mapped web to host port `8500` (clear of all reserved ranges): `"8500:8000"`.

> **Lesson:** On Windows, "port free" ≠ "port bindable". Check `netsh interface ipv4 show excludedportrange protocol=tcp` first.

### 5.2 `loaddata` failed with duplicate UserProfile

**Symptom:** `UniqueViolation: duplicate key value violates unique constraint "tweet_userprofile_user_id_key"` while loading `tweet.UserProfile(pk=6)`.

**Root cause:** `tweet/signals.py` has a `post_save` hook that auto-creates a `UserProfile` whenever a `User` is created. During `loaddata`:
1. Fixture loads `User(pk=1)` → signal fires → auto-creates `UserProfile(user=1)` with some new pk
2. Fixture then tries to load the *original* `UserProfile(pk=6, user=1)` → unique constraint violation (user 1 already has a profile)

**Fix:** Disconnect the signal handlers programmatically right before loading, reconnect implicitly afterwards (process exits).

**Why no cleanup was needed:** `loaddata` runs inside a transaction — the failed attempt rolled back completely (verified: `users before: 0`).

> **Lesson:** Signals fire during `loaddata` too. Any auto-create/auto-modify signal must be considered (and usually disabled) when bulk-loading fixtures.

### 5.3 Build-time migrate (pre-existing design flaw)

The original Dockerfile ran `migrate` during `docker build` — masked by SQLite's file-based nature. Explained in §3.4.

---

## 6. What You Learn From This

### Docker concepts

1. **`depends_on` vs `depends_on: condition: service_healthy`**
   Plain `depends_on` = "start container B after container A *starts*" (a few milliseconds later). With a healthcheck and `condition: service_healthy`, it means "wait until A reports *functional readiness*". For databases this distinction is everything — a Postgres container takes seconds to initialize a cluster on first boot.

2. **Healthchecks** — a command the Docker engine runs periodically inside the container. Exit 0 = healthy. `pg_isready` is Postgres' official readiness probe. Statuses: `starting → healthy / unhealthy`.

3. **Named volumes vs bind mounts**
   - Bind mount (`./media:/app/media`) — maps a host folder; great for files you want visible/editable on the host.
   - Named volume (`postgres_data:/var/lib/postgresql/data`) — Docker-managed storage; survives container removal, works identically everywhere. Databases always belong in named volumes.

4. **Build time vs runtime** — an image is a frozen snapshot. Nothing inside `RUN` instructions can talk to services that don't exist yet. All stateful setup (migrations) happens at container start.

5. **Container networking** — within a compose network, services reach each other by service name (DNS): Django connects to host `db`, port 5432 — not `localhost`, not the host machine's IP.

### Django concepts

6. **Database drivers** — SQLite ships with Python; Postgres needs `psycopg`. Django's ORM stays identical either way — only `DATABASES["default"]["ENGINE"]` changes. That's the whole point of the ORM abstraction layer.

7. **Environment-driven settings** — `os.environ.get()` with defaults lets one codebase serve dev, prod, CI, and local scripts without edits.

8. **Fixture serialization** — `dumpdata`/`loaddata` is Django's built-in DB-to-DB migration path. Natural keys make fixtures portable; excluding framework-managed tables (contenttypes, permissions, sessions) prevents conflicts.

9. **Signal side effects** — `post_save` hooks execute on *every* save, including raw fixture loading. Bulk operations need signals audited.

### Windows/Docker Desktop quirks

10. **Excluded port ranges** — Hyper-V/WinNAT reserves large TCP ranges silently. Symptom: bind errors with nothing listening on the port.

---

## 7. Command Cheat-Sheet

### Daily use

```bash
docker compose up -d            # start db + web (correct order guaranteed)
docker compose down             # stop (data survives — it's in the named volume)
docker compose logs -f web      # follow Django logs
docker compose ps               # status incl. health
```

### App runs at

- Web: **http://localhost:8500**
- Admin: http://localhost:8500/admin/

### Database access

```bash
docker compose exec db psql -U twick_user -d twick       # psql shell
docker compose exec db pg_dump -U twick_user twick > backup.sql   # backup
```

### After changing models

Migrations run automatically on container restart (`start.sh`). To force:

```bash
docker compose restart web
# or manually:
docker compose exec web python manage.py makemigrations
docker compose exec web python manage.py migrate
```

### Local development without the web container

```bat
start_with_debug.bat    :: boots db container, waits, migrates, runs runserver locally
```

Local Django connects to `localhost:5432` (compose publishes Postgres's 5432 to the host).

### Full reset (DESTROYS all Postgres data)

```bash
docker compose down -v   # -v removes the postgres_data volume
docker compose up -d --build
```

### Production

```bash
docker compose -f docker-compose.prod.yml --env-file .env up -d --build
```

---

## 8. Recommended Follow-Ups

These were deliberately **not** done (out of scope), listed here as future improvements:

1. **Change the default password.** `.env` currently holds `twick_password`. Before deploying anywhere: generate a strong password, update `.env`, and never commit it.
2. **Gunicorn in dev compose** — dev intentionally kept `runserver` (hot reload). Prod already uses gunicorn via `Dockerfile.prod`.
3. **Automated DB backups** — add a cron/scheduled task running `pg_dump` against the volume, or a dedicated `backup` compose service (e.g., `prodrigestivill/postgres-backup-local`).
4. **Remove the obsolete `version:` key** from both compose files (Compose v2 ignores it and prints a warning — cosmetic cleanup).
5. **Pin `psycopg-binary` exactly** (e.g., `psycopg[binary]==3.2.x`) once you settle on a version, for fully reproducible builds.
6. **Health check improvement** — dev Dockerfile's `HEALTHCHECK` runs `manage.py check`, which doesn't verify DB connectivity; could be swapped for a small HTTP probe of a known endpoint.
7. **Consider `django-environ`** if the number of env-driven settings grows beyond a handful.
8. **Delete or archive `extra/` debug scripts** referencing old workflows so they don't mislead future contributors.

---

*Generated as part of the Twick capstone project's SQLite→PostgreSQL migration.*
