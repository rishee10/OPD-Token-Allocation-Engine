from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("ui", views.ui, name="ui"),
    path("api/doctors", views.doctors, name="doctors"),
    path("api/slots", views.slots, name="slots"),
    path("api/tokens/request", views.request_token, name="request_token"),
    path("api/tokens/<int:token_id>/cancel", views.cancel_token, name="cancel_token"),
    path("api/tokens/<int:token_id>/no_show", views.no_show_token, name="no_show_token"),
    path("api/slots/<int:slot_id>/roster", views.slot_roster, name="slot_roster"),
    path("api/slots/<int:slot_id>/emergency", views.emergency_add, name="emergency_add"),
    path("api/doctors/<int:doctor_id>/rebalance", views.rebalance_doctor_day, name="rebalance_doctor_day"),
]


