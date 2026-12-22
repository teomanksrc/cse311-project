# Design decisions

Answers to the open design questions in the project guidelines (slide 8).

## Setting it up

| Question | Decision |
|---|---|
| Who provides the program outcomes? | Admin. The 11 POs are seeded and editable in the admin site. |
| Who creates the courses? | Admin, in the admin site (course + offering + instructor assignment). |
| Who creates the learning outcomes? | The instructor of the offering, on the course setup page or by uploading a syllabus. |
| Who enters the percentages? | The instructor, on the course setup page: Assessment -> LO weights and LO -> PO weights (1-5). |

## Grades and syllabi

| Question | Decision |
|---|---|
| Who enters the grades? | The instructor of that offering. Other instructors get 404, other roles 403. The Admin can correct a grade in the admin site. |
| When and how? | Any time, per assessment, in a table form, or for the whole course from a CSV/XLSX file. An empty cell in the form means "no grade yet". Save and recompute happen in one transaction. |
| Syllabus <-> PO relationship | Syllabus = offering's LOs + assessments + weights. LOs link to POs via `LOPOWeight`. Syllabus upload proposes them with AI (Gemini); nothing is saved until the instructor approves, and existing rows are never changed. |

## Users and roles

| Role | Can do |
|---|---|
| Admin | Everything in the admin site; department dashboard. |
| Department Head | Department dashboard, PO coverage, student reports, low-score alerts. No access to the admin site. |
| Instructor | Own offerings only: LOs, assessments, weights, grades. |
| Student | Own grades, LO scores and PO profile only (no student id in any URL). |

## Scoring rules

- `score = sum(weight x score) / sum(weights)` at both steps (assessment -> LO, LO -> PO).
- A student's PO score combines every LO -> PO link across all courses.
- **Missing grade:** left out of numerator and denominator, result flagged `is_incomplete`.
  - No grade at all for an LO: no LO score is produced, it does not take part in the PO, and the PO is `is_incomplete`.
  - An incomplete or missing LO makes the PO incomplete.
- **Weights:** LO -> PO is an integer 1-5 in the database (department convention). The pure service accepts any positive decimal, so the guideline's Elif example (1.0 and 0.5) is tested exactly; the DB test and the demo seed use 2 and 1 (same ratio, same 85.0 and 82.9).
- Full precision is kept internally; results are rounded to 1 decimal only for display.

## Technical decisions

| Decision | Why |
|---|---|
| Custom `User` model from day one | Changing the user model later is painful. |
| `Course` vs `CourseOffering` | Weights and LOs can change between semesters without breaking history. |
| Pure `scoring/services.py` | Testable without a database; easy to explain. |
| Cached score tables | Fast dashboards; always recomputed in the same transaction as the change. |
| DB constraints (unique, CHECK) | The database stays valid even if a form is bypassed. |
| PostgreSQL, SQLite fallback in development only | Postgres is needed for CSE 321 features; SQLite keeps local work unblocked when Docker is off. With `DJANGO_DEBUG=False` there is no fallback: the app refuses to start without PostgreSQL (fail-fast), unless `USE_SQLITE=True` is set explicitly. |
| Isolation level: READ COMMITTED | PostgreSQL default. Readers never see a half-finished recompute. Recomputes for different students touch different rows; recomputes for the same student are serialized by locking the student's row (`SELECT ... FOR UPDATE`), always in student-id order to avoid deadlocks. SERIALIZABLE would also work but needs retry logic everywhere. |
| No duplicate indexes | Django already indexes every foreign key; `scoring/test_concurrency.py` checks `pg_index` so duplicates cannot come back. |
| Department averages in a materialized view | `scoring_department_po_stats` (11 rows) is read by the department dashboard instead of aggregating `StudentPOScore` on every page load. On PostgreSQL it is a `MATERIALIZED VIEW` with a unique index on `program_outcome_id`; on SQLite it is an ordinary `VIEW` with the same name and columns, so the reading code is identical. Measurements: `docs/performance.md`. |
| Refresh policy for that view | Refresh **once, after the writing transaction has committed** (`scoring.stats.refresh_department_stats()`, called by the grade-entry, import and course setup views, the seed commands, the `refresh_stats` command and the dashboard's Refresh button). It is **not** called from `recompute_student` or the signals. Reason: `REFRESH MATERIALIZED VIEW` takes an exclusive lock on the view until its transaction ends, and a recompute holds student row locks (`SELECT ... FOR UPDATE`). Transaction A holding the view lock while waiting for a student row, and transaction B holding that student row while waiting for the view, is a deadlock. Plain `REFRESH` (not `CONCURRENTLY`) is used: 11 rows refresh in milliseconds, so readers hardly ever wait for the lock. |
| Accepted staleness of the dashboard | Edits made through the **Django admin site** do not pass through our views, so the department dashboard can be stale after such an edit until the next refresh (the "Refresh" button on the dashboard, `manage.py refresh_stats`, or the next grade save). This is the accepted trade-off of a materialized view. The student dashboard is never stale: it reads the cached score tables, which are rewritten in the same transaction as the change. |

## Continuous delivery: a published image, deployed to Render + Neon

After CI passes on `main`, `.github/workflows/cd.yml` builds the Docker image and pushes it to ghcr.io (tags `latest` and the commit SHA). The workflow starts from the `workflow_run` event of CI, so an image is never published from code that failed lint or tests. The image is the deployable artifact; static files are collected at build time and served by WhiteNoise under gunicorn.

The live demo (https://cse311-cloudsystem.onrender.com) runs that image on a free Render web service, and the database is a free Neon PostgreSQL project, both in Frankfurt. We wanted no paid service and no card. Render's free PostgreSQL is deleted after 30 days, and the materialized view needs real PostgreSQL, so the database is on Neon. Render runs the published image ("Existing Image") instead of building from the repository, so production runs exactly the image that CI tested, and Render needs no access to the repository. The last step of `cd.yml` calls Render's deploy hook with the SHA tag of the new image; the hook URL is the only secret besides the built-in `GITHUB_TOKEN`, and without it the step is skipped. The cost of the free plan is a cold start of about a minute after 15 minutes without visitors.

The image does not apply migrations when it starts, and the deploy step does not either: a team member runs `migrate` against the production database on purpose, with the same image and a local, git-ignored `.env.deploy`, so a release cannot change the database silently. Production settings are switched on by environment variables only: `DJANGO_SECURE_PROXY=True` makes Django trust Render's `X-Forwarded-Proto` header (otherwise login POSTs fail the CSRF origin check behind the HTTPS proxy), redirects to HTTPS and marks cookies secure; it is off by default because without such a proxy a client could fake the header. With `DJANGO_DEBUG=False` a missing or weak secret key stops the app (fail-fast, like the missing database), and `seed_demo` refuses to give the `admin` login the shared demo password: it needs a strong `DEMO_ADMIN_PASSWORD`. The other demo logins keep the shared password so the site can be shown.

## Low-score alerts

A PO score below 60 (`reporting.rules.LOW_SCORE_THRESHOLD`) shows a warning on the student dashboard (computed live) and can trigger an e-mail. `POAlert` (one row per student and PO) remembers what was mailed (`emailed_at`), so a student is not mailed twice about the same low score. If the score recovers, the alert row is deleted; if it drops again later, a new alert is created and mailed again. **E-mail is never sent from signals or from the recompute.** Those run inside the grade-saving transaction and hold student row locks, so a slow or failing mail server would block or roll back grade entry. Instead `sync_alerts()` and `send_pending_alerts()` run on their own: `manage.py send_alerts` (for a scheduled job) or the "Send low-score alerts" button on the department dashboard. An alert is marked as sent just before its e-mail goes out, so an overlapping run cannot mail it twice, and the mark is removed if sending fails; students without an e-mail address stay pending. By default the console backend prints the message in the terminal; real SMTP is configured with `EMAIL_*` environment variables.

## Integrations

Built: Google Gemini (syllabus proposals and report commentary), CSV/XLSX bulk grade import, low-score alert e-mails (see above).

Not built: a real connection to Acibadem OBS or an LMS. The bulk import covers the need: grades exported to a file can be loaded in one step.
