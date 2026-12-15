"""B11: публичная ссылка открывает новое приложение; прежняя страница — по флагу в админке, без деплоя."""

import copy
from types import SimpleNamespace

import pytest
from django.contrib.admin.sites import site
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from results import services
from results.models import LiveFrontendSettings, ResultsEvent

from .fixtures import protocols

pytestmark = pytest.mark.django_db


@pytest.fixture
def event():
    event = ResultsEvent.objects.create(title="Кубок", source_kind=ResultsEvent.SourceKind.MANUAL)
    services.ingest_snapshot(event.pk, copy.deepcopy(protocols.format_a_two_runs()), now=timezone.now())
    services.set_status(event.pk, ResultsEvent.Status.RUNNING)
    event.refresh_from_db()
    return event


def _url(event, suffix=""):
    return reverse("results:public_live", kwargs={"token": event.public_token}) + suffix


def test_default_redirects_to_new_app_without_cache(client, event):
    assert not LiveFrontendSettings.objects.exists()  # без настроек — новое приложение
    response = client.get(_url(event))
    assert response.status_code == 302 and response["Location"] == f"/live/{event.public_token}"
    assert "no-store" in response["Cache-Control"]


def test_flag_switches_back_to_old_page_and_classic_always_works(client, event):
    LiveFrontendSettings.objects.create(public_frontend=LiveFrontendSettings.PublicFrontend.OLD)
    page = client.get(_url(event))
    assert page.status_code == 200 and "Кубок" in page.content.decode()
    LiveFrontendSettings.objects.update(public_frontend=LiveFrontendSettings.PublicFrontend.NEW)
    assert client.get(_url(event)).status_code == 302
    assert client.get(_url(event, "?classic=1")).status_code == 200


def test_unavailable_event_keeps_old_page_and_unknown_token_404(client, event):
    """Черновик и выключенная ссылка — прежняя страница 410: она сама покажет результаты, когда доступ вернут."""
    ResultsEvent.objects.filter(pk=event.pk).update(public_enabled=False)
    assert client.get(_url(event)).status_code == 410
    assert client.get(reverse("results:public_live", kwargs={"token": "нет-такого"})).status_code == 404


def test_settings_singleton_admin_superuser_only():
    LiveFrontendSettings(telegram_button=True).save()
    LiveFrontendSettings(telegram_button=False).save()
    assert LiveFrontendSettings.objects.count() == 1 and LiveFrontendSettings.load().telegram_button is False
    model_admin = site._registry[LiveFrontendSettings]
    request = RequestFactory().get("/")
    request.user = SimpleNamespace(is_superuser=True, is_staff=True)
    assert model_admin.has_change_permission(request) and not model_admin.has_add_permission(request)
    assert not model_admin.has_delete_permission(request)
    request.user = SimpleNamespace(is_superuser=False, is_staff=True)
    assert not model_admin.has_change_permission(request) and not model_admin.has_module_permission(request)
