"""BL-56: актуализация состава по таблице клуба. Таблица и заявка — синтетические, создаются в тесте."""

import datetime as dt
import json

import openpyxl
import pytest
from django.core.management import call_command

from organizations.context import organization_context
from organizations.models import AuditLog, Organization
from school import clubs, roster_sync
from school.models import Athlete, AthleteDocument, Club, ClubMembership, Document, DocumentType, Group, Person
from tests.factories import AthleteFactory, org_club

pytestmark = pytest.mark.django_db

ROWS = [
    ("Тестова Анна Петровна", dt.date(2014, 2, 3)),  # есть в базе
    ("Пробный Ёжик Иванович", dt.date(2013, 4, 5)),  # есть дважды (дубль) — «Е» в базе
    ("Новикова Вера Сергеевна", dt.date(2015, 6, 7)),  # нет в базе
    ("Однофамилец Пётр", dt.date(2012, 1, 1)),  # в базе тот же ФИО, другая дата — неоднозначно
    ("Заглушкина Ольга", dt.date(2016, 6, 9)),  # в клубе, в базе дата-заглушка 01.01 — тот же человек
]


def _xlsx(path, rows=ROWS):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([None] * 7)
    ws.append([None, "ФИО", "Дата рождения", "Справка", "Страховка", "Свидетельство", "ОМС"])
    for i, (fio, born) in enumerate(rows, start=1):
        ws.append([i, fio, dt.datetime.combine(born, dt.time()), None, None, "да", None])
    ws.append([None, "Черновик Строка", None])  # ниже диапазона --rows
    wb.save(path)
    return path


@pytest.fixture
def org():
    return Organization.objects.get(slug="ksclub")


@pytest.fixture
def world(org):
    with organization_context(org):
        club = org_club(org)
        Person.objects.filter(club=club).update(club=None)  # в общей тестовой базе бывают чужие строки
        ClubMembership.objects.all().delete()
        other = Club.objects.create(name="Чужой клуб")
        anna = AthleteFactory(
            person__surname="Тестова", person__name="Анна", person__date_of_birth=dt.date(2014, 2, 3)
        )
        dup_a = AthleteFactory(
            person__surname="Пробный", person__name="Ежик", person__date_of_birth=dt.date(2013, 4, 5)
        )
        dup_b = AthleteFactory(person__surname="Пробный", person__name="Ежик", person__date_of_birth=None)
        Document.objects.create(file="documents/x.pdf", original_name="x.pdf")
        AthleteDocument.objects.create(
            athlete=dup_b, document=Document.objects.first(), doc_type=DocumentType.OMS, is_actual=True
        )
        namesake = AthleteFactory(
            person__surname="Однофамилец", person__name="Пётр", person__date_of_birth=dt.date(2010, 1, 1)
        )
        placeholder = AthleteFactory(
            person__surname="Заглушкина",
            person__name="Ольга",
            person__date_of_birth=dt.date(2016, 1, 1),
            person__club=club,
        )
        former = AthleteFactory(person__surname="Бывший", person__name="Олег", person__club=club)
        group = Group.objects.create(name="Группа сезона")
        group.athletes.add(former, anna)
        stranger = AthleteFactory(person__surname="Другой", person__name="Клуб", person__club=other)
        nobody = AthleteFactory(person__surname="Без", person__name="Клуба")
    return locals()


def _run(tmp_path, *extra):
    path = _xlsx(tmp_path / "roster.xlsx")
    report = tmp_path / "report.json"
    call_command(
        "sync_club_roster", "--org", "ksclub", "--source", str(path), "--rows", "3-7", "--report", str(report), *extra
    )
    return json.loads(report.read_text())


def test_dry_run_counts_and_writes_nothing(world, tmp_path, capsys):
    _run(tmp_path, "--dry-run")
    out = capsys.readouterr().out
    assert "roster: 5" in out and "found_rows: 3" in out and "found_cards: 4" in out and "dob_corrected: 1" in out
    assert "created: 1" in out and "merged_pairs: 1" in out and "ambiguous: 1" in out and "former_closed: 1" in out
    assert "Тестова" not in out  # в выводе только числа
    assert not ClubMembership.objects.exists() and Athlete.objects.filter(person__surname="Новикова").count() == 0


def test_apply_and_repeat_is_noop(world, org, tmp_path, capsys):
    rows = _run(tmp_path)
    club = world["club"]
    with organization_context(org):
        anna = world["anna"]
        assert clubs.current_club(anna).club == club
        keep = Athlete.objects.get(person__surname="Пробный")  # дубль объединён, осталась карточка с документом
        assert keep.pk == world["dup_b"].pk and keep.person.date_of_birth == dt.date(2013, 4, 5)
        new = Athlete.objects.get(person__surname="Новикова")
        assert new.person.gender == "female" and clubs.current_club(new).club == club
        assert not clubs.active_member_ids([world["namesake"].pk], org)
        world["placeholder"].person.refresh_from_db()
        assert world["placeholder"].person.date_of_birth == dt.date(2016, 6, 9)
        assert clubs.current_club(world["placeholder"]).club == club
        former = world["former"]
        former.person.refresh_from_db()
        assert former.person.club is None
        assert former.club_memberships.get().season_to == "2025-2026"
        assert list(world["group"].athletes.all()) == [anna]
        assert not world["stranger"].club_memberships.exists() and not world["nobody"].club_memberships.exists()
        world["stranger"].person.refresh_from_db()
        assert world["stranger"].person.club == world["other"]
    assert any(r["action"] == "заведена карточка" for r in rows)
    capsys.readouterr()

    _run(tmp_path)
    out = capsys.readouterr().out
    assert "created" not in out and "opened" not in out and "merged_pairs" not in out and "former_closed" not in out
    assert "already_member: 4" in out
    assert AuditLog.objects.filter(action="club_roster_sync").count() == 2


@pytest.mark.parametrize(
    ("surname", "middlename", "hint", "expected"),
    [
        ("Иванова", "Петровна", "", "female"),
        ("Иванов", "Петрович", "", "male"),
        ("Ким", "", "male", "male"),
        ("Петрова", "", "", "female"),
        ("Ким", "", "", ""),
    ],
)
def test_gender(surname, middlename, hint, expected):
    assert roster_sync.guess_gender(surname, middlename, hint) == expected


def test_application_ranks(tmp_path):
    import docx

    document = docx.Document()
    table = document.add_table(rows=0, cols=6)
    for cells in (
        ["№", "ФИО", "Год рождения", "Разряд", "Район", "ФСО"],
        ["Женщины 2014", "", "", "", "", ""],
        ["1", "Тестова Анна", "03.02.2014", "II", "Район", "Клуб"],
    ):
        row = table.add_row().cells
        for cell, text in zip(row, cells, strict=True):
            cell.text = text
    document.save(tmp_path / "app.docx")
    entries = roster_sync.read_application(tmp_path / "app.docx")
    entry = entries[("тестова", "анна", dt.date(2014, 2, 3))]
    assert entry.rank == "II" and entry.gender == "female"
