from __future__ import annotations

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from opd.engine import emergency_add, rebalance_slot, request_token
from opd.models import Doctor, Slot, Token, TokenSource, TokenStatus


class EngineTests(TestCase):
    def setUp(self):
        self.doc = Doctor.objects.create(name="Dr. Test", department="Test")
        d = timezone.localdate()
        self.slot1 = Slot.objects.create(
            doctor=self.doc,
            date=d,
            start_time=timezone.datetime(d.year, d.month, d.day, 9, 0).time(),
            end_time=(timezone.datetime(d.year, d.month, d.day, 9, 0) + timedelta(hours=1)).time(),
            capacity=2,
            delay_minutes=0,
        )
        self.slot2 = Slot.objects.create(
            doctor=self.doc,
            date=d,
            start_time=timezone.datetime(d.year, d.month, d.day, 10, 0).time(),
            end_time=(timezone.datetime(d.year, d.month, d.day, 10, 0) + timedelta(hours=1)).time(),
            capacity=2,
            delay_minutes=0,
        )

    def test_hard_cap_and_waitlist(self):
        r1 = request_token(doctor=self.doc, source=TokenSource.WALK_IN, desired_slot=self.slot1)
        r2 = request_token(doctor=self.doc, source=TokenSource.ONLINE, desired_slot=self.slot1)
        r3 = request_token(doctor=self.doc, source=TokenSource.ONLINE, desired_slot=self.slot1)
        self.assertEqual(r1.status, TokenStatus.ALLOCATED)
        self.assertEqual(r2.status, TokenStatus.ALLOCATED)
        self.assertEqual(r3.status, TokenStatus.WAITLISTED)

    def test_emergency_preempts_lowest_priority(self):
        request_token(doctor=self.doc, source=TokenSource.ONLINE, desired_slot=self.slot1)  # low priority
        request_token(doctor=self.doc, source=TokenSource.PAID_PRIORITY, desired_slot=self.slot1)  # higher priority
        res = emergency_add(doctor=self.doc, slot=self.slot1, patient_ref="E")
        self.assertEqual(res.status, TokenStatus.ALLOCATED)

        allocated = list(
            Token.objects.filter(allocated_slot=self.slot1, status=TokenStatus.ALLOCATED).order_by("-priority_score")
        )
        self.assertEqual(len(allocated), 2)


        self.assertTrue(any(t.source == TokenSource.EMERGENCY for t in allocated))

        bumped = Token.objects.get(source=TokenSource.ONLINE)
        self.assertEqual(bumped.status, TokenStatus.WAITLISTED)
        self.assertEqual(bumped.allocated_slot_id, self.slot2.id)

    def test_delay_reduces_effective_capacity_and_rebalances(self):
        request_token(doctor=self.doc, source=TokenSource.WALK_IN, desired_slot=self.slot1)
        request_token(doctor=self.doc, source=TokenSource.WALK_IN, desired_slot=self.slot1)
        self.slot1.delay_minutes = 30  # effective cap becomes floor(2 * 0.5) = 1
        self.slot1.save(update_fields=["delay_minutes"])

        rebalance_slot(slot=self.slot1)
        allocated = Token.objects.filter(allocated_slot=self.slot1, status=TokenStatus.ALLOCATED).count()
        self.assertEqual(allocated, 1)

