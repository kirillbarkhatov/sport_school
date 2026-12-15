"""C1: модели данных федераций — ключи в контексте источника, версии протоколов, сжатый HTML."""

import pytest
from django.db import IntegrityError, transaction

from federations.models import Competition, FedPage, FedSource, Protocol, RaceResult


@pytest.fixture
def sources():
    return FedSource.objects.get(code="fgsspb"), FedSource.objects.get(code="ski47")


@pytest.mark.django_db
def test_sources_seeded(sources):
    spb, lo = sources
    assert "fgsspb.ru" in spb.allowed_domains
    assert "ski47.ru" in lo.allowed_domains
    assert (spb.min_delay, spb.max_delay) == (2.0, 5.0)


@pytest.mark.django_db
def test_page_html_roundtrip_and_change_detection(sources):
    spb, _ = sources
    page = FedPage(source=spb, url="https://fgsspb.ru/calendar/")
    assert page.set_html("<p>Календарь</p>") is True
    page.save()
    page.refresh_from_db()
    assert page.get_html() == "<p>Календарь</p>"
    assert page.set_html("<p>Календарь</p>") is False
    assert page.set_html("<p>Календарь 2</p>") is True


@pytest.mark.django_db
def test_external_key_unique_per_source_only(sources):
    spb, lo = sources
    Competition.objects.create(source=spb, external_id="2026-12-29", title="Старт СПб")
    Competition.objects.create(source=lo, external_id="2026-12-29", title="Старт ЛО")
    with pytest.raises(IntegrityError), transaction.atomic():
        Competition.objects.create(source=spb, external_id="2026-12-29", title="Дубль")


@pytest.mark.django_db
def test_result_rows_kept_per_protocol_version(sources):
    spb, _ = sources
    comp = Competition.objects.create(source=spb, external_id="c1", title="Кубок")
    protocol = Protocol.objects.create(source=spb, competition=comp, external_id="p1", version=1)
    RaceResult.objects.create(protocol=protocol, version=1, row_index=1, name_raw="Участник Первый", total_ms=96030)
    RaceResult.objects.create(protocol=protocol, version=2, row_index=1, name_raw="Участник Первый", total_ms=95990)
    assert protocol.results.count() == 2
    with pytest.raises(IntegrityError), transaction.atomic():
        RaceResult.objects.create(protocol=protocol, version=2, row_index=1, name_raw="Дубль")
