from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Iterable, Optional

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from .models import (
    Doctor,
    Slot,
    Token,
    TokenEvent,
    TokenEventType,
    TokenSource,
    TokenStatus,
)


SOURCE_PRIORITY: dict[str, int] = {
    TokenSource.EMERGENCY: 500,
    TokenSource.PAID_PRIORITY: 400,
    TokenSource.FOLLOW_UP: 300,
    TokenSource.WALK_IN: 200,
    TokenSource.ONLINE: 100,
}


def compute_priority_score(source: str) -> int:
    return SOURCE_PRIORITY.get(source, 0)


def _slot_duration_minutes(slot: Slot) -> int:
    start_dt = datetime.combine(slot.date, slot.start_time)
    end_dt = datetime.combine(slot.date, slot.end_time)
    return max(0, int((end_dt - start_dt).total_seconds() // 60))


def effective_capacity(slot: Slot) -> int:
    """
    Hard cap is slot.capacity.
    Elasticity is modeled by delays reducing effective capacity (never below 0).
    """
    dur = _slot_duration_minutes(slot)
    if dur <= 0:
        return 0
    lost = min(slot.delay_minutes, dur)
    ratio = (dur - lost) / dur
    return max(0, int(slot.capacity * ratio))


def _active_allocated_q() -> Q:
    return Q(status__in=[TokenStatus.ALLOCATED, TokenStatus.CHECKED_IN])


def _eligible_waitlist_q() -> Q:
    return Q(status=TokenStatus.WAITLISTED)


def _order_by_priority():
    # Higher priority_score first; earlier created_at first; stable by id.
    return ("-priority_score", "created_at", "id")


@dataclass(frozen=True)
class AllocationResult:
    token_id: int
    status: str
    allocated_slot_id: Optional[int]
    queue_position: Optional[int]
    note: str = ""


def _allocated_count(slot: Slot) -> int:
    return Token.objects.filter(allocated_slot=slot).filter(_active_allocated_q()).count()


def _next_slot_same_doctor(slot: Slot) -> Optional[Slot]:
    return (
        Slot.objects.filter(doctor=slot.doctor, date=slot.date)
        .filter(Q(start_time__gt=slot.start_time) | Q(start_time=slot.start_time, end_time__gt=slot.end_time))
        .order_by("start_time", "end_time")
        .first()
    )


def _emit(token: Token, event_type: str, *, note: str = "", from_slot: Slot | None = None, to_slot: Slot | None = None):
    TokenEvent.objects.create(token=token, event_type=event_type, note=note, from_slot=from_slot, to_slot=to_slot)


@transaction.atomic
def request_token(
    *,
    doctor: Doctor,
    source: str,
    patient_ref: str = "",
    desired_slot: Slot | None = None,
    follow_up_of: Token | None = None,
    for_date=None,
) -> AllocationResult:
    """
    Create a token request and try to allocate immediately.
    - If desired_slot is provided: allocate there if capacity, else waitlist there.
    - If desired_slot is None: allocate to earliest slot with capacity (same doctor, today), else waitlist earliest slot.
    """
    score = compute_priority_score(source)
    token = Token.objects.create(
        doctor=doctor,
        source=source,
        patient_ref=patient_ref,
        desired_slot=desired_slot,
        follow_up_of=follow_up_of,
        priority_score=score,
        status=TokenStatus.REQUESTED,
    )
    _emit(token, TokenEventType.CREATED)

    slots_qs = Slot.objects.filter(doctor=doctor)
    if desired_slot is not None:
        slots = [desired_slot]
    else:
        day = for_date or timezone.localdate()
        slots = list(slots_qs.filter(date=day).order_by("start_time", "end_time"))

    if not slots:
        token.status = TokenStatus.WAITLISTED
        token.save(update_fields=["status"])
        _emit(token, TokenEventType.WAITLISTED, note="No slots available to allocate; waitlisted without slot")
        return AllocationResult(token.id, token.status, None, None, "no_slots")

    for slot in slots:
        cap = effective_capacity(slot)
        if _allocated_count(slot) < cap:
            token.allocated_slot = slot
            token.status = TokenStatus.ALLOCATED
            token.queue_position = _allocated_count(slot) + 1
            token.save(update_fields=["allocated_slot", "status", "queue_position"])
            _emit(token, TokenEventType.ALLOCATED, to_slot=slot)
            return AllocationResult(token.id, token.status, slot.id, token.queue_position, "allocated")

    # No capacity; waitlist the first considered slot.
    wl_slot = slots[0]
    token.allocated_slot = wl_slot
    token.status = TokenStatus.WAITLISTED
    token.queue_position = None
    token.save(update_fields=["allocated_slot", "status", "queue_position"])
    _emit(token, TokenEventType.WAITLISTED, to_slot=wl_slot, note="Slot full; waitlisted")
    return AllocationResult(token.id, token.status, wl_slot.id, None, "waitlisted")


@transaction.atomic
def cancel_token(*, token: Token, note: str = "") -> None:
    if token.status in (TokenStatus.CANCELLED, TokenStatus.NO_SHOW, TokenStatus.COMPLETED):
        return
    slot = token.allocated_slot
    token.status = TokenStatus.CANCELLED
    token.save(update_fields=["status"])
    _emit(token, TokenEventType.CANCELLED, note=note, from_slot=slot)
    if slot:
        rebalance_slot(slot=slot)


@transaction.atomic
def mark_no_show(*, token: Token, note: str = "") -> None:
    if token.status in (TokenStatus.CANCELLED, TokenStatus.NO_SHOW, TokenStatus.COMPLETED):
        return
    slot = token.allocated_slot
    token.status = TokenStatus.NO_SHOW
    token.save(update_fields=["status"])
    _emit(token, TokenEventType.NO_SHOW, note=note, from_slot=slot)
    if slot:
        rebalance_slot(slot=slot)


@transaction.atomic
def emergency_add(*, doctor: Doctor, slot: Slot, patient_ref: str = "", note: str = "") -> AllocationResult:
    """
    Enforces hard cap by preempting the lowest-priority allocated token in the slot
    (moving it to WAITLISTED on the next slot if possible).
    """
    res = request_token(doctor=doctor, source=TokenSource.EMERGENCY, patient_ref=patient_ref, desired_slot=slot)
    if res.status != TokenStatus.ALLOCATED:
        # try preemption if slot is full
        cap = effective_capacity(slot)
        if cap <= 0:
            return AllocationResult(res.token_id, TokenStatus.WAITLISTED, slot.id, None, "slot_effective_capacity_zero")

        allocated = (
            Token.objects.select_for_update()
            .filter(allocated_slot=slot)
            .filter(_active_allocated_q())
            .order_by("priority_score", "-created_at", "id")
        )
        victim = allocated.first()
        if victim is None:
            return res

        next_slot = _next_slot_same_doctor(slot)
        if next_slot is None:
            return AllocationResult(res.token_id, TokenStatus.WAITLISTED, slot.id, None, "no_next_slot_to_preempt_into")

        # Create a new emergency token directly into slot, then move victim.
        emergency_token = Token.objects.select_for_update().get(id=res.token_id)
        emergency_token.allocated_slot = slot
        emergency_token.status = TokenStatus.ALLOCATED
        emergency_token.queue_position = min(cap, _allocated_count(slot) + 1)
        emergency_token.save(update_fields=["allocated_slot", "status", "queue_position"])
        _emit(emergency_token, TokenEventType.ALLOCATED, to_slot=slot, note=note or "emergency_preemption_used")

        old_slot = victim.allocated_slot
        victim.allocated_slot = next_slot
        victim.status = TokenStatus.WAITLISTED
        victim.queue_position = None
        victim.save(update_fields=["allocated_slot", "status", "queue_position"])
        _emit(victim, TokenEventType.PREEMPTED, from_slot=old_slot, to_slot=next_slot, note="Bumped by emergency")

        rebalance_slot(slot=slot)
        rebalance_slot(slot=next_slot)
        return AllocationResult(emergency_token.id, emergency_token.status, slot.id, emergency_token.queue_position, "allocated_with_preemption")

    if note:
        token = Token.objects.get(id=res.token_id)
        _emit(token, TokenEventType.ALLOCATED, note=note, to_slot=token.allocated_slot)
    return res


@transaction.atomic
def rebalance_slot(*, slot: Slot) -> None:
    """
    Ensures allocated_count <= effective_capacity, then fills remaining capacity from waitlist.
    """
    slot = Slot.objects.select_for_update().get(id=slot.id)
    cap = effective_capacity(slot)

    # If over capacity (e.g., delay reduced effective cap), push lowest priority out to next slot waitlist.
    while _allocated_count(slot) > cap:
        victim = (
            Token.objects.select_for_update()
            .filter(allocated_slot=slot)
            .filter(_active_allocated_q())
            .order_by("priority_score", "-created_at", "id")
            .first()
        )
        if victim is None:
            break
        next_slot = _next_slot_same_doctor(slot)
        if next_slot is None:
            break
        old_slot = victim.allocated_slot
        victim.allocated_slot = next_slot
        victim.status = TokenStatus.WAITLISTED
        victim.queue_position = None
        victim.save(update_fields=["allocated_slot", "status", "queue_position"])
        _emit(victim, TokenEventType.REBALANCED, from_slot=old_slot, to_slot=next_slot, note="Over cap; moved to next slot waitlist")

    # Fill from waitlist in priority order.
    while _allocated_count(slot) < cap:
        nxt = (
            Token.objects.select_for_update()
            .filter(allocated_slot=slot)
            .filter(_eligible_waitlist_q())
            .order_by(*_order_by_priority())
            .first()
        )
        if nxt is None:
            break
        nxt.status = TokenStatus.ALLOCATED
        nxt.queue_position = _allocated_count(slot) + 1
        nxt.save(update_fields=["status", "queue_position"])
        _emit(nxt, TokenEventType.ALLOCATED, to_slot=slot, note="Promoted from waitlist")


@transaction.atomic
def rebalance_doctor_day(*, doctor: Doctor, date) -> None:
    slots = list(Slot.objects.select_for_update().filter(doctor=doctor, date=date).order_by("start_time", "end_time"))
    for slot in slots:
        rebalance_slot(slot=slot)


