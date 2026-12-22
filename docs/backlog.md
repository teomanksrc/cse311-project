# Product backlog

Story points use the Fibonacci scale (1, 2, 3, 5, 8). Move these into GitHub Projects (or the team's chosen tool); the tool choice belongs in the CSE 311 report, section 1.

Status: **Done** = exists in the current foundation, **Todo** = not built yet.

## Epic A: Foundation

| # | User story | Pts | Status |
|---|---|---|---|
| A1 | As a developer, I can set up the project (Django, Postgres via Docker, `.env`) in one README | 3 | Done |
| A2 | As a developer, CI runs lint and tests on every push against PostgreSQL | 3 | Done |
| A3 | As an admin, I can log in with a role (admin, head, instructor, student) | 3 | Done |
| A4 | As an admin, the admin site accepts only valid data: instructor and student roles where they belong, derived data read-only, student numbers only for students, admin rights from the Admin role | 3 | Done |
| A5 | As a user, I move between my pages from a role-based top menu | 2 | Done |

## Epic B: Curriculum setup

| # | User story | Pts | Status |
|---|---|---|---|
| B1 | As an admin, I can manage the 11 POs | 2 | Done (admin site) |
| B2 | As an admin, I can create courses, offerings and assign instructors | 3 | Done (admin site) |
| B3 | As an instructor, I can define LOs, assessments and weights for my offering | 5 | Done |
| B4 | As an instructor, weights are validated (positive, 1-5) | 2 | Done |

## Epic C: Grades and scores

| # | User story | Pts | Status |
|---|---|---|---|
| C1 | As an instructor, I can enter grades for an assessment in a table | 5 | Done |
| C2 | As the system, I compute LO and PO scores with weighted averages | 8 | Done |
| C3 | As a student, I see a PO score reported as incomplete when grades are missing | 3 | Done |
| C4 | As the system, scores are recomputed when grades or weights change | 5 | Done |

## Epic D: Dashboards

| # | User story | Pts | Status |
|---|---|---|---|
| D1 | As a student, I see my PO profile as a chart plus per-course LO breakdown | 5 | Done |
| D2 | As a head, I see the average score per PO | 3 | Done |
| D3 | As a head, I can filter the department view by course, term or student group | 5 | Dropped (low value for the effort) |
| D4 | As a student, I see which of my courses make up each PO score | 3 | Done |
| D5 | As an instructor, I see every student's grades and LO scores of my course in one class overview | 5 | Done |

## Epic E: Innovative features (the higher bar)

| # | User story | Pts | Status |
|---|---|---|---|
| E1 | As an instructor, I upload a syllabus and the LOs/assessments/weights are proposed automatically | 8 | Done (Gemini proposes, instructor approves) |
| E2 | As an instructor, I import grades in bulk from CSV/Excel | 5 | Done |
| E3 | As a head, I generate a student or cohort performance report (PDF) | 8 | Done per student (rule-based summary + AI commentary, print to PDF); cohort report dropped (the department dashboard already shows the group view) |
| E4 | As a student, I get an alert when a PO falls below a threshold | 5 | Done (dashboard warning + e-mail) |
| E5 | As a head, I see which POs are weakly covered by the current syllabi | 5 | Done |
| E6 | As a head, I see which students have a PO below the alert threshold | 3 | Done |

## Epic F: Data systems (CSE 321)

| # | User story | Pts | Status |
|---|---|---|---|
| F1 | Index tuning from real query plans | 3 | Done (measured: no extra index needed, see docs/performance.md) |
| F2 | Materialized view for department averages | 5 | Done |
| F3 | Partitioning (`grading_grade`, hash) and a streaming read replica with failover | 5 | Done (docs/scalability.md) |
| F4 | Failure handling and backups | 3 | Done |
| F5 | Production refuses to start without PostgreSQL (no silent SQLite fallback) | 2 | Done |

## Proposed sprints (1 week each)

Midterms to plan around: CSE 311 on 10 Nov and 22 Dec, CSE 321 on 19 Nov and 24 Dec.

| Sprint | Dates | Goal | Stories |
|---|---|---|---|
| 1 | 26 Oct - 1 Nov | Setup, data model, scoring engine, grade entry (**27 pts**) | A1, A3, B2, C1, C2, C4 |
| 2 | 2 - 8 Nov | PO management, validation, CI, incomplete scores, dashboards; **checkpoint prep** (**18 pts**) | A2, B1, B4, C3, D1, D2 |
| Checkpoint | 12 / 17 Nov | Presentations and reports | |
| 3 | 9 - 15 Nov | Instructor tools, AI-assisted features, alerts and coverage, data systems (**52 pts**) | B3, E2 (10); E1, E3 (16); E4, E5 (10); F1, F2, F3, F4 (16) |
| 4 | 24 - 30 Nov | Hardening and polish (**18 pts**) | D5 (5); D4, E6, A4 (9); F5, A5 (4) |
| Remaining | not yet planned | Final checks, final report | |
| Final | 29 - 30 Dec | Demo and hardcopy report | |

Velocity so far: Sprint 1 = 27 points, Sprint 2 = 18 points, Sprint 3 = 52 points, Sprint 4 = 18 points (average 28.75; 115 points in 28 stories, D3 dropped). No sprint ran from 16 to 23 Nov. The heavier work of the first two sprints was done in week one; in week two other courses' exams were approaching. Sprint 3 was larger because the CSE 311 midterm of 10 Nov was behind the team and the foundation was already in place; one sprint of this size is not a forecast for later sprints. Difficulty is rated with Fibonacci story points in planning.
