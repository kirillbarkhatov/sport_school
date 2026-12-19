"""Выгрузки кабинета менеджера (BL-58, C4). Каждая выгрузка пишется в `AuditLog` (`manage_export`, вид и число
строк, без персональных данных).

- состав и документы сезона — XLSX, колонки как в таблице клуба: ФИО, дата рождения, справка до, страховка до,
  свидетельство, ОМС;
- списки групп — XLSX, лист на группу;
- именная заявка — DOCX по возрастным группам, разделы «Женщины» и «Мужчины» (структура заявки клуба; форму
  федерации владелец может прислать позже — тогда заменить шаблон);
- документы к старту — ZIP действующих документов с файлами по заявке на соревнование.
"""

from __future__ import annotations

import io
import re
import zipfile

from django.utils import timezone

from access.services import audit
from school import document_status as ds
from school.models import AthleteDocument, CompetitionEntry, DocumentType, Group

from . import roster as builders

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ZIP = "application/zip"
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def safe_name(value: str) -> str:
    return _UNSAFE.sub(" ", value).strip()[:80] or "файл"


def _fio(row: dict) -> str:
    return " ".join(x for x in (row["surname"], row["name"], row["middlename"]) if x)


def _cell(doc: dict):
    if doc["valid_until"]:
        return doc["valid_until"]
    if doc["link_id"]:
        return (
            "есть (оригинал у клуба)"
            if not doc["has_file"]
            else ("есть" if doc["status"] == ds.OK else "срок не указан")
        )
    return "нет"


def roster_xlsx(organization, season: str, *, actor) -> tuple[bytes, str]:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    data = builders.roster(organization, season)
    wb = Workbook()
    ws = wb.active
    ws.title = f"Состав {data['season_label']}".replace("/", "-")
    ws.append(
        [
            "№",
            "ФИО",
            "Дата рождения",
            "Возрастная группа",
            "Группы",
            *[d["label"] for d in data["summary"]["documents"]],
        ]
    )
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for n, row in enumerate(data["rows"], start=1):
        ws.append(
            [
                n,
                _fio(row),
                row["date_of_birth"],
                row["age_group"],
                ", ".join(row["groups"]),
                *[_cell(d) for d in row["documents"]],
            ]
        )
        line = ws.max_row
        for col in range(3, 10):
            if hasattr(ws.cell(line, col).value, "year"):
                ws.cell(line, col).number_format = "DD.MM.YYYY"
    for column, width in zip("ABCDEFGHI", (5, 34, 14, 14, 22, 18, 16, 22, 16), strict=True):
        ws.column_dimensions[column].width = width
    ws.freeze_panes = "C2"
    buffer = io.BytesIO()
    wb.save(buffer)
    audit(
        organization, actor, "manage_export", "export", "roster", kind="roster", season=season, rows=len(data["rows"])
    )
    return buffer.getvalue(), f"sostav_{season}.xlsx"


def groups_xlsx(organization, *, actor) -> tuple[bytes, str]:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    wb.remove(wb.active)
    total = 0
    for group in Group.objects.filter(organization=organization).prefetch_related("athletes__person").order_by("name"):
        ws = wb.create_sheet(safe_name(group.name)[:31])
        ws.append(["№", "ФИО", "Дата рождения"])
        for cell in ws[1]:
            cell.font = Font(bold=True)
        athletes = sorted(group.athletes.all(), key=lambda a: (a.person.surname, a.person.name))
        for n, athlete in enumerate(athletes, start=1):
            p = athlete.person
            ws.append([n, " ".join(x for x in (p.surname, p.name, p.middlename) if x), p.date_of_birth])
            ws.cell(ws.max_row, 3).number_format = "DD.MM.YYYY"
        ws.column_dimensions["B"].width = 34
        ws.column_dimensions["C"].width = 14
        total += len(athletes)
    if not wb.sheetnames:
        wb.create_sheet("Групп нет")
    buffer = io.BytesIO()
    wb.save(buffer)
    audit(organization, actor, "manage_export", "export", "groups", kind="groups", rows=total)
    return buffer.getvalue(), "gruppy.xlsx"


def application_docx(organization, season: str, *, actor) -> tuple[bytes, str]:
    from docx import Document as Docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    data = builders.roster(organization, season)
    doc = Docx()
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(11)
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run(f"Именная заявка\n{organization.name}\nсезон {data['season_label']}")
    run.bold = True
    by_gender = {"female": "Женщины", "male": "Мужчины"}
    for gender, heading in by_gender.items():
        rows = [r for r in data["rows"] if r["gender"] == gender]
        if not rows:
            continue
        doc.add_heading(heading, level=2)
        for age in sorted({r["age_group"] for r in rows}, reverse=True):
            doc.add_paragraph(age).runs[0].bold = True
            group_rows = [r for r in rows if r["age_group"] == age]
            table = doc.add_table(rows=1, cols=4)
            table.style = "Table Grid"
            for cell, text in zip(table.rows[0].cells, ("№", "Фамилия, имя", "Дата рождения", "Разряд"), strict=True):
                cell.text = text
                cell.paragraphs[0].runs[0].bold = True
            for n, row in enumerate(group_rows, start=1):
                cells = table.add_row().cells
                cells[0].text = str(n)
                cells[1].text = f"{row['surname']} {row['name']}".strip()
                cells[2].text = row["date_of_birth"].strftime("%d.%m.%Y") if row["date_of_birth"] else ""
                cells[3].text = row["rank"]
    without = [r for r in data["rows"] if r["gender"] not in by_gender]
    if without:
        doc.add_paragraph(f"Не указан пол: {len(without)} — дополните карточки.")
    buffer = io.BytesIO()
    doc.save(buffer)
    audit(
        organization,
        actor,
        "manage_export",
        "export",
        "application",
        kind="application",
        season=season,
        rows=len(data["rows"]),
    )
    return buffer.getvalue(), f"zayavka_{season}.docx"


def competitions(organization, limit: int = 30) -> list[dict]:
    from django.db.models import Count

    from school.models import Competition

    today = timezone.localdate()
    queryset = (
        Competition.objects.filter(organization=organization)
        .annotate(entries_count=Count("entries"))
        .filter(entries_count__gt=0)
        .order_by("-start_date", "-date", "-pk")[:limit]
    )
    out = []
    for c in queryset:
        start = c.start_date or c.date
        out.append(
            {
                "id": c.pk,
                "name": c.name,
                "date": start,
                "entries": c.entries_count,
                "upcoming": bool(start and start >= today),
            }
        )
    return out


def competition_zip(organization, competition, *, actor) -> tuple[bytes, str]:
    entries = list(
        CompetitionEntry.objects.filter(competition=competition)
        .select_related("athlete__person")
        .order_by("athlete__person__surname", "athlete__person__name")
    )
    athletes = {e.athlete_id: e.athlete for e in entries}
    links = (
        AthleteDocument.objects.filter(
            athlete_id__in=athletes, is_actual=True, doc_type__in=ds.SEASON_DOCUMENTS, document__isnull=False
        )
        .select_related("document")
        .order_by("athlete_id", "doc_type")
    )
    buffer = io.BytesIO()
    files = 0
    missing = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        have = set()
        for link in links:
            athlete = athletes[link.athlete_id]
            folder = safe_name(f"{athlete.person.surname} {athlete.person.name}")
            ext = (link.document.original_name or link.document.file.name).rsplit(".", 1)[-1].lower()[:5] or "bin"
            try:
                with link.document.file.open("rb") as fh:
                    archive.writestr(f"{folder}/{safe_name(DocumentType(link.doc_type).label)}.{ext}", fh.read())
            except OSError:
                continue
            have.add((link.athlete_id, link.doc_type))
            files += 1
        for athlete_id, athlete in athletes.items():
            lacking = [DocumentType(t).label for t in ds.SEASON_DOCUMENTS if (athlete_id, t) not in have]
            if lacking:
                missing.append(f"{athlete.person.surname} {athlete.person.name}: {', '.join(lacking)}")
        archive.writestr(
            "нет файла.txt", "\n".join(missing) or "У всех заявленных спортсменов есть файлы документов сезона.\n"
        )
    audit(
        organization,
        actor,
        "manage_export",
        "competition",
        competition.pk,
        kind="competition_documents",
        athletes=len(athletes),
        files=files,
    )
    return buffer.getvalue(), f"dokumenty_start_{competition.pk}.zip"
