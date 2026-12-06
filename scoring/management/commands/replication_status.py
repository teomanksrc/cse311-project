"""Show the state of streaming replication: python manage.py replication_status

On the primary, pg_stat_replication has one row per connected standby. On the replica (if configured
with POSTGRES_REPLICA_HOST), pg_is_in_recovery() is true while it is a standby and the replay delay
says how far behind the primary it is.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, connections
from django.db.utils import OperationalError

PRIMARY_SQL = """
    SELECT client_addr, state, sync_state, replay_lag
    FROM pg_stat_replication
    ORDER BY client_addr
"""

REPLICA_SQL = """
    SELECT pg_is_in_recovery(),
           pg_last_wal_replay_lsn(),
           now() - pg_last_xact_replay_timestamp()
"""


class Command(BaseCommand):
    help = "Show connected standbys (primary) and the replay state of the read replica (PostgreSQL only)."

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            raise CommandError("Replication needs PostgreSQL.")

        with connection.cursor() as cursor:
            cursor.execute(PRIMARY_SQL)
            standbys = cursor.fetchall()
        self.stdout.write(f"Primary: {len(standbys)} standby(s) connected")
        for addr, state, sync_state, lag in standbys:
            self.stdout.write(f"  {addr}  state={state}  sync={sync_state}  replay_lag={lag or '0'}")

        if "replica" not in connections.settings:
            self.stdout.write("Replica: not configured (set POSTGRES_REPLICA_HOST and POSTGRES_REPLICA_PORT)")
            return
        try:
            with connections["replica"].cursor() as cursor:
                cursor.execute(REPLICA_SQL)
                in_recovery, lsn, behind = cursor.fetchone()
        except OperationalError as exc:
            self.stdout.write(f"Replica: not reachable ({exc.__class__.__name__})")
            return
        role = "standby (read-only)" if in_recovery else "PROMOTED: now a primary of its own"
        self.stdout.write(f"Replica: {role}, replayed up to {lsn}")
        # Time since the last replayed commit: real lag while the primary is busy, idle time otherwise.
        if behind is None:
            self.stdout.write("  no transaction replayed since the replica started")
        else:
            self.stdout.write(f"  last transaction replayed {behind} ago")
