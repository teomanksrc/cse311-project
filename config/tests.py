import warnings

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.settings import use_postgres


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
