"""Low-score alerts: keep POAlert rows in step with StudentPOScore, then e-mail the new ones.

E-mail is never sent from signals or from the score recompute. Those run inside the
grade-saving transaction and hold row locks; a slow or failing mail server must never
block or roll back grade entry. Alerts are synced and sent separately (command or button).
"""

from django.core.mail import send_mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from alerts.models import POAlert
from reporting.rules import LOW_SCORE_THRESHOLD
from scoring.models import StudentPOScore


def low_student_scores():
    """PO scores below the threshold, of users who are students now (a role can change; old scores stay)."""
    return StudentPOScore.objects.filter(score__lt=LOW_SCORE_THRESHOLD, student__role=User.Role.STUDENT)


def sync_alerts():
    """Create, update and delete alerts so they match the scores. Returns the counts."""
    counts = {"created": 0, "updated": 0, "deleted": 0}
    with transaction.atomic():
        # Alerts first, then scores: an alert that a parallel run creates in between is not taken for a recovered
        # one. Same order as send_pending_alerts (student, PO), so the two cannot deadlock.
        alerts = list(POAlert.objects.order_by("student_id", "program_outcome__number"))
        low_scores = {
            (s.student_id, s.program_outcome_id): s.score
            for s in low_student_scores()  # a user who is no longer a student loses their alerts
        }
        for alert in alerts:
            score = low_scores.pop((alert.student_id, alert.program_outcome_id), None)  # what is left needs a new alert
            if score is None:  # recovered, or the score row is gone
                alert.delete()
                counts["deleted"] += 1
            elif alert.score != score:
                # update(), not save(): if a parallel run deleted the row, save() would insert it again.
                counts["updated"] += POAlert.objects.filter(pk=alert.pk).update(score=score)
        for (student_id, po_id), score in low_scores.items():
            # get_or_create: a parallel run (double click, or the command at the same time) may have created it.
            _, created = POAlert.objects.get_or_create(
                student_id=student_id, program_outcome_id=po_id, defaults={"score": score}
            )
            counts["created"] += created
    return counts


def low_score_students():
    """Students with at least one PO below the threshold, for the department dashboard.

    Read live from the cached scores, so the list is right even before anyone presses the send button.
    Returns [{"student", "scores": [StudentPOScore by PO number], "emailed": bool}] sorted by name;
    "emailed" is True when every one of those POs has an alert that has already been e-mailed.
    """
    low = (
        low_student_scores()
        .select_related("student", "program_outcome")
        .order_by("student__last_name", "student__first_name", "student__username", "program_outcome__number")
    )
    mailed = set(POAlert.objects.filter(emailed_at__isnull=False).values_list("student_id", "program_outcome_id"))
    rows = {}
    for score in low:
        row = rows.setdefault(score.student_id, {"student": score.student, "scores": [], "emailed": True})
        row["scores"].append(score)
        if (score.student_id, score.program_outcome_id) not in mailed:
            row["emailed"] = False
    return list(rows.values())


def send_pending_alerts():
    """One e-mail per student with un-mailed alerts. Returns the counts."""
    counts = {"sent": 0, "skipped": 0, "failed": 0}
    pending = POAlert.objects.filter(emailed_at__isnull=True).select_related("student", "program_outcome")
    by_student = {}
    for alert in pending.order_by("student_id", "program_outcome__number"):
        by_student.setdefault(alert.student, []).append(alert)

    for student, alerts in by_student.items():
        if not student.email:
            counts["skipped"] += 1  # stays pending
            continue
        # Claim the alerts before sending, so a parallel run cannot mail the same student again. The message
        # lists only the rows this run claimed (another run may have taken some, or a sync deleted them).
        # The row lock makes a parallel run wait here; it then no longer finds these rows un-mailed.
        claimed_at = timezone.now()
        with transaction.atomic():
            claimed = list(
                POAlert.objects.select_for_update(of=("self",))
                .filter(id__in=[a.id for a in alerts], emailed_at__isnull=True)
                .select_related("program_outcome")
                .order_by("program_outcome__number")
            )
            ids = [a.id for a in claimed]
            POAlert.objects.filter(id__in=ids).update(emailed_at=claimed_at)
        if not claimed:
            continue  # another run has taken them
        lines = [f"- PO{a.program_outcome.number} ({a.program_outcome.short_name}): {a.score:.1f}" for a in claimed]
        body = (
            f"Hello {student.get_full_name() or student.username},\n\n"
            f"These program outcomes are below {LOW_SCORE_THRESHOLD}:\n\n" + "\n".join(lines) + "\n\n"
            f"See your report in the PO system: {reverse('reporting:my_report')}\n"
        )
        try:
            send_mail("Low program outcome score alert", body, None, [student.email])
        except BaseException as exc:
            # Not sent (or the process is being stopped): release the claim, so the next run tries again.
            POAlert.objects.filter(id__in=ids, emailed_at=claimed_at).update(emailed_at=None)
            if not isinstance(exc, OSError):  # OSError includes smtplib.SMTPException
                raise
            counts["failed"] += 1
            continue
        counts["sent"] += 1
    return counts
