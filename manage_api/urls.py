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
    path("athletes/search/", views.AthleteSearchView.as_view(), name="athlete-search"),
    path("athletes/<int:athlete_id>/", views.AthleteView.as_view(), name="athlete"),
    path("athletes/<int:athlete_id>/edit/", views.AthleteUpdateView.as_view(), name="athlete-update"),
    path("athletes/<int:athlete_id>/leave/", views.LeaveView.as_view(), name="athlete-leave"),
    path("athletes/<int:athlete_id>/return/", views.ReturnView.as_view(), name="athlete-return"),
    path("athletes/<int:athlete_id>/merge/", views.MergeView.as_view(), name="athlete-merge"),
    path(
        "athletes/<int:athlete_id>/external-candidates/",
        views.ExternalCandidatesView.as_view(),
        name="athlete-external-candidates",
    ),
    path(
        "athletes/<int:athlete_id>/external-links/", views.ExternalLinksView.as_view(), name="athlete-external-links"
    ),
    path(
        "athletes/<int:athlete_id>/external-links/<int:external_id>/reject/",
        views.ExternalRejectView.as_view(),
        name="athlete-external-reject",
    ),
    path("club/", views.ClubSettingsView.as_view(), name="club-settings"),
    path("athletes/<int:athlete_id>/visibility/", views.AthleteVisibilityView.as_view(), name="athlete-visibility"),
    path("people/ready/", views.ReadyView.as_view(), name="people-ready"),
    path("people/ready/<int:person_id>/invite/", views.ReadyInviteView.as_view(), name="people-ready-invite"),
    path("people/hints/", views.HintsView.as_view(), name="people-hints"),
    path("people/hints/<str:action>/", views.HintActionView.as_view(), name="people-hint-action"),
    path("people/federation/", views.FederationCandidatesView.as_view(), name="people-federation"),
    path("people/duplicates/", views.DuplicatesView.as_view(), name="people-duplicates"),
    path("people/duplicates/merge/", views.DuplicatesMergeView.as_view(), name="people-merge"),
    path("people/duplicates/dismiss/", views.DuplicatesDismissView.as_view(), name="people-duplicates-dismiss"),
    path("athletes/<int:athlete_id>/documents/", views.DocumentUploadView.as_view(), name="document-upload"),
    path("athletes/<int:athlete_id>/periods/", views.PeriodCreateView.as_view(), name="period-create"),
    path("athletes/<int:athlete_id>/photo/", views.PhotoView.as_view(), name="athlete-photo"),
    path("athletes/<int:athlete_id>/access/", views.AthleteAccessView.as_view(), name="athlete-access"),
    path(
        "athletes/<int:athlete_id>/access/resolve/",
        views.AthleteAccessResolveView.as_view(),
        name="athlete-access-resolve",
    ),
    path("documents/<int:link_id>/", views.DocumentView.as_view(), name="document"),
    path("documents/<int:link_id>/link/", views.DocumentLinkView.as_view(), name="document-link"),
    path(
        "documents/<int:link_id>/make-current/", views.DocumentMakeCurrentView.as_view(), name="document-make-current"
    ),
    path("documents/file/<str:token>/", views.DocumentFileView.as_view(), name="document-file"),
    path("periods/<int:period_id>/", views.PeriodView.as_view(), name="period"),
    path("files/", views.FilesView.as_view(), name="files"),
    path("files/<int:document_id>/", views.FileView.as_view(), name="file"),
    path("files/<int:document_id>/bind/", views.FileBindView.as_view(), name="file-bind"),
    path("files/<int:document_id>/link/", views.FileOpenView.as_view(), name="file-link"),
    path("files/content/<str:token>/", views.FileContentView.as_view(), name="file-content"),
    path("former/", views.FormerView.as_view(), name="former"),
    path("former/close/", views.FormerCloseView.as_view(), name="former-close"),
    path("transfer/", views.TransferView.as_view(), name="transfer"),
    path("exports/competitions/", views.ExportCompetitionsView.as_view(), name="export-competitions"),
    path(
        "exports/competitions/<int:competition_id>/documents.zip",
        views.ExportCompetitionZipView.as_view(),
        name="export-competition-zip",
    ),
    path("exports/<str:kind>/", views.ExportView.as_view(), name="export"),
    path("review/", views.ReviewView.as_view(), name="review"),
    path("review/<int:pk>/link/", views.ReviewLinkView.as_view(), name="review-link"),
    path("review/<int:pk>/accept/", views.ReviewAcceptView.as_view(), name="review-accept"),
    path("review/<int:pk>/reject/", views.ReviewRejectView.as_view(), name="review-reject"),
    path("review/file/<str:token>/", views.ReviewFileView.as_view(), name="review-file"),
    path("changes/", views.DataChangesView.as_view(), name="data-changes"),
    path("changes/<int:pk>/accept/", views.DataChangeAcceptView.as_view(), name="data-change-accept"),
    path("changes/<int:pk>/reject/", views.DataChangeRejectView.as_view(), name="data-change-reject"),
    path("coach/", views.CoachView.as_view(), name="coach"),
    path("coach/classes/<int:class_id>/attendance/", views.AttendanceView.as_view(), name="coach-attendance"),
    path("access/", views.AccessView.as_view(), name="access"),
    path("access/<str:action>/", views.AccessActionView.as_view(), name="access-action"),
]
