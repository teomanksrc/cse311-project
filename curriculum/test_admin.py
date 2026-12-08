from django.core.management import call_command
from django.test import TestCase

from accounts.models import User
from alerts.models import POAlert
from alerts.services import sync_alerts
from curriculum.models import Assessment, AssessmentLOWeight, Course, CourseOffering, LearningOutcome, LOPOWeight
from grading.models import Enrollment, Grade
from scoring.models import StudentLOScore, StudentPOScore


class AdminUserChoiceTests(TestCase):
    """In the admin site an offering's instructor can only be an instructor, an enrolled student only a student."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)
        cls.course = Course.objects.create(code="CSE331", name="Exploratory Data Analysis")

    def setUp(self):
        self.client.force_login(User.objects.get(username="admin"))

    def showcase(self):
        call_command("seed_showcase", verbosity=0)
        sync_alerts()
        self.client.force_login(User.objects.get(username="admin"))  # seeding resets the password, which logs out

    def choices(self, url, field):
        form = self.client.get(url).context["adminform"].form
        return set(form.fields[field].queryset.values_list("role", flat=True))

    def test_offering_form_lists_only_instructors(self):
        self.assertEqual(self.choices("/admin/curriculum/courseoffering/add/", "instructor"), {User.Role.INSTRUCTOR})

    def test_offering_with_a_student_as_instructor_is_rejected(self):
        data = {"course": self.course.id, "term": "2026-Fall"}
        student = User.objects.get(username="Batuhan")
        response = self.client.post("/admin/curriculum/courseoffering/add/", {**data, "instructor": student.id})
        self.assertEqual(response.status_code, 200)  # the form is shown again with an error
        self.assertFalse(CourseOffering.objects.filter(course=self.course).exists())

        instructor = User.objects.get(username="instructor")
        self.client.post("/admin/curriculum/courseoffering/add/", {**data, "instructor": instructor.id})
        self.assertTrue(CourseOffering.objects.filter(course=self.course, instructor=instructor).exists())

    def test_assessment_cannot_feed_another_courses_lo(self):
        midterm = Assessment.objects.get(offering__course__code="CSE321", name="Midterm")
        mat_lo = LearningOutcome.objects.get(offering__course__code="MAT241", code="LO1")
        data = {"assessment": midterm.id, "learning_outcome": mat_lo.id, "weight": "0.5"}
        response = self.client.post("/admin/curriculum/assessmentloweight/add/", data)
        self.assertContains(response, "must belong to the same course offering")
        self.assertFalse(AssessmentLOWeight.objects.filter(assessment=midterm, learning_outcome=mat_lo).exists())

    def test_grade_cannot_mix_an_enrollment_with_another_courses_assessment(self):
        self.showcase()
        enrollment = Enrollment.objects.get(student__username="Batuhan", offering__course__code="CSE311")
        case_study = Assessment.objects.get(offering__course__code="CSE403", name="Case Study")
        data = {"enrollment": enrollment.id, "assessment": case_study.id, "score": "70"}
        response = self.client.post("/admin/grading/grade/add/", data)
        self.assertEqual(response.status_code, 200)  # the form comes back with an error
        self.assertContains(response, "errornote")
        self.assertFalse(Grade.objects.filter(enrollment=enrollment, assessment=case_study).exists())

    def test_derived_data_is_view_only(self):
        self.showcase()  # creates low scores, so there are alerts to look at
        for model, path in [
            (POAlert, "alerts/poalert"),
            (StudentPOScore, "scoring/studentposcore"),
            (StudentLOScore, "scoring/studentloscore"),
        ]:
            obj = model.objects.first()
            self.assertEqual(self.client.get(f"/admin/{path}/").status_code, 200, path)
            self.assertEqual(self.client.get(f"/admin/{path}/add/").status_code, 403, path)
            page = self.client.get(f"/admin/{path}/{obj.id}/change/")
            self.assertEqual(page.status_code, 200, path)
            self.assertNotContains(page, 'name="_save"')  # shown, but no Save button
            self.assertEqual(self.client.post(f"/admin/{path}/{obj.id}/delete/", {"post": "yes"}).status_code, 403)
            self.assertTrue(model.objects.filter(id=obj.id).exists())

    def test_score_lists_ask_all_grades_entered(self):
        self.showcase()
        for path, model in [("scoring/studentposcore", StudentPOScore), ("scoring/studentloscore", StudentLOScore)]:
            page = self.client.get(f"/admin/{path}/")
            self.assertContains(page, "All grades entered")
            missing = self.client.get(f"/admin/{path}/?all_grades_entered=no")
            self.assertEqual(missing.context["cl"].result_count, model.objects.filter(is_incomplete=True).count())
            self.assertGreater(missing.context["cl"].result_count, 0)
            complete = self.client.get(f"/admin/{path}/?all_grades_entered=yes")
            self.assertEqual(complete.context["cl"].result_count, model.objects.filter(is_incomplete=False).count())

    def test_deleting_a_student_still_removes_their_derived_rows(self):
        self.showcase()
        mustafa = User.objects.get(username="mustafa")
        self.assertTrue(POAlert.objects.filter(student=mustafa).exists())
        self.client.post(f"/admin/accounts/user/{mustafa.id}/delete/", {"post": "yes"})
        self.assertFalse(User.objects.filter(id=mustafa.id).exists())
        self.assertFalse(POAlert.objects.filter(student_id=mustafa.id).exists())
        self.assertFalse(StudentPOScore.objects.filter(student_id=mustafa.id).exists())

    def test_deleting_a_course_still_works(self):
        self.showcase()
        course = Course.objects.get(code="ENG301")
        self.client.post(f"/admin/curriculum/course/{course.id}/delete/", {"post": "yes"})
        self.assertFalse(Course.objects.filter(id=course.id).exists())
        self.assertFalse(StudentLOScore.objects.filter(learning_outcome__offering__course_id=course.id).exists())

    def test_code_columns_say_what_the_code_is(self):
        self.assertContains(self.client.get("/admin/curriculum/course/"), "Course code")
        self.assertContains(self.client.get("/admin/curriculum/learningoutcome/"), "Learning outcome code")

    def test_reports_cannot_be_added_or_edited(self):
        self.assertEqual(self.client.get("/admin/reporting/performancereport/add/").status_code, 403)

    def test_enrollment_form_lists_only_students(self):
        self.assertEqual(self.choices("/admin/grading/enrollment/add/", "student"), {User.Role.STUDENT})

    def test_enrolling_an_instructor_is_rejected(self):
        offering = CourseOffering.objects.get(course__code="CSE311")
        instructor = User.objects.get(username="instructor")
        self.client.post("/admin/grading/enrollment/add/", {"student": instructor.id, "offering": offering.id})
        self.assertFalse(Enrollment.objects.filter(student=instructor).exists())

    def test_links_that_decide_whose_scores_change_are_fixed_after_adding(self):
        """Moving an enrollment or a grade to another student would leave the old student's scores stale."""
        enrollment = Enrollment.objects.get(student__username="Batuhan", offering__course__code="CSE311")
        ali = User.objects.get(username="Ali")
        page = self.client.get(f"/admin/grading/enrollment/{enrollment.id}/change/")
        self.assertNotIn("student", page.context["adminform"].form.fields)
        self.assertNotIn("offering", page.context["adminform"].form.fields)
        self.client.post(
            f"/admin/grading/enrollment/{enrollment.id}/change/",
            {"student": ali.id, "offering": enrollment.offering_id},
        )
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.student.username, "Batuhan")
        for path, model in [
            ("grading/grade", Grade),
            ("curriculum/assessmentloweight", AssessmentLOWeight),
            ("curriculum/lopoweight", LOPOWeight),
            ("curriculum/learningoutcome", LearningOutcome),
            ("curriculum/assessment", Assessment),
        ]:
            obj = model.objects.first()
            fields = self.client.get(f"/admin/{path}/{obj.id}/change/").context["adminform"].form.fields
            self.assertFalse(
                {"student", "offering", "enrollment", "assessment", "learning_outcome", "program_outcome"}
                & set(fields),
                path,
            )
        # Adding still offers the links.
        self.assertIn("enrollment", self.client.get("/admin/grading/grade/add/").context["adminform"].form.fields)
