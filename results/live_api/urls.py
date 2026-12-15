"""Публичное API трансляции v1: /api/live/v1/… (ADR-0001)."""

from django.urls import path

from . import views

app_name = "live_api"

urlpatterns = [
    path("events/<str:token>/", views.EventView.as_view(), name="event"),
    path("events/<str:token>/groups/<int:group_id>/", views.GroupTableView.as_view(), name="group-table"),
    path(
        "events/<str:token>/groups/<int:group_id>/start-list/",
        views.StartListView.as_view(),
        name="group-start-list",
    ),
]
