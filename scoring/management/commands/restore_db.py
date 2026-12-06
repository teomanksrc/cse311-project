"""Restore a dump made by backup_db. DESTRUCTIVE: replaces the current contents of the database.

python manage.py restore_db backups/po_system_20261115_120000.dump --yes
"""

import shlex
import subprocess
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

DB_SERVICE = "db"  # service name in docker-compose.yml


class Command(BaseCommand):
    help = "Restore a pg_dump file into the database (replaces everything, in one transaction)."

    def add_arguments(self, parser):
        parser.add_argument("file", help="Path to a .dump file made by backup_db")
        parser.add_argument("--yes", action="store_true", help="Confirm that the current data may be overwritten")

    def handle(self, *args, **options):
        if not options["yes"]:
            raise CommandError("This overwrites the current database. Run again with --yes to confirm.")
        if connection.vendor != "postgresql":
            raise CommandError("restore_db needs PostgreSQL.")
        source = Path(options["file"])
        if not source.is_file():
            raise CommandError(f"File not found: {source}")
        db = settings.DATABASES["default"]
        # One transaction inside the container: drop the whole public schema, then replay the dump as SQL
        # (pg_restore -f - turns the dump read from stdin into SQL). COMMIT is sent only if pg_restore
        # succeeded; if it failed (broken file) we send a statement that raises an error instead. With
        # ON_ERROR_STOP psql then stops and the transaction is rolled back, so the database is either fully
        # replaced or not changed at all. Dropping the schema (instead of pg_restore --clean) also works for
        # the partitioned grading_grade table, whose partitions have inherited constraints --clean cannot drop.
        user, name = shlex.quote(db["USER"]), shlex.quote(db["NAME"])
        script = (
            "{ echo 'BEGIN; DROP SCHEMA public CASCADE; CREATE SCHEMA public;';"
            " if pg_restore --no-owner -f -; then echo 'COMMIT;';"
            " else echo \"DO 'BEGIN RAISE EXCEPTION ''pg_restore failed''; END';\"; fi; }"
            f" | psql -q -U {user} -d {name} -v ON_ERROR_STOP=1"
        )
        command = ["docker", "compose", "exec", "-T", DB_SERVICE, "sh", "-c", script]
        try:
            with open(source, "rb") as dump:
                result = subprocess.run(
                    command, stdin=dump, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=settings.BASE_DIR
                )
        except FileNotFoundError:
            raise CommandError("Docker is not installed or not on PATH.") from None
        if result.returncode != 0:
            message = result.stderr.decode(errors="replace").strip()
            raise CommandError(f"Restore failed, nothing was changed: {message}")
        self.stdout.write(self.style.SUCCESS(f"Restored {source} into {db['NAME']}."))
