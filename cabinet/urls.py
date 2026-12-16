"""API Кабинета v1: /api/cabinet/v1/… (BL-37)."""

from django.urls import path

from . import views

app_name = "cabinet_api"

urlpatterns = [
    path("session/", views.SessionView.as_view(), name="session"),
    path("session/end/", views.SessionEndView.as_view(), name="session-end"),
    path("me/", views.MeView.as_view(), name="me"),
    path("consent/", views.ConsentView.as_view(), name="consent"),
    path("consent/revoke/", views.ConsentRevokeView.as_view(), name="consent-revoke"),
    path("athletes/", views.AthleteListView.as_view(), name="athletes"),
    path("athletes/<int:athlete_id>/", views.AthleteDetailView.as_view(), name="athlete"),
    path("athletes/<int:athlete_id>/trainings/", views.AthleteTrainingsView.as_view(), name="athlete-trainings"),
    path("athletes/<int:athlete_id>/documents/", views.AthleteDocumentsView.as_view(), name="athlete-documents"),
    path("submissions/<int:submission_id>/link/", views.SubmissionFileLinkView.as_view(), name="submission-link"),
    path("files/<str:token>/", views.SubmissionFileView.as_view(), name="submission-file"),
]
