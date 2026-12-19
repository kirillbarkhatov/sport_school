"""API Кабинета v1: /api/cabinet/v1/… (BL-37)."""

from django.urls import path

from . import views

app_name = "cabinet_api"

urlpatterns = [
    path("session/", views.SessionView.as_view(), name="session"),
    path("session/end/", views.SessionEndView.as_view(), name="session-end"),
    path("me/", views.MeView.as_view(), name="me"),
    path("me/data/", views.MyDataView.as_view(), name="my-data"),
    path("me/contacts/", views.MyContactsView.as_view(), name="my-contacts"),
    path("me/changes/", views.MyChangesView.as_view(), name="my-changes"),
    path("consent/", views.ConsentView.as_view(), name="consent"),
    path("consent/revoke/", views.ConsentRevokeView.as_view(), name="consent-revoke"),
    path("athletes/", views.AthleteListView.as_view(), name="athletes"),
    path("athletes/<int:athlete_id>/", views.AthleteDetailView.as_view(), name="athlete"),
    path("athletes/<int:athlete_id>/trainings/", views.AthleteTrainingsView.as_view(), name="athlete-trainings"),
    path("athletes/<int:athlete_id>/starts/", views.AthleteStartsView.as_view(), name="athlete-starts"),
    path(
        "athletes/<int:athlete_id>/starts/documents/<int:doc_id>/link/",
        views.StartDocumentLinkView.as_view(),
        name="start-document-link",
    ),
    path("athletes/<int:athlete_id>/documents/", views.AthleteDocumentsView.as_view(), name="athlete-documents"),
    path("athletes/<int:athlete_id>/invites/", views.AthleteInvitesView.as_view(), name="athlete-invites"),
    path(
        "athletes/<int:athlete_id>/invites/<int:invitation_id>/cancel/",
        views.AthleteInviteCancelView.as_view(),
        name="athlete-invite-cancel",
    ),
    path("submissions/<int:submission_id>/link/", views.SubmissionFileLinkView.as_view(), name="submission-link"),
    path(
        "athletes/<int:athlete_id>/documents/<int:link_id>/link/",
        views.AthleteDocumentLinkView.as_view(),
        name="athlete-document-link",
    ),
    path("files/doc/<str:token>/", views.AthleteDocumentFileView.as_view(), name="document-file"),
    path("files/start/<str:token>/", views.StartDocumentFileView.as_view(), name="start-file"),
    path("files/photo/<str:token>/", views.AthletePhotoView.as_view(), name="athlete-photo"),
    path("files/<str:token>/", views.SubmissionFileView.as_view(), name="submission-file"),
]
