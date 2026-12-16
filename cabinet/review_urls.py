from django.urls import path

from . import review

app_name = "document_review"

urlpatterns = [
    path("", review.ReviewListView.as_view(), name="list"),
    path("<int:pk>/file/", review.ReviewFileView.as_view(), name="file"),
    path("<int:pk>/action/", review.ReviewActionView.as_view(), name="action"),
]
