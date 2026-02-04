from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from opd.engine import cancel_token, emergency_add, mark_no_show, rebalance_doctor_day, request_token
from opd.models import Doctor, Slot, Token, TokenSource


@dataclass(frozen=True)
class DoctorSpec:
    name: str
    department: str
    start_hour: int
    hours: int
    capacity_per_slot: int


class Command(BaseCommand):
    help = "Simulate one OPD day with 3 doctors (mixed sources, cancellations, no-shows, emergencies, delays)."

    def add_arguments(self, parser):
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--date", type=str, default=None, help="YYYY-MM-DD (default: today)")

    @transaction.atomic
    def handle(self, *args, **options):
        random.seed(int(options["seed"]))
        d = timezone.localdate() if not options["date"] else timezone.datetime.fromisoformat(options["date"]).date()

        specs = [
            DoctorSpec("Dr. Asha", "Medicine", 9, 4, 10),
            DoctorSpec("Dr. Bilal", "Ortho", 10, 3, 8),
            DoctorSpec("Dr. Chen", "ENT", 9, 5, 9),
        ]

        doctors: list[Doctor] = []
        for s in specs:
            doc, _ = Doctor.objects.get_or_create(name=s.name, defaults={"department": s.department, "is_active": True})
            doctors.append(doc)

        self.stdout.write(self.style.SUCCESS(f"Simulating OPD day: {d} (seed={options['seed']})"))

        # Build slots
        for doc, s in zip(doctors, specs):
            for i in range(s.hours):
                start = timezone.datetime(d.year, d.month, d.day, s.start_hour + i, 0).time()
                end = (timezone.datetime(d.year, d.month, d.day, s.start_hour + i, 0) + timedelta(hours=1)).time()
                Slot.objects.get_or_create(
                    doctor=doc,
                    date=d,
                    start_time=start,
                    end_time=end,
                    defaults={"capacity": s.capacity_per_slot, "delay_minutes": 0},
                )

        # Generate requests
        sources = [
            TokenSource.ONLINE,
            TokenSource.WALK_IN,
            TokenSource.PAID_PRIORITY,
            TokenSource.FOLLOW_UP,
        ]
        weights = [0.35, 0.35, 0.15, 0.15]

        created: list[int] = []
        for doc in doctors:
            day_slots = list(Slot.objects.filter(doctor=doc, date=d).order_by("start_time"))
            for n in range(35):  # demand > capacity to exercise waitlist
                source = random.choices(sources, weights=weights, k=1)[0]
                desired = random.choice(day_slots) if source == TokenSource.ONLINE else None
                res = request_token(
                    doctor=doc,
                    source=source,
                    patient_ref=f"{doc.id}-{n:03d}",
                    desired_slot=desired,
                )
                created.append(res.token_id)

        # Inject delays and emergencies mid-day
        for doc in doctors:
            mid = Slot.objects.filter(doctor=doc, date=d).order_by("start_time")[1]
            mid.delay_minutes = random.choice([0, 10, 20, 30])
            mid.save(update_fields=["delay_minutes"])
            rebalance_doctor_day(doctor=doc, date=d)

            # Two emergencies into the delayed (or mid) slot
            emergency_add(doctor=doc, slot=mid, patient_ref=f"{doc.id}-E1", note="sim_emergency_1")
            emergency_add(doctor=doc, slot=mid, patient_ref=f"{doc.id}-E2", note="sim_emergency_2")

        # Random cancellations + no-shows
        tokens = list(Token.objects.filter(id__in=created))
        for tok in random.sample(tokens, k=max(1, len(tokens) // 12)):
            cancel_token(token=tok, note="sim_cancel")
        for tok in random.sample(tokens, k=max(1, len(tokens) // 10)):
            mark_no_show(token=tok, note="sim_no_show")

        # Final rebalance
        for doc in doctors:
            rebalance_doctor_day(doctor=doc, date=d)

        # Summary
        for doc in doctors:
            self.stdout.write("")
            self.stdout.write(self.style.MIGRATE_HEADING(f"{doc.name} ({doc.department})"))
            for slot in Slot.objects.filter(doctor=doc, date=d).order_by("start_time"):
                allocated = Token.objects.filter(allocated_slot=slot, status__in=["allocated", "checked_in"]).count()
                waitlisted = Token.objects.filter(allocated_slot=slot, status="waitlisted").count()
                self.stdout.write(
                    f"- {slot.start_time}-{slot.end_time} cap={slot.capacity} delay={slot.delay_minutes} "
                    f"allocated={allocated} waitlist={waitlisted}"
                )


