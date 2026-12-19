"""API кабинета менеджера v1: /api/manage/v1/… (BL-58)."""

from django.urls import path

from . import views

app_name = "manage_api"

urlpatterns = [
    path("me/", views.MeView.as_view(), name="me"),
    path("roster/", views.RosterView.as_view(), name="roster"),
    path("athletes/<int:athlete_id>/", views.AthleteView.as_view(), name="athlete"),
]
