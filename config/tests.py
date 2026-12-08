import os
import subprocess
import sys
import warnings
from unittest import mock

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db.utils import OperationalError
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from config.replica import choose_read_db, read_db, replica_reachable
from config.settings import DEV_SECRET_KEY, check_secret_key, use_postgres


def reachable():
    return True


def unreachable():
    return False


class DatabaseChoiceTests(SimpleTestCase):
    def choose(self, use_sqlite=False, debug=False, reachable=reachable):
        return use_postgres(use_sqlite=use_sqlite, debug=debug, reachable=reachable, where="db:5432")

    def test_postgres_when_reachable(self):
        self.assertTrue(self.choose(debug=False))
        self.assertTrue(self.choose(debug=True))

    def test_use_sqlite_forces_sqlite_without_probing(self):
        def must_not_probe():
            raise AssertionError("probed")

        self.assertFalse(self.choose(use_sqlite=True, debug=False, reachable=must_not_probe))

    def test_development_falls_back_with_a_warning(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.assertFalse(self.choose(debug=True, reachable=unreachable))
        self.assertIn("falling back to SQLite", str(caught[0].message))

    def test_production_fails_fast(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "will not fall back to SQLite"):
            self.choose(debug=False, reachable=unreachable)


class SecretKeyTests(SimpleTestCase):
    STRONG = "x7Qp2LmN9vR4tY8wZ1aB3cD5eF6gH0jK-_sTuVwXyZaBcDeFgHiJ"

    def test_development_accepts_anything(self):
        self.assertEqual(check_secret_key(DEV_SECRET_KEY, debug=True), DEV_SECRET_KEY)

    def test_production_accepts_a_strong_key(self):
        self.assertEqual(check_secret_key(self.STRONG, debug=False), self.STRONG)

    def test_production_refuses_missing_default_or_weak_keys(self):
        for key in ["", DEV_SECRET_KEY, "short-key", "a" * 60]:
            with self.subTest(key=key), self.assertRaisesMessage(ImproperlyConfigured, "strong DJANGO_SECRET_KEY"):
                check_secret_key(key, debug=False)


PROXY = {"SECURE_PROXY_SSL_HEADER": ("HTTP_X_FORWARDED_PROTO", "https"), "ALLOWED_HOSTS": ["po.example.org"]}


class ProxyLoginTests(TestCase):
    """Behind an HTTPS proxy the browser sends Origin: https://...; Django must know the request was HTTPS."""

    def post_login_over_proxy(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="po.example.org", HTTP_X_FORWARDED_PROTO="https")
        client.get(reverse("accounts:login"))
        return client.post(
            reverse("accounts:login"),
            {"username": "nobody", "password": "x", "csrfmiddlewaretoken": client.cookies["csrftoken"].value},
            HTTP_ORIGIN="https://po.example.org",
        )

    @override_settings(ALLOWED_HOSTS=["po.example.org"])
    def test_without_the_proxy_header_setting_the_login_post_is_rejected(self):
        self.assertEqual(self.post_login_over_proxy().status_code, 403)

    @override_settings(**PROXY)
    def test_with_the_proxy_header_setting_the_login_post_passes_csrf(self):
        self.assertEqual(self.post_login_over_proxy().status_code, 200)  # wrong password: form again, not 403


class ReadReplicaTests(SimpleTestCase):
    """config/replica.py: read-only pages use the replica only when it is configured and answers."""

    def test_replica_when_configured_and_reachable(self):
        self.assertEqual(choose_read_db(configured=True, reachable=reachable), "replica")

    def test_primary_when_not_configured(self):
        def must_not_probe():
            raise AssertionError("an unconfigured replica must not be probed")

        self.assertEqual(choose_read_db(configured=False, reachable=must_not_probe), "default")

    def test_primary_when_replica_is_down(self):
        self.assertEqual(choose_read_db(configured=True, reachable=unreachable), "default")

    def test_stopped_replica_falls_back_without_error(self):
        broken = mock.Mock()
        broken.ensure_connection.side_effect = OperationalError("connection refused")
        with mock.patch("config.replica.connections", {"replica": broken}):
            with self.assertLogs("config.replica", "WARNING"):
                self.assertFalse(replica_reachable())

    def test_test_suite_runs_without_replica(self):
        self.assertEqual(read_db(), "default")


class BlankEnvironmentValueTests(SimpleTestCase):
    def test_blank_values_count_as_not_set(self):
        """A line such as DJANGO_SECRET_KEY= in .env must use the default, not crash at startup."""
        env = {**os.environ, "DJANGO_DEBUG": "True", "USE_SQLITE": "True"}
        env.update({"DJANGO_SECRET_KEY": "", "POSTGRES_PORT": "", "EMAIL_PORT": ""})
        code = "import config.settings as s; print(s.SECRET_KEY == s.DEV_SECRET_KEY, s.DB_PORT, s.EMAIL_PORT)"
        result = subprocess.run(
            [sys.executable, "-c", code], env=env, cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["True", "5432", "25"])
