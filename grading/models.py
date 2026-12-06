from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from curriculum.models import Assessment, CourseOffering


class Enrollment(models.Model):
    # limit_choices_to: forms (including the admin site) only offer and accept users with the student role.
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="enrollments",
        limit_choices_to={"role": "STUDENT"},
    )
    offering = models.ForeignKey(CourseOffering, on_delete=models.CASCADE, related_name="enrollments")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["student", "offering"], name="uniq_enrollment_student_offering"),
        ]

    def __str__(self):
        return f"{self.student} in {self.offering}"


class Grade(models.Model):
    """A student's score (0-100) on one assessment.

    On PostgreSQL the table is hash-partitioned on enrollment_id (migration 0004): in the database the
    primary key is (id, enrollment_id) and ids come from grading_grade_id_seq. Any new unique constraint
    must include enrollment, and the id field must not be altered. See docs/scalability.md.
    """

    enrollment = models.ForeignKey(Enrollment, on_delete=models.CASCADE, related_name="grades")
    assessment = models.ForeignKey(Assessment, on_delete=models.CASCADE, related_name="grades")
    score = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["enrollment", "assessment"], name="uniq_grade_enrollment_assessment"),
            models.CheckConstraint(condition=models.Q(score__gte=0, score__lte=100), name="grade_score_0_to_100"),
        ]
        # No extra indexes: Django already indexes both foreign keys.

    def clean(self):
        if self.score is not None and not Decimal("0") <= self.score <= Decimal("100"):
            raise ValidationError({"score": "Score must be between 0 and 100."})
        if self.enrollment_id and self.assessment_id:
            if self.enrollment.offering_id != self.assessment.offering_id:
                raise ValidationError("Assessment must belong to the enrolled course offering.")

    def __str__(self):
        return f"{self.enrollment.student} {self.assessment.name}: {self.score}"
