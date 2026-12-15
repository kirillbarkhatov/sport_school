"""Публичное API трансляции v1: /api/live/v1/… (ADR-0001)."""

from django.urls import path

from . import catalog, views

app_name = "live_api"

urlpatterns = [
    path("events/", catalog.EventListView.as_view(), name="event-list"),
    path("search/", catalog.SearchView.as_view(), name="search"),
    path("schedule/", catalog.ScheduleView.as_view(), name="schedule"),
    path("telegram/me/", catalog.TelegramMeView.as_view(), name="telegram-me"),
    path("events/<str:token>/", views.EventView.as_view(), name="event"),
    path("events/<str:token>/final/", views.FinalProtocolView.as_view(), name="final"),
    path("events/<str:token>/groups/<int:group_id>/", views.GroupTableView.as_view(), name="group-table"),
    path(
        "events/<str:token>/groups/<int:group_id>/start-list/",
        views.StartListView.as_view(),
        name="group-start-list",
    ),
]
