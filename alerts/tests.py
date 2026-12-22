from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from alerts.models import POAlert
from alerts.services import send_pending_alerts, sync_alerts
from scoring.models import StudentPOScore


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AlertTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)
        cls.batuhan = User.objects.get(username="Batuhan")
        cls.ali = User.objects.get(username="Ali")

    def set_score(self, student, po_number, score):
        StudentPOScore.objects.filter(student=student, program_outcome__number=po_number).update(score=score)


class SyncTests(AlertTestBase):
    def test_demo_data_has_no_low_scores(self):
        self.assertEqual(sync_alerts(), {"created": 0, "updated": 0, "deleted": 0})

    def test_creates_updates_and_deletes(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        self.assertEqual(sync_alerts(), {"created": 1, "updated": 0, "deleted": 0})
        self.assertEqual(POAlert.objects.get().score, Decimal("50"))

        self.set_score(self.batuhan, 1, Decimal("40"))
        self.assertEqual(sync_alerts(), {"created": 0, "updated": 1, "deleted": 0})
        self.assertEqual(POAlert.objects.get().score, Decimal("40"))
        self.assertEqual(sync_alerts(), {"created": 0, "updated": 0, "deleted": 0})

        self.set_score(self.batuhan, 1, Decimal("60"))  # exactly the threshold is not low
        self.assertEqual(sync_alerts(), {"created": 0, "updated": 0, "deleted": 1})
        self.assertEqual(POAlert.objects.count(), 0)

    def test_an_alert_made_by_a_parallel_run_is_not_created_twice(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        sync_alerts()
        # This run did not see the existing alert (as if the other run committed it a moment later).
        with mock.patch("alerts.services.POAlert.objects.all", return_value=POAlert.objects.none()):
            self.assertEqual(sync_alerts(), {"created": 0, "updated": 0, "deleted": 0})
        self.assertEqual(POAlert.objects.count(), 1)

    def test_alert_is_deleted_when_the_score_row_is_gone(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        sync_alerts()
        StudentPOScore.objects.filter(student=self.batuhan, program_outcome__number=1).delete()
        self.assertEqual(sync_alerts()["deleted"], 1)


class SendTests(AlertTestBase):
    def test_two_low_pos_make_one_message_and_a_second_run_sends_nothing(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        self.set_score(self.batuhan, 2, Decimal("45.54"))
        sync_alerts()
        self.assertEqual(send_pending_alerts(), {"sent": 1, "skipped": 0, "failed": 0})
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [self.batuhan.email])
        self.assertIn("PO1", message.body)
        self.assertIn("PO2", message.body)
        self.assertIn("50.0", message.body)
        self.assertIn("45.5", message.body)
        self.assertIn(reverse("reporting:my_report"), message.body)
        self.assertFalse(POAlert.objects.filter(emailed_at__isnull=True).exists())

        sync_alerts()
        self.assertEqual(send_pending_alerts(), {"sent": 0, "skipped": 0, "failed": 0})
        self.assertEqual(len(mail.outbox), 1)

    def test_student_without_email_is_skipped_and_stays_pending(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        User.objects.filter(pk=self.batuhan.pk).update(email="")
        sync_alerts()
        self.assertEqual(send_pending_alerts(), {"sent": 0, "skipped": 1, "failed": 0})
        self.assertEqual(len(mail.outbox), 0)
        self.assertIsNone(POAlert.objects.get().emailed_at)

    def test_message_contains_only_that_students_data(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        self.set_score(self.ali, 2, Decimal("33.3"))
        sync_alerts()
        self.assertEqual(send_pending_alerts()["sent"], 2)
        by_address = {m.to[0]: m for m in mail.outbox}
        own = by_address[self.batuhan.email].body
        self.assertIn("Batuhan", own)
        self.assertIn("50.0", own)
        self.assertNotIn("Ali", own)
        self.assertNotIn("33.3", own)
        self.assertNotIn("PO2", own)
        other = by_address[self.ali.email].body
        self.assertNotIn("Batuhan", other)
        self.assertNotIn("50.0", other)

    @override_settings(EMAIL_BACKEND="alerts.test_backends.Broken")
    def test_failed_send_is_not_marked_as_sent(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        sync_alerts()
        self.assertEqual(send_pending_alerts(), {"sent": 0, "skipped": 0, "failed": 1})
        self.assertIsNone(POAlert.objects.get().emailed_at)

    def test_a_parallel_run_does_not_mail_the_same_student_again(self):
        """Both runs read the pending alert; the other run claims and sends it first, so this one skips it."""
        self.set_score(self.batuhan, 1, Decimal("50"))
        sync_alerts()
        now = timezone.now()  # one fixed time for both runs: a claim must not depend on the clock
        other_run = {}

        def now_after_another_run():
            if not other_run:  # the first claim of this run: let the other run go first
                other_run["counts"] = None
                other_run["counts"] = send_pending_alerts()
            return now

        with mock.patch("alerts.services.timezone.now", side_effect=now_after_another_run):
            counts = send_pending_alerts()
        self.assertEqual(other_run["counts"]["sent"], 1)
        self.assertEqual(counts, {"sent": 0, "skipped": 0, "failed": 0})
        self.assertEqual(len(mail.outbox), 1)

    def test_the_message_lists_only_the_alerts_this_run_claimed(self):
        """Both alerts were read; before this run claims them, another run mails PO1 and a sync deletes nothing."""
        self.set_score(self.batuhan, 1, Decimal("50"))
        self.set_score(self.batuhan, 2, Decimal("45"))
        sync_alerts()
        now = timezone.now()  # one fixed time for both runs: a claim must not depend on the clock

        def now_after_another_run_took_po1():
            POAlert.objects.filter(program_outcome__number=1).update(emailed_at=now)
            return now

        with mock.patch("alerts.services.timezone.now", side_effect=now_after_another_run_took_po1):
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(send_pending_alerts()["sent"], 1)
        if connection.vendor == "postgresql":  # the claim locks the rows; SQLite has no row locks
            self.assertTrue(any("FOR UPDATE" in q["sql"] for q in ctx.captured_queries))
        self.assertIn("PO2", mail.outbox[0].body)
        self.assertNotIn("PO1", mail.outbox[0].body)

    def test_unexpected_send_error_releases_the_alert(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        sync_alerts()
        for error in (RuntimeError("bug"), SystemExit(1)):  # SystemExit: the server stops this worker
            with mock.patch("alerts.services.send_mail", side_effect=error):
                with self.assertRaises(type(error)):
                    send_pending_alerts()
            self.assertIsNone(POAlert.objects.get().emailed_at)


class SendButtonTests(AlertTestBase):
    url = "/alerts/send/"

    def test_url_name_and_path(self):
        self.assertEqual(reverse("alerts:send"), self.url)

    def test_post_only(self):
        self.client.force_login(User.objects.get(username="head"))
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_admin_and_head_can_send_and_are_redirected_with_a_message(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        for username in ("admin", "head"):
            self.client.force_login(User.objects.get(username=username))
            response = self.client.post(self.url, follow=True)
            self.assertRedirects(response, reverse("scoring:department_dashboard"))
            self.assertContains(response, "E-mails:")
        self.assertEqual(len(mail.outbox), 1)  # the second click finds nothing new

    def test_students_and_instructors_get_403_and_anonymous_goes_to_login(self):
        for username in ("Batuhan", "instructor"):
            self.client.force_login(User.objects.get(username=username))
            self.assertEqual(self.client.post(self.url).status_code, 403, username)
        self.client.logout()
        response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_dashboard_shows_the_button_to_head(self):
        self.client.force_login(User.objects.get(username="head"))
        self.assertContains(self.client.get(reverse("scoring:department_dashboard")), "Send low-score alerts")


class CommandTests(AlertTestBase):
    def test_send_alerts_command(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        out = StringIO()
        call_command("send_alerts", stdout=out)
        self.assertIn("1 created", out.getvalue())
        self.assertIn("1 sent", out.getvalue())
        self.assertEqual(len(mail.outbox), 1)


class HeadViewTests(AlertTestBase):
    """The head can see who has a low PO: a table on the department dashboard and a badge on the report list."""

    def setUp(self):
        self.client.force_login(User.objects.get(username="head"))

    def dashboard(self):
        return self.client.get(reverse("scoring:department_dashboard"))

    def test_no_low_scores_message(self):
        response = self.dashboard()
        self.assertEqual(response.context["low_students"], [])
        self.assertContains(response, "No student has a program outcome below 60")

    def test_table_lists_the_student_and_pos_live_before_any_alert_is_sent(self):
        self.set_score(self.batuhan, 2, Decimal("45.54"))
        self.set_score(self.batuhan, 1, Decimal("50"))
        response = self.dashboard()
        rows = response.context["low_students"]
        self.assertEqual([row["student"] for row in rows], [self.batuhan])
        self.assertEqual([s.program_outcome.number for s in rows[0]["scores"]], [1, 2])
        self.assertFalse(rows[0]["emailed"])
        self.assertContains(response, "PO2: 45.5")
        self.assertContains(response, reverse("reporting:student_report", args=[self.batuhan.id]))
        self.assertContains(response, "not sent yet")

    def test_status_turns_to_sent_after_the_alerts_are_mailed(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        sync_alerts()
        send_pending_alerts()
        self.assertTrue(self.dashboard().context["low_students"][0]["emailed"])

        self.set_score(self.batuhan, 3, Decimal("20"))  # a new low PO that was not mailed yet
        self.assertFalse(self.dashboard().context["low_students"][0]["emailed"])

    def test_a_user_who_is_no_longer_a_student_drops_out(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        sync_alerts()
        User.objects.filter(pk=self.batuhan.pk).update(role=User.Role.HEAD, student_number=None)
        self.assertEqual(self.dashboard().context["low_students"], [])
        self.assertEqual(sync_alerts()["deleted"], 1)
        self.assertEqual(send_pending_alerts()["sent"], 0)

    def test_report_list_shows_a_low_po_badge(self):
        self.set_score(self.batuhan, 1, Decimal("50"))
        self.set_score(self.batuhan, 2, Decimal("40"))
        response = self.client.get(reverse("reporting:student_list"))
        counts = {s.username: s.low_pos for s in response.context["students"]}
        self.assertEqual(counts["Batuhan"], 2)
        self.assertEqual(counts["Ali"], 0)
        self.assertContains(response, "2 low POs")


class DashboardWarningTests(AlertTestBase):
    def test_warning_lists_low_pos(self):
        self.set_score(self.batuhan, 1, Decimal("50.04"))
        StudentPOScore.objects.filter(student=self.batuhan, program_outcome__number=2).update(
            score=Decimal("40"), is_incomplete=True
        )
        self.client.force_login(self.batuhan)
        response = self.client.get(reverse("scoring:student_dashboard"))
        self.assertContains(response, "Low score alert")
        self.assertContains(response, "50.0")
        self.assertContains(response, "some grades are missing")
        self.assertContains(response, reverse("reporting:my_report"))
        self.assertEqual([row["po"].number for row in response.context["low_scores"]], [1, 2])

    def test_no_warning_without_a_low_score(self):
        self.set_score(self.batuhan, 1, Decimal("30"))  # low for Batuhan only
        self.client.force_login(self.ali)
        self.assertNotContains(self.client.get(reverse("scoring:student_dashboard")), "Low score alert")
