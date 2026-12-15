"""Источники BL-16: сайты федераций СПб и ЛО. Разделы-исключения из robots.txt проверяет клиент (C2)."""

from django.db import migrations

SOURCES = [
    {
        "code": "fgsspb",
        "name": "ФГС Санкт-Петербурга",
        "base_url": "https://fgsspb.ru/",
        "allowed_domains": ["fgsspb.ru", "www.fgsspb.ru"],
    },
    {
        "code": "ski47",
        "name": "ФГС Ленинградской области",
        "base_url": "https://ski47.ru/",
        "allowed_domains": ["ski47.ru", "www.ski47.ru"],
    },
]


def seed(apps, schema_editor):
    FedSource = apps.get_model("federations", "FedSource")
    for data in SOURCES:
        FedSource.objects.get_or_create(code=data["code"], defaults=data)


class Migration(migrations.Migration):
    dependencies = [("federations", "0001_initial")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
