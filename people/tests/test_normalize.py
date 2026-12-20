"""Шаг 0 BL-69: общий хелпер нормализации имён. Данные синтетические."""

import unicodedata

import pytest

from people.normalize import full_name_key, name_key, normalize_name, split_full_name


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Алёна", "алена"),
        ("  ПЕТРОВ   Пётр ", "петров петр"),
        ("Петрова-Водкина", "петрова водкина"),
        ("Петрова – Водкина", "петрова водкина"),
        ("О'Нил", "о'нил"),
        ("", ""),
        (None, ""),
        (unicodedata.normalize("NFD", "Йорик"), "йорик"),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


def test_split_full_name_keeps_protocol_order():
    assert split_full_name("СИДОРОВ Семён Ильич") == ("СИДОРОВ", "Семён", "Ильич")
    assert split_full_name("Сидоров, Семён") == ("Сидоров", "Семён", "")
    assert split_full_name("Сидоров") == ("Сидоров", "", "")
    assert split_full_name("") == ("", "", "")
    assert split_full_name("Сидоров-Петров Семён Ильич оглы") == ("Сидоров-Петров", "Семён", "Ильич оглы")


def test_name_key_ignores_case_yo_and_spaces():
    assert name_key("Сёмин", "  Пётр") == name_key("СЕМИН", "петр") == "семин петр"
    assert name_key("Сёмин", "Пётр", "Ильич") == "семин петр ильич"
    assert name_key("Сёмин", "Пётр", "") == "семин петр"


def test_full_name_key_from_protocol_caps():
    assert full_name_key("СЁМИН ПЁТР ИЛЬИЧ") == full_name_key("Семин Петр") == "семин петр"
