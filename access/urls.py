from django.urls import path

from . import views

app_name = "access"

urlpatterns = [
    path("", views.AccessPageView.as_view(), name="page"),
    path("<str:action>/", views.AccessActionView.as_view(), name="action"),
]
