"""PostgreSQL-only: grading_grade is hash-partitioned by enrollment_id (migration 0004)."""

import re
from decimal import Decimal
from io import StringIO
from unittest import skipUnless

from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from curriculum.models import Assessment
from grading.models import Enrollment, Grade

IS_POSTGRES = connection.vendor == "postgresql"


@skipUnless(IS_POSTGRES, "Partitioning is only applied on PostgreSQL")
class GradePartitioningTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0)

    def query(self, sql):
        with connection.cursor() as cur:
            cur.execute(sql)
            return cur.fetchall()

    def test_table_is_partitioned_into_four_partitions(self):
        self.assertEqual(
            self.query("SELECT count(*) FROM pg_partitioned_table WHERE partrelid = 'grading_grade'::regclass"),
            [(1,)],
        )
        partitions = self.query(
            "SELECT inhrelid::regclass::text FROM pg_inherits WHERE inhparent = 'grading_grade'::regclass"
        )
        self.assertEqual(len(partitions), 4)

    def test_orm_assigns_ids_and_unique_pair_still_holds(self):
        enrollment = Enrollment.objects.first()
        assessment = Assessment.objects.filter(offering=enrollment.offering).first()
        Grade.objects.filter(enrollment=enrollment, assessment=assessment).delete()
        grade = Grade.objects.create(enrollment=enrollment, assessment=assessment, score=Decimal("77"))
        self.assertIsNotNone(grade.id)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Grade.objects.create(enrollment=enrollment, assessment=assessment, score=Decimal("50"))

    def test_filter_by_enrollment_reads_one_partition(self):
        enrollment = Enrollment.objects.first()
        plan = Grade.objects.filter(enrollment=enrollment).explain()
        self.assertEqual(len(set(re.findall(r"grading_grade_p[0-3]", plan))), 1, plan)

    def test_id_sequence_is_found_for_django(self):
        self.assertIsNotNone(self.query("SELECT pg_get_serial_sequence('grading_grade', 'id')")[0][0])

    def test_db_stats_counts_the_partitions(self):
        # The parent of a partitioned table stores nothing; db_stats must add up the partitions.
        out = StringIO()
        call_command("db_stats", stdout=out)
        line = next(row for row in out.getvalue().splitlines() if row.startswith("grading_grade "))
        self.assertNotIn("0 bytes", line)
