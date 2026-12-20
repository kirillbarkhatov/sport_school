"""BL-71: уникальный Telegram ID человека в организации.

Перед созданием ограничения — проверка дублей: если они есть, миграция падает с понятным сообщением и ничего
не удаляет (сначала объединить карточки, BL-74). Таблица людей маленькая — индекс строится сразу."""

from django.db import migrations, models


def check_duplicates(apps, schema_editor):
    Person = apps.get_model("school", "Person")
    duplicates = (
        Person._base_manager.exclude(telegram_id=None)
        .values("organization_id", "telegram_id")
        .annotate(n=models.Count("id"))
        .filter(n__gt=1)
    )
    if duplicates.exists():
        groups = [
            f"организация {row['organization_id']}: {row['n']} карточки"
            for row in duplicates.order_by("organization_id")[:20]
        ]
        raise RuntimeError(
            "BL-71: у нескольких людей одной организации один Telegram ID — объедините карточки "
            "(поиск дублей или слияние) и повторите миграцию. Найдено групп: "
            f"{duplicates.count()} ({'; '.join(groups)})."
        )


class Migration(migrations.Migration):
    dependencies = [("school", "0062_person_contacts_normalize")]

    operations = [
        migrations.RunPython(check_duplicates, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="person",
            constraint=models.UniqueConstraint(
                condition=models.Q(telegram_id__isnull=False),
                fields=("organization", "telegram_id"),
                name="person_unique_org_telegram_id",
            ),
        ),
    ]
