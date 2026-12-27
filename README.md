# PO Score Management System

Web system that manages each student's Program Outcome (PO) scores.
CSE 311 and CSE 321 team project, Fall 2026. Stack: Python 3.12 + Django 5.2 + PostgreSQL.

Assessment grades -> Learning Outcomes -> Program Outcomes, every step a weighted average:
`score = sum(weight x score) / sum(weights)`.

## Setup on Windows (PowerShell)

Requirements: Python 3.12, Git, Docker Desktop (optional; without it the app uses SQLite).

```powershell
git clone <repo-url>
cd <repo-folder>

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

copy .env.example .env

# Option A: PostgreSQL (recommended)
docker compose up -d --wait

# Option B: no Docker. Set USE_SQLITE=True in .env (or just skip Docker: in development,
# DJANGO_DEBUG=True, the app falls back to SQLite automatically if PostgreSQL is not reachable).

python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Open http://127.0.0.1:8000/ and log in:

| User | Role | Sees |
|---|---|---|
| `Batuhan`, `Ali` | Student | Own PO profile |
| `instructor` | Instructor | Grade entry for own courses |
| `head` | Department Head | Department averages per PO |
| `admin` | Admin | Department view + `/admin/` |

After `seed_showcase` (the bigger demo, see below) there are also 24 more students and three more instructors:
`instructor` teaches CSE311, CSE321 and CSE491; `instructor1` MAT241; `instructor2` CSE403; `instructor3` ENG301.
Every demo login uses the password `1234`.

If PowerShell blocks `Activate.ps1`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or call `.\.venv\Scripts\python` directly.

## Setup on macOS / Linux (Terminal)

Requirements: Python 3.10+ (3.12 recommended, check with `python3 --version`), Git, Docker Desktop (optional).

```bash
git clone <repo-url>
cd <repo-folder>

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env

# Option A: PostgreSQL (recommended; the image also runs on Apple Silicon)
docker compose up -d --wait

# Option B: no Docker. Set USE_SQLITE=True in .env.

python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Then open http://127.0.0.1:8000/ and log in with the same users as above.

## Moving to another machine (for example the presentation laptop)

Setting up the presentation Mac with Claude Code: ask it to follow [SETUP_MAC.md](SETUP_MAC.md).

The database is not in the repository, so a new machine starts empty. Two ways to get the demo data there:

**A. Rebuild it (recommended).** `seed_showcase` produces exactly the same data on every machine.

1. Start Docker Desktop, then follow the setup steps above for that platform up to `python manage.py migrate`.
2. Run `python manage.py seed_showcase` instead of `seed_demo` (26 students, 6 courses, 4 instructors, all 11 POs; takes about half a minute).
3. Copy the `GEMINI_API_KEY` line from the old machine's `.env` into the new `.env`. Without it the AI commentary and syllabus upload are off; everything else works.
4. Run `python manage.py runserver`, log in as a few students and open "My report" once, so the AI reports are generated before the presentation (the free tier can be slow).

Not carried over this way: anything entered by hand on the old machine (extra courses, changed grades, stored reports).

**B. Copy the database as it is.**

1. Old machine: `python manage.py backup_db` writes `backups/po_system_<timestamp>.dump`.
2. Copy that file into the `backups/` folder on the new machine (the folder is git-ignored).
3. New machine: set up as above up to `python manage.py migrate`, then
   `python manage.py restore_db backups/po_system_<timestamp>.dump --yes` (this overwrites the database).
4. Copy the `GEMINI_API_KEY` line as in A.

Before presenting: start Docker **before** `runserver`, check the internet connection (Bootstrap and Chart.js come from a CDN), and run `python manage.py seed_showcase` once to reset any grades changed while testing.

Notes for both platforms:
- The database is not part of the repository. Every machine starts empty and `seed_demo` creates the demo data. Changes made in one machine's database do not appear on another.
- In development (`DJANGO_DEBUG=True`), if PostgreSQL is not reachable the app falls back to SQLite (a warning is printed when the server starts). Start Docker **before** `runserver`, otherwise you may be looking at a different database than you expect. With `DJANGO_DEBUG=False` there is no fallback: the app stops with an error instead (set `USE_SQLITE=True` if you really want SQLite).
- Bootstrap and Chart.js are loaded from a CDN, so the pages need an internet connection.
- `admin` sees an "Admin panel" button in the top bar; it opens `/admin/`, where courses, learning outcomes, weights and grades can be edited.

## Everyday commands

```powershell
python manage.py test        # all tests
ruff check . ; ruff format . # lint + format
python manage.py seed_demo   # reset demo data (safe to repeat)
python manage.py seed_showcase   # bigger demo: 26 students, 6 courses, 4 instructors, all 11 POs (safe to repeat)
python manage.py seed_showcase --remove   # back to plain seed_demo data
docker compose down          # stop PostgreSQL (data is kept in a volume)
```

### Optional: read replica (streaming replication)

A second PostgreSQL container can run as a read-only hot standby of the first one. It is off by default; plain
`docker compose up -d --wait` still starts only the primary.

```powershell
docker compose --profile replica up -d --wait   # first start copies the primary (pg_basebackup), then streams
# in .env: POSTGRES_REPLICA_HOST=localhost and POSTGRES_REPLICA_PORT=5433, then restart runserver
python manage.py replication_status             # connected standbys, and whether the replica is still a standby
docker compose --profile replica down           # stop both (data is kept in the volumes)
```

With the replica configured, the department dashboard and the PO coverage page read from it; everything else, and
every write, uses the primary. If the replica is stopped those pages read from the primary again. Failover (promoting
the replica when the primary is lost) is described in `docs/scalability.md`.

## Deployment / CD

Live demo: **https://cse311-cloudsystem.onrender.com**. It runs on free plans, so after 15 minutes without visitors
the server sleeps and the first page takes about a minute to load. Open it once a few minutes before a presentation.

Two GitHub Actions workflows live in `.github/workflows/`:

- `ci.yml` (CI): on every push and pull request it runs ruff, the migration check and the tests on PostgreSQL.
- `cd.yml` (CD): when CI has finished successfully for a push to `main`, it checks out that exact commit, builds the `Dockerfile` and pushes the image to the GitHub Container Registry as `ghcr.io/teomanksrc/cse311-project` with two tags: `latest` and the commit SHA. Then, if the repository secret `RENDER_DEPLOY_HOOK_URL` is set, it asks Render to run exactly that image (the SHA tag). It can also be started by hand from the Actions tab.

### Hosting: Render + Neon

| Part | Service (free plan, no card) | Notes |
|---|---|---|
| App | Render web service, "Existing Image" `ghcr.io/teomanksrc/cse311-project:latest`, Frankfurt | HTTPS and the `onrender.com` address come from Render; sleeps after 15 minutes idle |
| Database | Neon PostgreSQL, Frankfurt, direct connection (pooling off) | Render's own free PostgreSQL is deleted after 30 days, so the data lives on Neon |

Environment variables on Render: `DJANGO_DEBUG=False`, `DJANGO_SECURE_PROXY=True`,
`DJANGO_ALLOWED_HOSTS=cse311-cloudsystem.onrender.com`, `DJANGO_SECRET_KEY`, `POSTGRES_HOST`, `POSTGRES_DB`,
`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_PORT=5432`, `POSTGRES_SSLMODE=require`, `PORT=8000`, `GEMINI_API_KEY`.
Secrets are entered only in Render's settings and in a local `.env.deploy` file (git-ignored, not in the image); none
are in the repository. With `DJANGO_DEBUG=False` the app refuses to start with a weak or missing secret key.

Migrations and demo data are applied on purpose from a team member's machine, with the same image and `.env.deploy`
(the same values as on Render, without quotes, plus `DEMO_ADMIN_PASSWORD`; `DJANGO_ALLOWED_HOSTS=localhost` is enough):

```bash
docker run --rm --env-file .env.deploy ghcr.io/teomanksrc/cse311-project:latest python manage.py migrate
docker run --rm --env-file .env.deploy ghcr.io/teomanksrc/cse311-project:latest python manage.py seed_showcase   # also resets the demo data
```

When a change contains a migration, apply it this way before merging to `main`, so the new code never runs against
the old schema. On the public site the `admin` login has its own strong password (`DEMO_ADMIN_PASSWORD`, known only
to the team): with `DJANGO_DEBUG=False`, `seed_demo` refuses to run without one.

To set up automatic deploys: Render > the service > Settings > Deploy Hook, copy the URL and save it in GitHub as the
repository secret `RENDER_DEPLOY_HOOK_URL` (Settings > Secrets and variables > Actions).

### Running the image yourself

Run the published image against a PostgreSQL database (variables as in `.env.example`; the image has no `.env` and applies no migrations by itself):

```bash
docker pull ghcr.io/teomanksrc/cse311-project:latest   # a private package needs: docker login ghcr.io

docker run -d --name po-app -p 8000:8000   -e DJANGO_SECRET_KEY=<50+-random-characters>   -e DJANGO_DEBUG=False   -e DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1   -e POSTGRES_DB=po_system -e POSTGRES_USER=po_user -e POSTGRES_PASSWORD=po_password   -e POSTGRES_HOST=host.docker.internal -e POSTGRES_PORT=5432   ghcr.io/teomanksrc/cse311-project:latest

docker exec po-app python manage.py migrate      # deliberate step, run once per release
docker exec -e DEMO_ADMIN_PASSWORD=<strong-password> po-app python manage.py seed_demo    # optional demo data
```

Then open http://localhost:8000/. With `DJANGO_DEBUG=False` the container refuses to start if PostgreSQL is not reachable (no SQLite fallback in production), so check `POSTGRES_HOST` and `docker logs po-app`. To build the image locally instead: `docker build -t po-system .`

## Documentation

See [docs/](docs/): `architecture.md`, `class-diagram.md`, `data-model.md`, `design-decisions.md`, `backlog.md`, `performance.md`, `scalability.md`.

## Scope

Built (state of 30 November 2026, ready for the final demo):
- Scoring: weighted Assessment -> LO -> PO scores with incomplete-score rules, cached and recomputed on every change.
- Instructors: setup pages for LOs, assessments and weights, syllabus upload (Gemini proposes, the instructor approves),
  grade entry, bulk CSV/XLSX import and a class overview.
- Students: PO profile with a per-course breakdown, NG markers, low-score warning and a performance report with AI commentary.
- Department head: PO averages (materialized view), PO coverage, students with a low PO, low-score e-mails.
- Data systems and delivery: index review, backups, fail-fast without PostgreSQL in production, CI on PostgreSQL, CD to ghcr.io and a live deployment on Render + Neon.

Also built: `grading_grade` is hash-partitioned on PostgreSQL, and an optional read replica (streaming replication)
serves the department pages and can be promoted when the primary fails (`docs/scalability.md`).

Not built: a real OBS/LMS integration, Redis and dashboard filters were dropped.
