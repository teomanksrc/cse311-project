from decimal import Decimal

from django.core.management import call_command
from django.db.models import Avg
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from curriculum.models import CourseOffering
from grading.models import Grade
from scoring.models import StudentLOScore


class OfferingOverviewTests(TestCase):
    """Read-only class overview for the instructor: grades and LO scores of every student in one table."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)
        cls.offering = CourseOffering.objects.get(course__code="CSE311")
        cls.url = reverse("grading:offering_overview", args=[cls.offering.id])
        cls.batuhan = User.objects.get(username="Batuhan")

    def get(self, username="instructor"):
        self.client.force_login(User.objects.get(username=username))
        return self.client.get(self.url)

    def test_url(self):
        self.assertEqual(self.url, f"/instructor/offerings/{self.offering.id}/overview/")

    def test_home_links_to_the_overview_and_the_syllabus_upload(self):
        self.client.force_login(User.objects.get(username="instructor"))
        response = self.client.get(reverse("grading:instructor_home"))
        self.assertContains(response, self.url)
        self.assertContains(response, reverse("curriculum:syllabus_upload", args=[self.offering.id]))

    def test_table_shows_every_student_with_grades_and_lo_scores(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        ctx = response.context
        self.assertEqual([a.name for a in ctx["assessments"]], ["Midterm", "Project"])
        self.assertEqual([lo.code for lo in ctx["los"]], ["LO1", "LO2"])
        by_name = {row["student"].username: row for row in ctx["rows"]}
        self.assertEqual(set(by_name), {"Batuhan", "Ali"})
        self.assertEqual(by_name["Batuhan"]["grades"], [Decimal("90"), Decimal("80")])
        self.assertEqual(by_name["Ali"]["grades"], [Decimal("100"), Decimal("90")])
        for row in ctx["rows"]:
            self.assertTrue(all(s is not None for s in row["lo_scores"]))
        self.assertEqual(ctx["grade_averages"], [Decimal("95"), Decimal("85")])
        expected_lo1 = StudentLOScore.objects.filter(
            learning_outcome__offering=self.offering, learning_outcome__code="LO1"
        )
        self.assertEqual(ctx["lo_averages"][0], expected_lo1.aggregate(avg=Avg("score"))["avg"])
        self.assertEqual(ctx["missing_grades"], 0)
        self.assertEqual(ctx["low_students"], 0)
        self.assertEqual(ctx["chart"]["labels"], ["LO1", "LO2"])

    def test_missing_grade_shows_ng(self):
        Grade.objects.get(
            enrollment__student=self.batuhan, assessment__offering=self.offering, assessment__name="Project"
        ).delete()
        response = self.get()
        row = next(r for r in response.context["rows"] if r["student"] == self.batuhan)
        self.assertEqual(row["grades"], [Decimal("90"), None])
        self.assertEqual(response.context["missing_grades"], 1)
        self.assertContains(response, "NG")

    def test_low_lo_score_marks_the_student(self):
        StudentLOScore.objects.filter(
            enrollment__student=self.batuhan, learning_outcome__offering=self.offering, learning_outcome__code="LO1"
        ).update(score=Decimal("41.25"))
        response = self.get()
        row = next(r for r in response.context["rows"] if r["student"] == self.batuhan)
        self.assertTrue(row["low"])
        self.assertEqual(response.context["low_students"], 1)
        self.assertContains(response, "41.3")
        self.assertContains(response, "table-danger")

    def test_only_the_offerings_instructor(self):
        User.objects.create_user("other", password="x", role=User.Role.INSTRUCTOR)
        self.assertEqual(self.get("other").status_code, 404)
        for username in ("Batuhan", "head"):
            self.assertEqual(self.get(username).status_code, 403, username)

    def test_read_only(self):
        before = list(Grade.objects.values_list("id", "score"))
        self.client.force_login(User.objects.get(username="instructor"))
        self.client.post(self.url, {"score": "0"})
        self.assertEqual(before, list(Grade.objects.values_list("id", "score")))
