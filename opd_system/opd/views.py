from __future__ import annotations

import json
from datetime import date as date_type

from django.http import HttpRequest, JsonResponse
from django.shortcuts import render
from django.utils.dateparse import parse_date, parse_time
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from .engine import emergency_add as engine_emergency_add
from .engine import rebalance_doctor_day as engine_rebalance_day
from .engine import request_token as engine_request_token
from .models import Doctor, Slot, Token, TokenSource


def _json_body(request: HttpRequest) -> dict:
    if not request.body:
        return {}
    return json.loads(request.body.decode("utf-8"))


@require_GET
def index(request: HttpRequest) -> JsonResponse:
    return JsonResponse(
        {
            "service": "opd-token-allocation",
            "endpoints": [
                "GET /api/doctors",
                "POST /api/doctors",
                "GET /api/slots",
                "POST /api/slots",
                "POST /api/tokens/request",
                "POST /api/tokens/{id}/cancel",
                "POST /api/tokens/{id}/no_show",
                "GET /api/slots/{id}/roster",
                "POST /api/slots/{id}/emergency",
                "POST /api/doctors/{id}/rebalance",
            ],
        }
    )


@require_GET
def ui(request: HttpRequest):
    return render(request, "opd/ui.html")


@csrf_exempt
@require_http_methods(["GET", "POST"])
def doctors(request: HttpRequest) -> JsonResponse:
    if request.method == "GET":
        items = list(Doctor.objects.all().values("id", "name", "department", "is_active"))
        return JsonResponse({"doctors": items})

    body = _json_body(request)
    doc = Doctor.objects.create(
        name=body.get("name", "").strip(),
        department=body.get("department", "").strip(),
        is_active=bool(body.get("is_active", True)),
    )
    return JsonResponse({"doctor": {"id": doc.id, "name": doc.name, "department": doc.department, "is_active": doc.is_active}})


@csrf_exempt
@require_http_methods(["GET", "POST"])
def slots(request: HttpRequest) -> JsonResponse:
    if request.method == "GET":
        doctor_id = request.GET.get("doctor_id")
        day = request.GET.get("date")
        qs = Slot.objects.all()
        if doctor_id:
            qs = qs.filter(doctor_id=int(doctor_id))
        if day:
            d = parse_date(day)
            if d:
                qs = qs.filter(date=d)
        items = list(
            qs.order_by("date", "start_time").values(
                "id",
                "doctor_id",
                "date",
                "start_time",
                "end_time",
                "capacity",
                "delay_minutes",
            )
        )
        return JsonResponse({"slots": items})

    body = _json_body(request)
    d: date_type | None = parse_date(body.get("date"))
    st = parse_time(body.get("start_time"))
    et = parse_time(body.get("end_time"))
    if not (d and st and et):
        return JsonResponse({"error": "Invalid date/start_time/end_time"}, status=400)

    slot = Slot.objects.create(
        doctor_id=int(body["doctor_id"]),
        date=d,
        start_time=st,
        end_time=et,
        capacity=int(body.get("capacity", 0)),
        delay_minutes=int(body.get("delay_minutes", 0)),
    )
    return JsonResponse({"slot": {"id": slot.id}})


@csrf_exempt
@require_http_methods(["POST"])
def request_token(request: HttpRequest) -> JsonResponse:
    body = _json_body(request)
    source = body.get("source")
    if source not in TokenSource.values:
        return JsonResponse({"error": "Invalid source"}, status=400)

    doctor = Doctor.objects.get(id=int(body["doctor_id"]))
    desired_slot = None
    if body.get("desired_slot_id") is not None:
        desired_slot = Slot.objects.get(id=int(body["desired_slot_id"]))

    for_date = None
    if body.get("date"):
        for_date = parse_date(body.get("date"))
        if not for_date:
            return JsonResponse({"error": "Invalid date (YYYY-MM-DD)"}, status=400)

    res = engine_request_token(
        doctor=doctor,
        source=source,
        patient_ref=body.get("patient_ref", ""),
        desired_slot=desired_slot,
        for_date=for_date,
    )
    return JsonResponse({"result": res.__dict__})


@csrf_exempt
@require_http_methods(["POST"])
def cancel_token(request: HttpRequest, token_id: int) -> JsonResponse:
    from .engine import cancel_token as engine_cancel

    tok = Token.objects.get(id=token_id)
    engine_cancel(token=tok, note="api_cancel")
    return JsonResponse({"ok": True})


@csrf_exempt
@require_http_methods(["POST"])
def no_show_token(request: HttpRequest, token_id: int) -> JsonResponse:
    from .engine import mark_no_show as engine_no_show

    tok = Token.objects.get(id=token_id)
    engine_no_show(token=tok, note="api_no_show")
    return JsonResponse({"ok": True})


@require_GET
def slot_roster(request: HttpRequest, slot_id: int) -> JsonResponse:
    slot = Slot.objects.get(id=slot_id)
    tokens = list(
        Token.objects.filter(allocated_slot=slot)
        .order_by("-priority_score", "created_at")
        .values("id", "patient_ref", "source", "status", "priority_score", "queue_position", "created_at")
    )
    return JsonResponse(
        {
            "slot": {
                "id": slot.id,
                "doctor_id": slot.doctor_id,
                "date": str(slot.date),
                "start_time": str(slot.start_time),
                "end_time": str(slot.end_time),
                "capacity": slot.capacity,
                "delay_minutes": slot.delay_minutes,
            },
            "tokens": tokens,
        }
    )


@csrf_exempt
@require_http_methods(["POST"])
def emergency_add(request: HttpRequest, slot_id: int) -> JsonResponse:
    body = _json_body(request)
    slot = Slot.objects.get(id=slot_id)
    doctor = slot.doctor
    res = engine_emergency_add(doctor=doctor, slot=slot, patient_ref=body.get("patient_ref", ""), note="api_emergency")
    return JsonResponse({"result": res.__dict__})


@csrf_exempt
@require_http_methods(["POST"])
def rebalance_doctor_day(request: HttpRequest, doctor_id: int) -> JsonResponse:
    body = _json_body(request)
    d = parse_date(body.get("date")) if body.get("date") else None
    if not d:
        return JsonResponse({"error": "date is required (YYYY-MM-DD)"}, status=400)
    doctor = Doctor.objects.get(id=doctor_id)
    engine_rebalance_day(doctor=doctor, date=d)
    return JsonResponse({"ok": True})
