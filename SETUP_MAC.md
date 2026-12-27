# Setting up the demo on a Mac (guide for Claude Code)

This file is written for the Claude Code session on the presentation Mac. The user will say something like "look at
this repository and set it up properly". Follow the steps in order and do the work yourself; the user should only
have to do what is listed under "Only the user can do these". Talk to the user in Turkish.

**Goal:** the site runs locally on PostgreSQL with a working read replica and fresh demo data, ready for a 10-minute
presentation. This is a setup job: do not change the code, do not commit and do not push.

## Read first

- **An older copy of the project is probably on this Mac.** Do not update it with `git pull`: the history of this
  repository was rewritten, so the old copy may not merge. Leave its folder alone and make a fresh clone next to it.
- **Do not delete anything that was here before**: not the old folder, its `.env` or its Docker volumes. Removing the
  old *containers* is fine (step 2), because their data stays in the volumes.
- **Never print the contents of a `.env` file** and never ask for the API key in the chat.
- Do not create `.env.deploy` and do not touch the live site or its database. The local demo does not need them.

### Only the user can do these
- Type the Mac password when an installer asks for it.
- Accept Docker Desktop's terms the first time it opens.
- Put the Gemini API key into `.env`, if the old copy does not have it (step 3).

## 1. Check the tools

```bash
git --version
python3.12 --version
docker --version && docker compose version
```

Install only what is missing: `brew install python@3.12`, `brew install --cask docker-desktop`. Without Homebrew, use
the installers from python.org and docker.com (choose Apple silicon or Intel: `uname -m` prints `arm64` or `x86_64`).
Python 3.10 or newer also works; 3.12 is what the project is tested with.

Start Docker and wait until it answers:

```bash
open -a Docker
until docker info >/dev/null 2>&1; do sleep 2; done
```

## 2. Fresh clone, and free the names and ports

Find the old copy (`docker ps -a` and a search for `cse311-project` help). Then clone next to it **under this new
name**. Docker Compose names its volumes after the folder, so a new name also means a clean, empty database:

```bash
git clone https://github.com/teomanksrc/cse311-project.git cse311-demo
cd cse311-demo
```

The container names are fixed, so containers of the old copy would block the new ones. Remove the containers only
(no `-v`, no `docker volume rm`):

```bash
docker ps -a --filter name=po_system
docker rm -f po_system_db po_system_db_replica    # "No such container" is fine
```

Check that nothing else uses the ports:

```bash
lsof -nP -iTCP:5432 -iTCP:5433 -iTCP:8000 -sTCP:LISTEN
```

If a PostgreSQL installed on the Mac itself uses 5432, do not stop it without asking. Set `POSTGRES_PORT=5442` in
`.env` in step 3 instead; Docker and Django both read it from there. The same works for `POSTGRES_REPLICA_PORT`.

## 3. Python packages and `.env`

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
sed -i '' 's/^POSTGRES_REPLICA_HOST=.*/POSTGRES_REPLICA_HOST=localhost/' .env
```

Keep the other values as they are: they are the local demo defaults.

**Gemini key** (AI commentary and syllabus upload). Copy only that line from the old copy, without printing it:

```bash
OLD=/path/to/old/cse311-project
if grep -q '^GEMINI_API_KEY=.' "$OLD/.env"; then
  grep -v '^GEMINI_API_KEY=' .env > .env.tmp
  grep '^GEMINI_API_KEY=' "$OLD/.env" >> .env.tmp
  mv .env.tmp .env && echo "key copied"
fi
```

If there is no old key, ask the user to open `.env` in an editor and fill in the `GEMINI_API_KEY=` line. The site
works without a key; only the AI parts are switched off.

## 4. Databases and demo data

```bash
docker compose --profile replica up -d --wait
python manage.py migrate
python manage.py seed_showcase
python manage.py replication_status
```

`replication_status` must say `Primary: 1 standby(s) connected` and `Replica: standby (read-only)`.

If any command warns `falling back to SQLite`, PostgreSQL was not reachable: fix Docker or the port first, then run
the commands of this step again. The demo must not run on SQLite.

## 5. Check that everything works

This opens the main pages as each role and tries the key moment of the demo (one grade from 90 to 30) inside a
transaction that is rolled back, so nothing is changed:

```bash
python manage.py shell -v 0 -c "$(cat <<'PY'
from django.db import connection, transaction
from django.test import Client
from accounts.models import User
from curriculum.models import Assessment
from grading.models import Grade
from scoring.models import StudentPOScore


def po1():
    return round(StudentPOScore.objects.get(student__username='Batuhan', program_outcome__number=1).score, 1)


print('database:', connection.vendor)
print('students:', User.objects.filter(role=User.Role.STUDENT).count())
print('PO1 now:', po1())
midterm = Assessment.objects.get(offering__course__code='CSE311', name='Midterm')
with transaction.atomic():
    grade = Grade.objects.get(assessment=midterm, enrollment__student__username='Batuhan')
    grade.score = 30
    grade.save()
    print('PO1 with 30:', po1())
    transaction.set_rollback(True)
print('PO1 after rollback:', po1())

course = midterm.offering_id
pages = {
    'Batuhan': ['/student/', '/reports/me/'],
    'instructor': [
        '/instructor/',
        f'/instructor/setup/offerings/{course}/',
        f'/instructor/assessments/{midterm.id}/grades/',
        f'/instructor/offerings/{course}/import/',
        f'/instructor/offerings/{course}/overview/',
    ],
    'head': ['/department/', '/department/coverage/'],
    'admin': ['/admin/'],
}
for username, urls in pages.items():
    client = Client(headers={'host': 'localhost'})
    print(username, 'login:', client.login(username=username, password='1234'))
    for url in urls:
        print('  ', client.get(url).status_code, url)
PY
)"
```

Expected: `database: postgresql`, 26 students, PO1 `85.0`, then `55.2`, then `85.0` again, every login `True` and every
page `200`. A `404` or `500` means something is wrong: find the cause before going on.

Then compare the two databases. Both must print the same number:

```bash
docker exec po_system_db         psql -U po_user -d po_system -tc "SELECT sum(score) FROM grading_grade"
docker exec po_system_db_replica psql -U po_user -d po_system -tc "SELECT sum(score) FROM grading_grade"
```

Finally start the site, and leave it running:

```bash
python manage.py runserver
```

Open http://127.0.0.1:8000/ and log in as `Batuhan`. If there is a Gemini key, open **My report** and generate the
report once: this proves that the key works, and the report is then ready for the presentation.

## 6. Tell the user

Say in Turkish, briefly: whether every check passed, where the new folder is, whether the AI key works, and anything
that is still open. Then give the start-up list below.

## Before the presentation

1. Open Docker Desktop, then in the project folder:
   ```bash
   source .venv/bin/activate
   docker compose --profile replica up -d --wait
   python manage.py seed_showcase         # puts every demo grade back
   python manage.py replication_status    # 1 standby(s) connected
   python manage.py runserver
   ```
2. Log in with three separate browsers or profiles (one browser holds one login): `instructor`, `Batuhan`, `head`.
   Local password of every demo user: `1234`.
3. Open https://cse311-cloudsystem.onrender.com a few minutes early; the free server needs about a minute to wake up.
4. Check the internet connection: Bootstrap and Chart.js come from a CDN.
5. After a rehearsal run `seed_showcase` again, so the grades are back at their starting values.

Terminal commands shown in the demo (in a second terminal, with `.venv` activated):

```bash
python manage.py replication_status
docker exec po_system_db_replica psql -U po_user -d po_system -c "SELECT sum(score) FROM grading_grade"
docker exec po_system_db psql -U po_user -d po_system -c "\d+ grading_grade"
```

The local database and the live site's database are separate: a grade changed on the live site never reaches the local
replica.

## If something goes wrong

| Problem | What to do |
|---|---|
| `container name "/po_system_db" is already in use` | A container of the old copy is still there: step 2, `docker rm -f ...` |
| `port is already allocated` | Another program uses the port: change `POSTGRES_PORT` or `POSTGRES_REPLICA_PORT` in `.env` |
| `password authentication failed` | Django reached another PostgreSQL on 5432: change `POSTGRES_PORT` as in step 2 |
| `0 standby(s) connected` | `docker logs po_system_db_replica`. If it asks for a WAL segment that was removed, recreate the replica (below) |
| `falling back to SQLite` | Docker is not running, or was started after the command: start it and run the command again |
| AI report fails | Check the internet connection and that the key line in `.env` is not empty, then restart `runserver`. The rest of the site is not affected |
| Local setup cannot be fixed in time | Present on the live site; only the replica part cannot be shown there |

Recreate the replica of **this** folder. It is only a copy, and it is copied again from the primary at the next start:

```bash
docker rm -f po_system_db_replica
docker volume rm cse311-demo_po_system_replica_pgdata
docker compose --profile replica up -d --wait
```
