"""API кабинета менеджера v1: /api/manage/v1/… (BL-58)."""

from django.urls import path

from . import views

app_name = "manage_api"

urlpatterns = [
    path("me/", views.MeView.as_view(), name="me"),
    path("roster/", views.RosterView.as_view(), name="roster"),
    path("options/", views.OptionsView.as_view(), name="options"),
    path("athletes/", views.AthleteCreateView.as_view(), name="athlete-create"),
    path("athletes/similar/", views.SimilarView.as_view(), name="athlete-similar"),
    path("athletes/<int:athlete_id>/", views.AthleteView.as_view(), name="athlete"),
    path("athletes/<int:athlete_id>/edit/", views.AthleteUpdateView.as_view(), name="athlete-update"),
    path("athletes/<int:athlete_id>/leave/", views.LeaveView.as_view(), name="athlete-leave"),
    path("athletes/<int:athlete_id>/return/", views.ReturnView.as_view(), name="athlete-return"),
    path("athletes/<int:athlete_id>/merge/", views.MergeView.as_view(), name="athlete-merge"),
    path("athletes/<int:athlete_id>/documents/", views.DocumentUploadView.as_view(), name="document-upload"),
    path("athletes/<int:athlete_id>/periods/", views.PeriodCreateView.as_view(), name="period-create"),
    path("athletes/<int:athlete_id>/photo/", views.PhotoView.as_view(), name="athlete-photo"),
    path("documents/<int:link_id>/", views.DocumentView.as_view(), name="document"),
    path("documents/<int:link_id>/link/", views.DocumentLinkView.as_view(), name="document-link"),
    path("documents/file/<str:token>/", views.DocumentFileView.as_view(), name="document-file"),
    path("periods/<int:period_id>/", views.PeriodView.as_view(), name="period"),
]
