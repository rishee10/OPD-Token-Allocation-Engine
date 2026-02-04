from django.contrib import admin

from .models import Doctor, Slot, Token, TokenEvent


@admin.register(Doctor)
class DoctorAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "department", "is_active")
    search_fields = ("name", "department")
    list_filter = ("is_active",)


@admin.register(Slot)
class SlotAdmin(admin.ModelAdmin):
    list_display = ("id", "doctor", "date", "start_time", "end_time", "capacity", "delay_minutes")
    list_filter = ("doctor", "date")
    ordering = ("-date", "start_time")


@admin.register(Token)
class TokenAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "doctor",
        "source",
        "status",
        "priority_score",
        "allocated_slot",
        "queue_position",
        "created_at",
    )
    list_filter = ("source", "status", "doctor")
    search_fields = ("patient_ref",)


@admin.register(TokenEvent)
class TokenEventAdmin(admin.ModelAdmin):
    list_display = ("id", "token", "event_type", "from_slot", "to_slot", "created_at")
    list_filter = ("event_type", "created_at")
