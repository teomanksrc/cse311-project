"""Which database a read-only page reads from: the read replica when there is one, else the primary.

The replica is a hot standby fed by PostgreSQL streaming replication (docker compose --profile replica).
It is a few milliseconds behind the primary, so only read-only pages of the department head use it
(department dashboard, PO coverage). Grade entry, the student dashboard and every write stay on
"default". One accepted exception: right after the "Refresh" button the dashboard may, for those few
milliseconds, still show the previous averages. See docs/scalability.md.
"""

import logging

from django.conf import settings
from django.db import connections
from django.db.utils import OperationalError

logger = logging.getLogger(__name__)


def choose_read_db(configured, reachable):
    """Pure decision, easy to test: the replica only if it is configured and answers."""
    if configured and reachable():
        return "replica"
    return "default"


def replica_reachable():
    try:
        connections["replica"].ensure_connection()
        return True
    except OperationalError:
        # Fault tolerance: a stopped replica must not break the page; the primary serves it instead.
        logger.warning("Read replica not reachable; reading from the primary.")
        return False


def read_db():
    return choose_read_db("replica" in settings.DATABASES, replica_reachable)
