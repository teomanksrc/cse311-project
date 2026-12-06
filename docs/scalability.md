# Scalability and fault tolerance (CSE 321)

## What is implemented

| Technique | Status |
|---|---|
| B-tree indexes: primary keys, FK indexes, composite unique indexes | **Implemented**, measured in `docs/performance.md` (no extra index was justified) |
| Cached score tables `StudentLOScore`, `StudentPOScore` | **Implemented** |
| Materialized view `scoring_department_po_stats` (plain view on SQLite) | **Implemented**, 4.5 ms to 0.02 ms on the server |
| Transactions: atomic grade saves and recompute, `SELECT ... FOR UPDATE`, READ COMMITTED | **Implemented**, tested (`scoring/test_concurrency.py`, `scoring/test_views.py`) |
| Backup and restore (`backup_db`, `restore_db`) | **Implemented**, round trip verified |
| Table partitioning: `grading_grade`, 4 hash partitions on `enrollment_id` | **Implemented** (migration `grading/0004`), pruning tested |
| Streaming replication: hot-standby read replica, read routing, failover | **Implemented** in Docker Compose (optional profile), failover verified |

## Projected size (basis: the `db_stats` run in `docs/performance.md`)

Measured cost per row including its indexes: `grading_grade` 135 bytes, `grading_enrollment` 130 bytes,
`scoring_studentloscore` and `scoring_studentposcore` about 145 bytes.

A realistic single department, assuming about 600 enrolled students, 8 courses per student per term and 2 terms per
year, 4 assessments and 4 LOs per course:

| Table | Per year | After 5 years | After 10 years | Size after 10 years |
|---|---|---|---|---|
| `grading_enrollment` | 9,600 | 48,000 | 96,000 | about 12 MB |
| `grading_grade` | 38,400 | 192,000 | 384,000 | about 52 MB |
| `scoring_studentloscore` | 38,400 | 192,000 | 384,000 | about 56 MB |
| `scoring_studentposcore` | about 1,500 (one row per student and PO, so it grows with the number of distinct students, not with terms) | about 7,500 | about 15,000 | about 2 MB |

The test run already holds 76,000 grades (2,000 students x 10 courses), which is about 2 years of a department twice
this size, and every query ran in well under a millisecond (`docs/performance.md`). A single department stays below
100 MB after ten years, so neither partitioning nor replication is *needed* for performance. We built both anyway, in
a small form we can explain and demonstrate, because they are part of the course and replication also gives
availability (a standby to fail over to). For a university-wide roll-out (assume 20 departments: about 770,000 grades
per year, 7.7 million after 10 years, about 1 GB for `grading_grade`) the same design scales up by adding partitions.

## Partitioning: `grading_grade`, hash on `enrollment_id`

`grading/migrations/0004_partition_grade.py` turns `grading_grade` (the largest table that grows every term) into a
PostgreSQL partitioned table with 4 hash partitions, `grading_grade_p0` .. `grading_grade_p3`:

```sql
CREATE TABLE grading_grade (...) PARTITION BY HASH (enrollment_id);
CREATE TABLE grading_grade_p0 PARTITION OF grading_grade FOR VALUES WITH (MODULUS 4, REMAINDER 0);  -- p1..p3 alike
```

**Why this key.** The hottest read is the score recompute (`scoring/recompute.py`), which runs after every grade
save and reads `Grade.objects.filter(enrollment=...)`. With the enrollment as the partition key, PostgreSQL reads only
one of the four partitions (partition pruning; `EXPLAIN` shows a single `grading_grade_pN`, checked by
`grading/test_partitioning.py`). Hash partitioning spreads the rows evenly (the demo data: 103 / 97 / 99 / 62 rows).

**Why not the term.** Partitioning by term would let old terms be archived with `DETACH PARTITION`, but a grade row
has no term column (the term lives on `CourseOffering`); PostgreSQL can only partition by a column of the table
itself, so it would need a denormalized copy of the term in every grade. Hash on an existing column needs no schema
change and helps the query that actually runs most.

**What changed and what did not:**

- PostgreSQL requires the partition key in every primary key and unique constraint. The primary key became
  `(id, enrollment_id)`; `uniq_grade_enrollment_assessment` already contains `enrollment_id`. Ids stay unique because
  all of them come from one sequence.
- The `id` default is a plain sequence (`grading_grade_id_seq`) instead of an identity column: identity columns on
  partitioned tables are only fully supported from PostgreSQL 17, and a plain sequence behaves the same on 16
  (Docker) and on the production server.
- The Django model `Grade` is unchanged; the ORM, the admin site, bulk import and the materialized view work as
  before. The CHECK constraint, both foreign keys and both indexes keep their names. A future unique constraint on
  `Grade` must include `enrollment` (a comment on the model says so).
- `restore_db` had to change: `pg_restore --clean` cannot drop the inherited constraints of the partitions one by
  one. It now drops the whole schema and replays the dump in one transaction (see Backup and restore).
- On SQLite (development fallback) the migration does nothing.
- `db_stats` adds up the partitions (the parent of a partitioned table stores nothing itself).
- Queries that filter by assessment (grade entry for one assessment) or by student (student dashboard) cannot prune and
  read the index of each of the four partitions: still well under a millisecond at this size.

**Verified (2026-12-06):** on a scratch database with seeded data and on the development database, the row count and
the highest id were the same before and after the migration, and the next grade got the next id. The full test suite
passes on the partitioned table.

## Replication: a streaming read replica

`docker-compose.yml` has an optional second PostgreSQL 16 server, `db-replica` (profile `replica`, port 5433):

```powershell
docker compose --profile replica up -d --wait
```

- **Start:** with an empty volume the replica copies the primary with `pg_basebackup -R`. `-R` writes `standby.signal`
  and `primary_conninfo`, so PostgreSQL starts as a read-only **hot standby** and keeps receiving the primary's
  write-ahead log (WAL) over a replication connection and replaying it. The primary needed one extra `pg_hba.conf`
  line to accept that connection (`docker/pg_hba.conf`); `wal_level = replica` is already the default, and
  `wal_keep_size=256MB` keeps enough WAL for a replica that was stopped for a while to catch up. The replica stores
  the connection password in its `postgresql.auto.conf` (written by `-R`): fine for a development setup; a real
  deployment would use a dedicated replication role instead of the superuser.
- **Asynchronous:** a commit on the primary does not wait for the replica, so the replica is a few milliseconds behind
  (`replication_status` showed a replay lag of about 0.2-0.3 s while the test suite was writing). Synchronous
  replication would remove that delay at the price of slower commits; for a grading system the asynchronous default is
  enough.
- **Everything is replicated,** including schema changes: after migration 0004 ran on the primary, the replica showed
  the same 4 partitions with the same row counts.

**Which reads go to the replica.** With `POSTGRES_REPLICA_HOST` / `POSTGRES_REPLICA_PORT` set, Django gets a second
database alias `replica`. Two read-only pages of the department head ask `config.replica.read_db()` and read from it:
the **department dashboard** (the materialized view; the refresh runs on the primary and reaches the replica through
the WAL) and the **PO coverage** page. Checked with a query count: the dashboard ran 1 query on the replica (the
statistics) and 4 on the primary (session, user, low-score table); the refresh button ran only on the primary.

**What stays on the primary:** every write (grade entry, bulk import, setup pages); the recompute, which takes
`SELECT ... FOR UPDATE` row locks that a read-only standby cannot take; pages that show what the user has just saved
(read-your-writes: the grade-entry form, the student dashboard right after a change); login and sessions.

**Without a replica** (`POSTGRES_REPLICA_HOST` empty, CI, the live site) `read_db()` returns `default` and the app
runs on one database exactly as before. The test suite always runs on one database.

**Status:** `python manage.py replication_status` lists the standbys connected to the primary (`pg_stat_replication`:
address, state, sync mode, replay lag) and asks the replica whether it is still a standby (`pg_is_in_recovery()`).

The live site (Render + Neon free plan) has no replica; the partitioned table is there after the migration.

## Fault tolerance

### What the system already does

| Mechanism | Where | What it gives |
|---|---|---|
| **Atomic grade saves** | `grading/views.py` wraps all grade writes of one save or import in `transaction.atomic()`; `recompute_student` is `@transaction.atomic` too | All or nothing: a validation error or a crash in the middle saves nothing (`GradeEntryTests.test_invalid_grade_saves_nothing`), and the cached score tables never disagree with the grades after a commit |
| **Row locks** | `recompute_student` locks the student row with `SELECT ... FOR UPDATE`, in student-id order | Two concurrent grade saves for the same student cannot lose an update, and the fixed order prevents deadlocks |
| **Database constraints** | unique and CHECK constraints in the schema | Bad data is rejected even if a form is bypassed |
| **Docker health check and restart policy** | `docker-compose.yml`: `pg_isready` every 5 s, `restart: unless-stopped` | The database container restarts after a crash or a reboot; `docker compose up --wait` waits until it is healthy |
| **Named volume** | `po_system_pgdata` | Data survives container removal and image upgrades (`docker compose down` keeps it; only `down -v` deletes it) |
| **SQLite fallback in development only, fail-fast in production** | `config/settings.py` probes the Postgres port. With `DJANGO_DEBUG=True` it falls back to SQLite with a warning; with `DJANGO_DEBUG=False` it stops with `ImproperlyConfigured` unless `USE_SQLITE=True` is set on purpose (`config/tests.py`) | Developers keep working when Docker is off, while a production server that loses its database refuses to start instead of silently writing real data into a local SQLite file |
| **CI on PostgreSQL** | `.github/workflows/ci.yml` runs ruff, `makemigrations --check`, `migrate` and the whole test suite against a `postgres:16` service | PostgreSQL-only behaviour (row locks, the materialized view, duplicate-index check) is tested on every push |
| **Backups and restore** | `backup_db`, `restore_db` (below) | Recovery from data loss or a wrong bulk import |
| **Read replica with fallback** | `config/replica.py`: `read_db()` checks the replica's connection first | A stopped replica does not break the pages that read from it: they log a warning and read from the primary (verified with the replica container stopped: both pages returned 200) |
| **Standby for failover** | `db-replica` (above) | A copy of the database that is milliseconds behind, ready to be promoted when the primary is lost (below) |

### Failover to the replica (manual)

If the primary is lost, the replica is promoted to a normal read-write server and Django is pointed at it:

```powershell
docker exec po_system_db_replica psql -U po_user -d po_system -c "SELECT pg_promote()"
# .env: POSTGRES_PORT=5433 (the promoted replica) and POSTGRES_REPLICA_HOST empty, then restart the app
```

**Verified (2026-12-06, development database):** `docker stop po_system_db` (the primary "crashes"); `pg_promote()`
returned at once and `pg_is_in_recovery()` changed from true to false. With `POSTGRES_PORT=5433` the department
dashboard returned 200, a grade update and a score recompute (row locks included) succeeded, and all 361 grades were
there. Afterwards the old setup was restored: the promoted replica and its volume were removed, the primary started
again and a new replica was copied from it.

Limits, on purpose: failover is **manual** (tools such as Patroni automate it, too much for this project); with
asynchronous replication the last transactions before a crash (milliseconds) can be missing on the replica; a
replica is **not a backup** (a wrong `DELETE` is replicated at once), so `backup_db` stays necessary; after a
failover the old primary must not simply be started again as a primary: it is rebuilt as the new replica.

### Backup and restore

```
python manage.py backup_db                                    # -> backups/<db>_<YYYYmmdd_HHMMSS>.dump
python manage.py restore_db backups/<file>.dump --yes         # destructive: --yes is required
```

`backup_db` runs `docker compose exec -T db pg_dump -U <user> -Fc <database>` through `subprocess` (a list of
arguments, no shell syntax, so it works the same on Windows and macOS) and writes the custom-format (compressed)
dump into `backups/` (git-ignored). It prints the path and size. If Docker or the container is not available, or
`pg_dump` fails, it raises a `CommandError` with the reason and removes the partial file, so no empty backup is left
behind. `restore_db` refuses to run without `--yes`. Inside the container it runs one transaction: `DROP SCHEMA public
CASCADE`, then the dump replayed as SQL (`pg_restore -f -` piped into `psql -v ON_ERROR_STOP=1`); `COMMIT` is sent
only if `pg_restore` succeeded, otherwise a statement that raises an error makes psql stop and roll back. The database
is therefore either fully replaced (the materialized view and the partitions included) or not changed at all.

**What was verified (2026-11-15, on the scratch database `po_system_perf`, never on `po_system`):**
`backup_db` produced a 1,981,236-byte dump of the 2,000-student database; SQL `DELETE` removed 7,600 of 76,000 grades
and 3,142 of 21,998 PO scores; `restore_db` without `--yes` refused (exit code 1); `restore_db ... --yes` finished
with exit code 0 and the counts were back to 76,000 grades, 21,998 PO scores and 11 rows in the materialized view. A
`backup_db` against a database that does not exist failed with the `pg_dump` error message and left no file in
`backups/`. The test suite covers the same logic with `subprocess` mocked (CI has no Docker container).

**Again after partitioning (2026-12-06, scratch database `po_system_rt`):** the old `pg_restore --clean` reported
errors on the partitions' inherited constraints (the data came back, but the command failed), so `restore_db` was
changed as described above. With the new version: 4 of 12 grades deleted, restore finished with exit code 0, and the
12 grades, the 4 partitions, the sequence and the 11 rows of the materialized view were back. A truncated dump and a
file of garbage were both rejected with an error and the database still had all 12 grades.

### What is lost

- **Everything written after the last backup.** A dump is a point-in-time snapshot. Backups are manual (or run from a
  scheduler such as cron or Windows Task Scheduler calling `backup_db`); if the team backs up nightly, up to a day of
  grade entries can be lost. The cached score tables can always be rebuilt from grades and weights, so only grades,
  weights, users and enrollments matter.
- **Backups stored on the same machine** do not survive the loss of that machine; copy the file elsewhere.
- **Losing the primary machine** costs only the last milliseconds of writes if the replica is running (asynchronous
  replication, see Failover). Without the replica, everything since the last dump is lost. Point-in-time recovery with
  WAL archiving (go back to any moment, for example just before a wrong import) is **not implemented**.
- After an admin-site edit the department dashboard is stale until the next refresh (a consistency trade-off, not a
  loss): see `docs/design-decisions.md`.
