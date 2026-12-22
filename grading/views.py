from django.contrib import messages
from django.db import transaction
from django.db.models import Avg
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from openpyxl import Workbook

from accounts.models import User
from accounts.permissions import role_required
from curriculum.models import Assessment, CourseOffering
from grading.imports import MAX_FILE_SIZE, parse_score, read_rows, validate_import
from grading.models import Enrollment, Grade
from reporting.rules import LOW_SCORE_THRESHOLD
from scoring.models import StudentLOScore
from scoring.stats import refresh_department_stats


@role_required(User.Role.INSTRUCTOR)
def instructor_home(request):
    offerings = (
        CourseOffering.objects.filter(instructor=request.user).select_related("course").prefetch_related("assessments")
    )
    return render(request, "grading/instructor_home.html", {"offerings": offerings})


@role_required(User.Role.INSTRUCTOR)
def enter_grades(request, assessment_id):
    # Only the instructor of the offering may see or edit its grades (others get 404).
    assessment = get_object_or_404(
        Assessment.objects.select_related("offering__course"),
        pk=assessment_id,
        offering__instructor=request.user,
    )
    enrollments = list(
        Enrollment.objects.filter(offering=assessment.offering).select_related("student").order_by("student__last_name")
    )
    existing = {g.enrollment_id: g for g in Grade.objects.filter(assessment=assessment)}

    rows = []
    for enrollment in enrollments:
        grade = existing.get(enrollment.id)
        rows.append({"enrollment": enrollment, "value": grade.score if grade else "", "error": None})

    if request.method == "POST":
        parsed = {}
        has_error = False
        for row in rows:
            raw = request.POST.get(f"score_{row['enrollment'].id}")
            if raw is None:
                continue  # not on the submitted page (enrolled since it was opened): keep the grade
            row["value"] = raw
            score, error = parse_score(raw)
            row["error"] = error
            has_error = has_error or error is not None
            parsed[row["enrollment"].id] = score

        if not has_error:
            # Grade writes and the score recomputation (via signals) commit together or not at all.
            # Save in student-id order: recomputes lock students in the same order, which avoids deadlocks.
            student_of = {row["enrollment"].id: row["enrollment"].student_id for row in rows}
            with transaction.atomic():
                for enrollment_id, score in sorted(parsed.items(), key=lambda item: student_of[item[0]]):
                    if score is None:
                        Grade.objects.filter(enrollment_id=enrollment_id, assessment=assessment).delete()
                    else:
                        Grade.objects.update_or_create(
                            enrollment_id=enrollment_id, assessment=assessment, defaults={"score": score}
                        )
            refresh_department_stats()  # after the commit
            messages.success(request, "Grades saved and scores recalculated.")
            return redirect("grading:enter_grades", assessment_id=assessment.id)
        messages.error(request, "Nothing was saved. Please fix the highlighted grades.")

    return render(request, "grading/enter_grades.html", {"assessment": assessment, "rows": rows})


def get_own_offering(request, offering_id):
    return get_object_or_404(CourseOffering.objects.select_related("course"), pk=offering_id, instructor=request.user)


@role_required(User.Role.INSTRUCTOR)
def offering_overview(request, offering_id):
    """Read-only class overview: every student's grades and LO scores in one table, with class averages."""
    offering = get_own_offering(request, offering_id)
    assessments = list(offering.assessments.all())
    los = list(offering.learning_outcomes.order_by("code"))
    enrollments = (
        Enrollment.objects.filter(offering=offering)
        .select_related("student")
        .order_by("student__last_name", "student__first_name", "student__username")
    )
    # Three queries for the whole table: grades, LO scores, and the averages below.
    grades = {(g.enrollment_id, g.assessment_id): g.score for g in Grade.objects.filter(assessment__offering=offering)}
    lo_scores = {
        (s.enrollment_id, s.learning_outcome_id): s
        for s in StudentLOScore.objects.filter(learning_outcome__offering=offering)
    }
    rows = []
    for enrollment in enrollments:
        row_los = [lo_scores.get((enrollment.id, lo.id)) for lo in los]
        rows.append(
            {
                "student": enrollment.student,
                "grades": [grades.get((enrollment.id, a.id)) for a in assessments],
                "lo_scores": row_los,
                "low": any(s is not None and s.score < LOW_SCORE_THRESHOLD for s in row_los),
            }
        )

    # Class averages come from the database (plain AVG over the stored grades and cached LO scores).
    grade_avg = dict(
        Grade.objects.filter(assessment__offering=offering).values_list("assessment_id").annotate(Avg("score"))
    )
    lo_avg = dict(
        StudentLOScore.objects.filter(learning_outcome__offering=offering)
        .values_list("learning_outcome_id")
        .annotate(Avg("score"))
    )
    lo_averages = [lo_avg.get(lo.id) for lo in los]
    context = {
        "offering": offering,
        "assessments": assessments,
        "los": los,
        "rows": rows,
        "grade_averages": [grade_avg.get(a.id) for a in assessments],
        "lo_averages": lo_averages,
        "missing_grades": len(rows) * len(assessments) - len(grades),
        "low_students": sum(row["low"] for row in rows),
        "threshold": LOW_SCORE_THRESHOLD,
        "chart": {
            "labels": [lo.code for lo in los],
            "scores": [None if avg is None else round(float(avg), 1) for avg in lo_averages],
        },
    }
    return render(request, "grading/offering_overview.html", context)


def enrolled_students(offering):
    """Enrollments of the offering that have a student number, ordered by student number."""
    return (
        Enrollment.objects.filter(offering=offering, student__student_number__isnull=False)
        .select_related("student")
        .order_by("student__student_number")
    )


@role_required(User.Role.INSTRUCTOR)
def import_template(request, offering_id):
    """Excel file with the header row and one line per enrolled student.

    It is .xlsx and not .csv on purpose: Excel with Turkish regional settings puts a
    comma-separated file into a single column, so the instructor cannot fill it in.
    """
    offering = get_own_offering(request, offering_id)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["student_number"] + [a.name for a in offering.assessments.all()])
    for enrollment in enrolled_students(offering):
        sheet.append([enrollment.student.student_number])  # kept as text, so leading zeros survive
    # openpyxl stores text that starts with "=" as a formula; an assessment name such as "=HYPERLINK(...)"
    # must stay plain text, so every cell is written as a string.
    for row in sheet.iter_rows():
        for cell in row:
            cell.data_type = "s"
    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="grades_{offering.course.code}.xlsx"'
    workbook.save(response)
    return response


@role_required(User.Role.INSTRUCTOR)
def import_grades(request, offering_id):
    offering = get_own_offering(request, offering_id)
    errors = []
    if request.method == "POST":
        upload = request.FILES.get("file")
        if upload is None:
            errors = ["Choose a file first."]
        elif upload.size > MAX_FILE_SIZE:
            errors = ["The file is too large (limit is 1 MB)."]
        else:
            rows, error = read_rows(upload.name, upload.read())
            if error:
                errors = [error]
            else:
                assessment_ids = {a.name: a.id for a in offering.assessments.all()}
                enrollments = {e.student.student_number: (e.id, e.student_id) for e in enrolled_students(offering)}
                grades, errors = validate_import(rows, assessment_ids, enrollments)

        if not errors:
            # Same rule as enter_grades: write in student-id order, all in one transaction.
            grades.sort(key=lambda g: (g["student_id"], g["assessment_id"]))
            existing = {
                (g.enrollment_id, g.assessment_id): g.score for g in Grade.objects.filter(assessment__offering=offering)
            }
            created = updated = 0
            with transaction.atomic():
                for g in grades:
                    old_score = existing.get((g["enrollment_id"], g["assessment_id"]))
                    if old_score == g["score"]:
                        continue  # unchanged: no write, no recompute
                    Grade.objects.update_or_create(
                        enrollment_id=g["enrollment_id"],
                        assessment_id=g["assessment_id"],
                        defaults={"score": g["score"]},
                    )
                    if old_score is None:
                        created += 1
                    else:
                        updated += 1
            refresh_department_stats()  # after the commit
            messages.success(request, f"Import finished: {created} grade(s) created, {updated} updated.")
            return redirect("grading:import_grades", offering_id=offering.id)
        messages.error(request, "Nothing was imported. Please fix the errors below.")

    return render(
        request,
        "grading/import_grades.html",
        {"offering": offering, "errors": errors, "assessments": offering.assessments.all()},
    )
