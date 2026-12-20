"""BL-71: нормализация контактов `Person` (только данные).

- `telegram` — ник в нижнем регистре вместо ссылки; `tg://user?id=` — в пустой `telegram_id`. Обратная — ссылка
  `https://t.me/<ник>`.
- `phone` — `+7XXXXXXXXXX`, если в номере 11 цифр (обратная не нужна — формат совместим со старым кодом).
- `comment` — пусто, если весь комментарий — слово роли, совпадающее с `FamilyMember.relation` этого человека
  (роль хранится в семье). Обратная — noop."""

import re

from django.db import migrations

URL = re.compile(r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/(?P<value>[^/?#]+)", re.I)
DEEP = re.compile(r"^tg://user\?id=(?P<id>\d+)$", re.I)
RELATION_WORDS = {
    "mother": {"mother", "мама", "мать"},
    "father": {"father", "папа", "отец"},
    "son": {"son", "сын"},
    "daughter": {"daughter", "дочь"},
    "grandfather": {"grandfather", "дедушка", "дед"},
    "grandmother": {"grandmother", "бабушка"},
    "representative": {"representative", "представитель"},
    "guardian": {"guardian", "опекун"},
    "grandson": {"grandson", "внук"},
    "granddaughter": {"granddaughter", "внучка"},
}


def _digits(value):
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    elif len(digits) == 10:
        digits = "7" + digits
    return digits[-11:] if len(digits) >= 11 else digits


def forwards(apps, schema_editor):
    Person = apps.get_model("school", "Person")
    FamilyMember = apps.get_model("school", "FamilyMember")
    relations = {}
    for person_id, relation in FamilyMember._base_manager.exclude(person_id=None).values_list("person_id", "relation"):
        relations.setdefault(person_id, set()).add(relation)

    for person in Person._base_manager.all().iterator():
        fields = []
        raw = (person.telegram or "").strip()
        if raw:
            deep = DEEP.match(raw)
            if deep:
                if not person.telegram_id:
                    person.telegram_id = int(deep.group("id"))
                    fields.append("telegram_id")
                person.telegram = None
                fields.append("telegram")
            else:
                match = URL.match(raw)
                value = (match.group("value") if match else raw).lstrip("@").strip().lower()
                if value and not value.isdigit() and not value.startswith("+") and value != person.telegram:
                    person.telegram = value
                    fields.append("telegram")
        if person.phone:
            digits = _digits(person.phone)
            if len(digits) == 11 and person.phone != f"+{digits}":
                person.phone = f"+{digits}"
                fields.append("phone")
        comment = (person.comment or "").strip().lower()
        if comment and any(comment in RELATION_WORDS.get(r, ()) for r in relations.get(person.pk, ())):
            person.comment = ""
            fields.append("comment")
        if fields:
            Person._base_manager.filter(pk=person.pk).update(**{f: getattr(person, f) for f in fields})


def backwards(apps, schema_editor):
    Person = apps.get_model("school", "Person")
    for person in Person._base_manager.exclude(telegram__isnull=True).exclude(telegram="").iterator():
        value = person.telegram.strip()
        if "/" not in value and not value.startswith(("tg:", "+")):
            Person._base_manager.filter(pk=person.pk).update(telegram=f"https://t.me/{value}")


class Migration(migrations.Migration):
    dependencies = [("school", "0061_family_profiles_backfill")]

    operations = [migrations.RunPython(forwards, backwards)]
