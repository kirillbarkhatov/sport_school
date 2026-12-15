"""Разбор страницы календарей ski47.ru (C3).

Страница содержит несколько календарей (`section.cal`): региональный ЛО и всероссийские разделы. В каждом —
календарная сетка (`.months`), фильтры, список событий (`.events` → `article.event`) и сводная таблица
(`.totals`). Событиями считаются только `article.event`: сетки и сводки дублируют их и не импортируются.

Две разметки событий:
- региональная: в шапке метка (РС, МС, РФ, НФ), `.place` — название, `.desc` — место; дисциплина и возрастные
  группы — в `.facts`;
- всероссийская: `.place` — город, `.desc` — название; вложенные старты — `ol.sched > li` (метка этапа или
  группы, дата, программа «1 GS M», «2 SL M, W», «GS · M,W»).

Стабильного ID у карточек нет. Ключ события: раздел + сезон + название + дисциплина (без даты, чтобы перенос
даты не создавал дубль); при повторе такого сочетания в разделе — порядковый суффикс.
"""

import re
from collections import Counter
from datetime import date

from lxml import html as lxml_html

from federations.parsers.base import (
    CompetitionRecord,
    ParseError,
    ParseResult,
    RaceRecord,
    clean,
    discipline_from_code,
    discipline_from_text,
    month_number,
    normalize_key,
)

#  Метки региональных стартов: НФ — неофициальные (физкультурные), остальные — официальные.
UNOFFICIAL_TAGS = {"НФ"}
OFFICIAL_TAGS = {"РС", "МС", "РФ"}

_GENDERS = {"M": "M", "М": "M", "W": "F", "F": "F", "Ж": "F"}


def _cls(name: str) -> str:
    return f"contains(concat(' ', normalize-space(@class), ' '), ' {name} ')"


def _text(node, xpath: str) -> str:
    found = node.xpath(xpath)
    return clean(found[0].text_content()) if found else ""


def _season(title: str) -> tuple[str, int | None, int | None]:
    m = re.search(r"(20\d\d)\s*[–—/-]\s*(\d{2,4})", title)
    if not m:
        return "", None, None
    first = int(m.group(1))
    second = int(m.group(2)) if len(m.group(2)) == 4 else first // 100 * 100 + int(m.group(2))
    return f"{first}-{second}", first, second


def _section_key(title: str) -> str:
    """Ключ раздела без сезона: «Календарь … 2026–2027» и «… 2027–2028» — один раздел в разные сезоны."""
    without_years = re.sub(r"(20\d\d)(\s*[–—/-]\s*\d{2,4})?(\s*гг?\.)?", " ", title)
    return normalize_key(without_years)


class _Context:
    """Год для дат без года: из заголовка месяца, иначе по сезону (июль–декабрь — первый год)."""

    def __init__(self, first: int | None, second: int | None):
        self.first, self.second = first, second
        self.heading_month: int | None = None
        self.heading_year: int | None = None

    def set_heading(self, text: str) -> None:
        words = text.split()
        self.heading_month = month_number(words[0]) if words else None
        m = re.search(r"20\d\d", text)
        self.heading_year = int(m.group()) if m else None

    def year_for(self, month: int) -> int | None:
        if self.heading_year and self.heading_month:
            # событие может начаться в месяце заголовка и закончиться в следующем году
            return self.heading_year + (1 if month < self.heading_month - 6 else 0)
        if self.first and self.second:
            return self.first if month >= 7 else self.second
        return self.heading_year


def _mk(year: int | None, month: int, day: int) -> date | None:
    if not year:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_dates(text: str, ctx: _Context) -> tuple[date | None, date | None]:
    """«29.12.2026», «18–19.09.2027», «28.02–02.03.2027», «04–09 декабря», «30 января – 2 февраля», «26 декабря»."""
    t = clean(text).lower().replace("—", "–").replace("-", "–")
    numeric = re.findall(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?", t)
    if numeric:
        end_d, end_m, end_y = numeric[-1]
        end_year = int(end_y) if end_y else ctx.year_for(int(end_m))
        end = _mk(end_year, int(end_m), int(end_d))
        if len(numeric) > 1:
            sd, sm, sy = numeric[0]
            start_year = int(sy) if sy else (end_year - 1 if end_year and int(sm) > int(end_m) else end_year)
            return _mk(start_year, int(sm), int(sd)), end
        m = re.match(r"(\d{1,2})\s*–\s*\d{1,2}\.", t)
        if m and end:
            return _mk(end.year, end.month, int(m.group(1))), end
        return end, end
    m = re.match(r"(\d{1,2})(?:\s+([а-я]+))?(?:\s*–\s*(\d{1,2})\s+([а-я]+))?", t)
    if not m:
        return None, None
    d1, m1, d2, m2 = m.groups()
    if d2 is None:
        month = month_number(m1 or "")
        if not month:
            return None, None
        single = _mk(ctx.year_for(month), month, int(d1))
        return single, single
    end_month = month_number(m2)
    start_month = month_number(m1) if m1 else end_month
    if not end_month or not start_month:
        return None, None
    end_year = ctx.year_for(end_month)
    start_year = end_year - 1 if end_year and start_month > end_month else end_year
    return _mk(start_year, start_month, int(d1)), _mk(end_year, end_month, int(d2))


def _sched_date(text: str, ctx: _Context) -> date | None:
    m = re.search(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?", text)
    if not m:
        return None
    month = int(m.group(2))
    year = int(m.group(3)) if m.group(3) else ctx.year_for(month)
    return _mk(year, month, int(m.group(1)))


def _parse_program(text: str) -> tuple[str, str, list[str]]:
    """«2 SL M, W» → ("SL", "SL M, W", ["M", "F"]); «GS · M» → ("GS", …, ["M"])."""
    value = clean(text)
    m = re.match(r"(?:\d+\s+)?([A-ZА-Я]{2,5})\b\s*[·.]?\s*(.*)$", value)
    if not m:
        return "", value, []
    genders = [_GENDERS[g] for g in re.findall(r"[A-ZА-Я]+", m.group(2)) if g in _GENDERS]
    return m.group(1), value, list(dict.fromkeys(genders))


def _facts(article) -> dict[str, str]:
    facts = {}
    for row in article.xpath(f".//*[{_cls('fact-row')}]"):
        label, value = _text(row, f".//*[{_cls('fact-label')}]"), _text(row, f".//*[{_cls('fact-value')}]")
        if label:
            facts[label] = value
    return facts


def _age_groups(text: str) -> tuple[str, ...]:
    parts = [clean(p) for p in re.split(r"\s*·\s*", text) if clean(p)]
    return tuple(p for p in parts if re.search(r"\d", p) or re.fullmatch(r"U\d+", p))


def _head_tag(article) -> str:
    return _text(article, f".//*[{_cls('event-head')}]/*[starts-with(@class, 'tag')]")


def _race_key(*parts: object) -> str:
    return ":".join(normalize_key(str(p)) if p else "-" for p in parts)


def _regional_event(article, ctx: _Context) -> dict:
    title = _text(article, f".//*[{_cls('event-head')}]/*[{_cls('place')}]")
    venue = _text(article, f".//*[{_cls('event-head')}]/*[{_cls('desc')}]")
    tag = _head_tag(article)
    facts = _facts(article)
    discipline_raw = facts.get("Дисциплина", "")
    groups_raw = facts.get("Возрастные группы", "")
    groups = _age_groups(groups_raw)
    start, end = parse_dates(_text(article, f".//*[{_cls('dates')}]"), ctx)
    discipline = discipline_from_text(discipline_raw)
    race = RaceRecord(
        external_id=_race_key(start, discipline, discipline_raw),
        date=start,
        discipline=discipline,
        discipline_raw=discipline_raw,
        age_group=", ".join(groups),
        raw={"groups": groups_raw},
    )
    is_official = False if tag in UNOFFICIAL_TAGS else True if tag in OFFICIAL_TAGS else None
    return {
        "title": title,
        "venue": venue,
        "category": tag,
        "is_official": is_official,
        "disciplines_raw": discipline_raw,
        "age_groups": groups,
        "date_start": start,
        "date_end": end,
        "races": (race,),
        "key_extra": discipline_raw,
        "raw": {"tag": tag, "facts": facts, "place_attr": article.get("data-place", "")},
    }


def _scheduled_event(article, ctx: _Context) -> dict:
    title = _text(article, f".//*[{_cls('event-head')}]/*[{_cls('desc')}]")
    venue = _text(article, f".//*[{_cls('event-head')}]/*[{_cls('place')}]")
    tag = _head_tag(article)
    start, end = parse_dates(_text(article, f".//*[{_cls('dates')}]"), ctx)
    races: list[RaceRecord] = []
    codes: list[str] = []
    seen: Counter = Counter()
    groups: list[str] = []
    for li in article.xpath(f".//ol[{_cls('sched')}]/li"):
        label = _text(li, "./*[starts-with(@class, 'tag')]")
        day = _sched_date(_text(li, f"./*[{_cls('date')}]"), ctx)
        is_group = bool(re.fullmatch(r"U\d+", label))
        if is_group and label not in groups:
            groups.append(label)
        for prog in li.xpath(f"./*[{_cls('prog')}]"):
            code, program_raw, genders = _parse_program(prog.text_content())
            if code and code not in codes:
                codes.append(code)
            for gender in genders or [""]:
                base = _race_key(day, code, gender, label)
                seen[base] += 1
                races.append(
                    RaceRecord(
                        external_id=base if seen[base] == 1 else f"{base}:{seen[base]}",
                        date=day,
                        discipline=discipline_from_code(code),
                        discipline_raw=program_raw,
                        gender=gender,
                        age_group=label if is_group else "",
                        stage="" if is_group else label,
                        raw={"label": label, "program": program_raw},
                    )
                )
    attr_age = article.get("data-age", "")
    if attr_age and attr_age not in groups:
        groups.append(attr_age)
    return {
        "title": title or tag,
        "venue": venue,
        "category": tag,
        "is_official": None,
        "disciplines_raw": ", ".join(codes),
        "age_groups": tuple(groups),
        "date_start": start,
        "date_end": end,
        "races": tuple(races),
        "key_extra": attr_age,
        "raw": {"tag": tag, "city_attr": article.get("data-city", "")},
    }


def parse_calendar(content: str | bytes, url: str) -> ParseResult[CompetitionRecord]:
    """Все события со всех календарей страницы. Без `section.cal` или без единого события — `ParseError`."""
    try:
        doc = lxml_html.fromstring(content)
    except (ValueError, lxml_html.etree.ParserError) as exc:
        raise ParseError(f"Не удалось разобрать HTML: {exc}") from exc
    result: ParseResult[CompetitionRecord] = ParseResult()
    sections = doc.xpath(f"//*[{_cls('cal')}]")
    if not sections:
        raise ParseError("На странице нет календарей (section.cal) — вёрстка изменилась?")
    for section in sections:
        section_title = _text(section, f".//*[{_cls('cal-head')}]//*[self::h1 or self::h2 or self::h3]") or clean(
            section.get("aria-label", "")
        )
        season, first, second = _season(section_title)
        if not season:
            result.warnings.append(f"Раздел «{section_title}»: сезон в заголовке не найден")
        section_key = _section_key(section_title) or section.get("id", "cal")
        region = "Ленинградская область" if "ленинградск" in section_title.lower() else ""
        ctx = _Context(first, second)
        keys: Counter = Counter()
        seen_events: set[tuple] = set()
        count = 0
        for block in section.xpath(f".//*[{_cls('events')}]"):
            for node in block.xpath(f"./h2 | ./h3 | ./article[{_cls('event')}]"):
                if node.tag in ("h2", "h3"):
                    ctx.set_heading(clean(node.text_content()))
                    continue
                has_facts = bool(node.xpath(f".//*[{_cls('facts')}]"))
                data = _regional_event(node, ctx) if has_facts else _scheduled_event(node, ctx)
                if not data["title"]:
                    result.warnings.append(f"Раздел «{section_title}»: событие без названия пропущено")
                    continue
                if data["date_start"] is None:
                    result.warnings.append(f"«{data['title']}»: дата не разобрана")
                identity = (normalize_key(data["title"]), data["date_start"], normalize_key(data["venue"]))
                if identity in seen_events:
                    result.warnings.append(f"«{data['title']}» {data['date_start']}: дубль карточки пропущен")
                    continue
                seen_events.add(identity)
                base = _race_key(section_key, season, data["title"], data.pop("key_extra"))
                keys[base] += 1
                result.items.append(
                    CompetitionRecord(
                        external_id=base if keys[base] == 1 else f"{base}:{keys[base]}",
                        season=season,
                        region=region,
                        url=url,
                        raw={**data.pop("raw"), "section": section_title},
                        **data,
                    )
                )
                count += 1
        if not count:
            result.warnings.append(f"Раздел «{section_title}»: событий не найдено")
    if not result.items:
        raise ParseError("Календари найдены, но ни одного события (article.event) — вёрстка изменилась?")
    return result
