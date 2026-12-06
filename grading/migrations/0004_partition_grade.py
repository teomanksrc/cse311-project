"""Hash-partition grading_grade on PostgreSQL (the SQLite dev fallback keeps a plain table).

Why enrollment_id: scoring/recompute.py reads grades with Grade.objects.filter(enrollment=...),
so one recompute only touches one partition.

The Django model does not change: it still sees a table with an "id" primary key.
"""

from django.db import migrations

PARTITIONS = 4


def read_definitions(cursor):
    """Constraints and plain indexes of grading_grade, exactly as PostgreSQL defines them now."""
    cursor.execute(
        """
        SELECT conname, pg_get_constraintdef(oid)
        FROM pg_constraint
        WHERE conrelid = 'grading_grade'::regclass AND conname <> 'grading_grade_pkey'
        ORDER BY contype  -- c (check), f (foreign key), u (unique)
        """
    )
    constraints = cursor.fetchall()
    # Indexes that back a constraint are re-created together with that constraint.
    cursor.execute(
        """
        SELECT indexdef FROM pg_indexes
        WHERE tablename = 'grading_grade'
          AND indexname NOT IN (SELECT conname FROM pg_constraint WHERE conrelid = 'grading_grade'::regclass)
        """
    )
    indexes = [row[0] for row in cursor.fetchall()]
    return constraints, indexes


def create_partitioned_table(cursor):
    cursor.execute(
        """
        CREATE TABLE grading_grade (
            id bigint NOT NULL,
            score numeric(5, 2) NOT NULL,
            assessment_id bigint NOT NULL,
            enrollment_id bigint NOT NULL
        ) PARTITION BY HASH (enrollment_id)
        """
    )
    for remainder in range(PARTITIONS):
        cursor.execute(
            f"CREATE TABLE grading_grade_p{remainder} PARTITION OF grading_grade "
            f"FOR VALUES WITH (MODULUS {PARTITIONS}, REMAINDER {remainder})"
        )


def create_id_sequence(cursor):
    # A plain sequence instead of an identity column: identity columns on partitioned
    # tables need PostgreSQL 17, and production may run another version.
    cursor.execute("CREATE SEQUENCE grading_grade_id_seq OWNED BY grading_grade.id")
    cursor.execute("ALTER TABLE grading_grade ALTER COLUMN id SET DEFAULT nextval('grading_grade_id_seq')")
    cursor.execute("SELECT setval('grading_grade_id_seq', COALESCE((SELECT MAX(id) FROM grading_grade), 0) + 1, false)")


def forward(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        # Read the definitions first: after the rename they would point at the old table.
        constraints, indexes = read_definitions(cursor)

        cursor.execute("ALTER TABLE grading_grade RENAME TO grading_grade_old")
        create_partitioned_table(cursor)
        cursor.execute(
            "INSERT INTO grading_grade (id, score, assessment_id, enrollment_id) "
            "SELECT id, score, assessment_id, enrollment_id FROM grading_grade_old"
        )
        cursor.execute("DROP TABLE grading_grade_old")  # frees the old names and the identity sequence

        # PostgreSQL requires the partition key in every primary key / unique constraint.
        # Ids stay unique because they all come from one sequence.
        cursor.execute("ALTER TABLE grading_grade ADD CONSTRAINT grading_grade_pkey PRIMARY KEY (id, enrollment_id)")
        for name, definition in constraints:
            cursor.execute(f'ALTER TABLE grading_grade ADD CONSTRAINT "{name}" {definition}')
        for index_definition in indexes:
            cursor.execute(index_definition)
        create_id_sequence(cursor)


class Migration(migrations.Migration):
    dependencies = [
        ("grading", "0003_alter_enrollment_student"),
    ]

    operations = [
        migrations.RunPython(forward, reverse_code=migrations.RunPython.noop),
    ]
