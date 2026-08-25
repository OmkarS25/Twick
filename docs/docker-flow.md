# Docker Flow: How Twick's Containers Work & What to Run When

## The Two Files Per World — Who Does What

These files run in **two different worlds**:

| World | Files | Runs on |
|---|---|---|
| **Inside containers** | `Dockerfile(.prod)`, `start.sh` | Linux (the container) |
| **Your host machine** | `docker-compose(.prod).yml`, `start_with_debug.bat` | Your Windows PC |

Each file answers exactly one question:

- **`Dockerfile`** → *"What's installed in my image?"* (build-time recipe)
- **`docker-compose.yml`** → *"What services exist and how do they connect?"* (runtime wiring)
- **`start.sh`** → *"What happens at container boot?"* (wait-for-db → migrate → serve)
- **`.prod` variants** → *"How does this differ for real traffic?"*

Separation of concerns = each concern changes independently. Adding Redis touches only compose files; changing Python deps touches only Dockerfiles.

## The Startup Flow (Development)

```
You run: docker compose up -d --build
              │
              ▼
docker-compose.yml  ◄── orchestrator: defines services, ports,
              │          volumes, env vars, start order
              │
    ┌─────────┴─────────┐
    ▼                   ▼
db service           web service
(postgres:16-alpine    build: .
 pulled from Hub)        │
    │                    ▼
    │                Dockerfile ── builds twick-web image:
    │                  │           pip install, copy code,
    │                  ▼           collectstatic (build-time only)
    │              CMD ["./start.sh"] ──► runs AT CONTAINER START:
    │                                     wait-for-db → migrate → serve
    ▼
healthcheck: pg_isready ── passes ──► ONLY THEN does web start
```

**Key principle:** migrations live in `start.sh`, *not* the Dockerfile. An image is a frozen snapshot built with no database running; anything needing external state happens at runtime.

## Dev vs Prod — Why Two of Each

| Aspect | Dev (`Dockerfile` + `docker-compose.yml`) | Prod (`Dockerfile.prod` + `docker-compose.prod.yml`) |
|---|---|---|
| Server | Django `runserver` (hot-reload) | **Gunicorn** (real WSGI server) |
| Image | Simple, single-stage | **Multi-stage**: build tools discarded, final image small & clean |
| Web layer | Direct :8500 access | **Nginx** serves static/media, proxies to gunicorn on :80 |
| Extras | — | Redis (future caching/sessions) |
| Debug | `DEBUG=1` | `DEBUG=0` |

Same app, two profiles. You pick explicitly with `-f docker-compose.prod.yml` — making it impossible to accidentally ship dev settings.

## Why `.bat` Is Nowhere in the Dockerfile

`start_with_debug.bat` belongs to the **opposite world** from `start.sh`:

| | `start.sh` | `start_with_debug.bat` |
|---|---|---|
| Runs where | Inside the Linux container | On your Windows PC |
| Referenced by | `Dockerfile` → `CMD ["./start.sh"]` | Nothing — you run it manually |
| Purpose | Boot the app in a container | Run the app natively for fast dev/debug |

- A Windows `.bat` cannot execute inside a Linux container — meaningless there (and `.dockerignore` excludes `*.bat` so it never enters an image).
- A `.sh` script won't natively execute on Windows without WSL/Git-Bash.
- **Rule of thumb: the target environment decides the script format.**

## Command Guide — What & When

### Daily development (containers)

```bash
docker compose up -d --build     # build + start everything (migrations auto-run)
docker compose down              # stop (data persists in named volume)
docker compose restart web       # restart after config/model changes
docker compose logs -f web       # watch Django output/errors
docker compose ps                # status incl. health
```

App: http://localhost:8500 · Admin: http://localhost:8500/admin/

### Local debugging (no web container)

```bat
start_with_debug.bat
```
Boots only the db container, waits for readiness, then runs `runserver` natively on http://127.0.0.1:8000. Use for stepping through code and fast iteration. Stop with Ctrl+C.

### After changing models

```bash
docker compose restart web       # migrations run automatically via start.sh
# or explicitly:
docker compose exec web python manage.py makemigrations
docker compose exec web python manage.py migrate
```

### Database access

```bash
docker compose exec db psql -U twick_user -d twick                 # SQL shell
docker compose exec db pg_dump -U twick_user twick > backup.sql   # backup
```

### Production-like test / deployment

```bash
docker compose -f docker-compose.prod.yml --env-file .env up -d --build
```

### Full reset (⚠️ destroys all Postgres data)

```bash
docker compose down -v && docker compose up -d --build
```

### Quick decision table

| I want to… | Command |
|---|---|
| Just run the app | `docker compose up -d --build` |
| Debug code step-by-step | `start_with_debug.bat` |
| See errors | `docker compose logs -f web` |
| Apply model changes | `docker compose restart web` |
| Inspect data | `docker compose exec db psql …` |
| Simulate production | `docker compose -f docker-compose.prod.yml up -d --build` |
| Nuclear reset | `docker compose down -v && docker compose up -d --build` |
