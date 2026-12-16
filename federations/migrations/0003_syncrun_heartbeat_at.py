from django.db import migrations, models


class Migration(migrations.Migration):
    """C12: отметка хода запуска. Только добавляет необязательное поле — старый код его не читает."""

    dependencies = [
        ("federations", "0002_seed_sources"),
    ]

    operations = [
        migrations.AddField(
            model_name="syncrun",
            name="heartbeat_at",
            field=models.DateTimeField(
                blank=True,
                help_text="Обновляется по ходу сбора; запуск «Идёт» без свежей отметки считается прерванным (C12)",
                null=True,
                verbose_name="Последняя отметка",
            ),
        ),
    ]
