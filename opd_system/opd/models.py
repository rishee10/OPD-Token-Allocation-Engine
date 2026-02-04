from __future__ import annotations

from django.db import models
from django.utils import timezone


class Doctor(models.Model):
    name = models.CharField(max_length=120)
    department = models.CharField(max_length=120, blank=True, default="")
    is_active = models.BooleanField(default=True)

    def __str__(self) -> str:  
        return f"{self.name}"


class Slot(models.Model):
    """
    A fixed time window for a doctor with a hard max capacity.
    Elastic capacity is modelled via delay_minutes (reduces effective_capacity).
    """

    doctor = models.ForeignKey(Doctor, on_delete=models.CASCADE, related_name="slots")
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    capacity = models.PositiveIntegerField()
    delay_minutes = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ("doctor", "date", "start_time", "end_time")
        ordering = ("date", "start_time", "doctor_id")

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.doctor} {self.date} {self.start_time}-{self.end_time}"


class TokenSource(models.TextChoices):
    ONLINE = "online", "Online booking"
    WALK_IN = "walk_in", "Walk-in"
    PAID_PRIORITY = "paid_priority", "Paid priority"
    FOLLOW_UP = "follow_up", "Follow-up"
    EMERGENCY = "emergency", "Emergency"


class TokenStatus(models.TextChoices):
    REQUESTED = "requested", "Requested"
    ALLOCATED = "allocated", "Allocated"
    WAITLISTED = "waitlisted", "Waitlisted"
    CANCELLED = "cancelled", "Cancelled"
    NO_SHOW = "no_show", "No-show"
    CHECKED_IN = "checked_in", "Checked-in"
    COMPLETED = "completed", "Completed"


class Token(models.Model):
    """
    A patient's token request and (if successful) allocation to a slot.

    - desired_slot: what the request asked for (can be null for "earliest available")
    - allocated_slot: where it actually got scheduled (null when not scheduled)
    """

    patient_ref = models.CharField(max_length=64, blank=True, default="")
    source = models.CharField(max_length=20, choices=TokenSource.choices)

    doctor = models.ForeignKey(Doctor, on_delete=models.PROTECT, related_name="tokens")
    desired_slot = models.ForeignKey(
        Slot, on_delete=models.SET_NULL, null=True, blank=True, related_name="desired_tokens"
    )
    allocated_slot = models.ForeignKey(
        Slot, on_delete=models.SET_NULL, null=True, blank=True, related_name="allocated_tokens"
    )

    status = models.CharField(max_length=20, choices=TokenStatus.choices, default=TokenStatus.REQUESTED)
    priority_score = models.IntegerField(default=0)
    queue_position = models.PositiveIntegerField(null=True, blank=True)

    follow_up_of = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="follow_ups"
    )

    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:  # pragma: no cover
        return f"Token#{self.id} {self.source} {self.status}"


class TokenEventType(models.TextChoices):
    CREATED = "created", "Created"
    ALLOCATED = "allocated", "Allocated"
    WAITLISTED = "waitlisted", "Waitlisted"
    CANCELLED = "cancelled", "Cancelled"
    NO_SHOW = "no_show", "No-show"
    CHECKED_IN = "checked_in", "Checked-in"
    COMPLETED = "completed", "Completed"
    PREEMPTED = "preempted", "Preempted (moved due to higher priority)"
    REBALANCED = "rebalanced", "Rebalanced"


class TokenEvent(models.Model):
    token = models.ForeignKey(Token, on_delete=models.CASCADE, related_name="events")
    event_type = models.CharField(max_length=20, choices=TokenEventType.choices)
    note = models.TextField(blank=True, default="")
    from_slot = models.ForeignKey(Slot, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    to_slot = models.ForeignKey(Slot, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("created_at", "id")
