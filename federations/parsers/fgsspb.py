"""Разбор календаря и карточки соревнования fgsspb.ru (C4).

Календарь (`/kalendar-i-rezultaty/`): все сезоны приходят в первом HTTP-ответе дважды — данными для скрипта
страницы (`window.H7C = {...}`) и списком для браузеров без JavaScript (`<noscript>` → `ul.c3-noscript`).
Основной источник — данные H7C (дисциплины, группы, уровень, вид соревнований); если их нет или формат
изменился, разбирается список `<noscript>` с предупреждением. Ссылки на карточки берутся из страницы.

Протокол (`/kalendar-i-rezultaty/protokoli/?pr_id=…`, C5): таблица результатов — колонки по заголовкам, места
по итогу и попыткам, незачётные (DNS/DNF/DSQ) с попыткой, в которой получен статус. Из даты рождения
сохраняется только год, контакты и документы в протоколе не публикуются.

Каталог спортсменов (`/sportsmeny/`, C8): строки `.sprt_item` — ФИО со ссылкой на профиль, регион, код СПб,
год рождения, пол, клуб; следующая страница — ссылка `modern-page-next`. Карточка спортсмена (`/sportsmeny/<id>/`):
ФИО, код СПб, год рождения, клуб и ссылки на протоколы его стартов. Разряд, категория, фото и товарищи по
команде не извлекаются — для связи с результатами они не нужны.

Карточка (`/kalendar-i-rezultaty/<id>/`): название, даты, место, регион, статус, № ЕКП, категория и протоколы,
сгруппированные по дню и дисциплине. Имена судей и призёров не извлекаются: для данных федерации они не нужны,
результаты берутся из протоколов (C5).
"""

import json
import re
from datetime import date, datetime
from urllib.parse import parse_qs, urljoin, urlparse

from lxml import html as lxml_html

from federations.parsers.base import (
    AthleteCard,
    AthleteListPage,
    AthleteRecord,
    CompetitionCard,
    CompetitionRecord,
    ParseError,
    ParseResult,
    ProtocolData,
    ProtocolRef,
    ResultRow,
    RunResult,
    clean,
    discipline_from_code,
    discipline_from_text,
    gender_from_text,
    parse_decimal,
    parse_ru_date,
    parse_time_ms,
)

CARD_PATH = re.compile(r"/kalendar-i-rezultaty/(\d+)/?$")
REGIONS = {"spb": "Санкт-Петербург"}
LEVELS = {"vs": "Всероссийские", "mr": "Межрегиональные", "reg": "Региональные", "spb": "Городские"}
# «sp» — спортивные соревнования, «fk» — физкультурные мероприятия (неофициальные, в т. ч. «Мастерс»)
OFFICIAL_KINDS = {"sp": True, "fk": False}


def _cls(name: str) -> str:
    return f"contains(concat(' ', normalize-space(@class), ' '), ' {name} ')"


def _doc(content: str | bytes):
    try:
        return lxml_html.fromstring(content)
    except (ValueError, lxml_html.etree.ParserError) as exc:
        raise ParseError(f"Не удалось разобрать HTML: {exc}") from exc


def _date(value: str) -> date | None:
    try:
        return datetime.strptime(clean(value), "%d.%m.%Y").date()
    except ValueError:
        return None


def _dates(text: str) -> tuple[date | None, date | None]:
    found = [_date(d) for d in re.findall(r"\d{1,2}\.\d{1,2}\.\d{4}", text)]
    if not found:
        return None, None
    return found[0], found[-1]


def _season_of(start: date | None) -> str:
    if not start:
        return ""
    first = start.year if start.month >= 7 else start.year - 1
    return f"{first}-{first + 1}"


def _card_links(doc, url: str) -> dict[str, str]:
    links = {}
    for a in doc.xpath("//a[@href]"):
        absolute = urljoin(url, a.get("href"))
        m = CARD_PATH.search(urlparse(absolute).path)
        if m:
            links.setdefault(m.group(1), absolute)
    return links


def _h7c(doc) -> dict | None:
    for script in doc.xpath("//script[not(@src)]"):
        text = script.text or ""
        m = re.search(r"window\.H7C\s*=\s*(\{.*\})\s*;?\s*$", text.strip(), re.S)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                return None
    return None


def _from_h7c(item: dict, links: dict[str, str], url: str) -> CompetitionRecord:
    ext = str(item["id"])
    start, end = _date(item.get("f", "")), _date(item.get("t", ""))
    level, series = item.get("lvl", ""), item.get("ser", "")
    return CompetitionRecord(
        external_id=ext,
        title=clean(item.get("n", "")),
        season=item.get("s") or _season_of(start),
        date_start=start,
        date_end=end or start,
        venue=clean(item.get("pl", "")),
        region=REGIONS.get(item.get("loc", ""), ""),
        category=" · ".join(p for p in (LEVELS.get(level, level), series) if p),
        is_official=OFFICIAL_KINDS.get(item.get("k", "")),
        disciplines_raw=", ".join(item.get("d") or []),
        age_groups=tuple(item.get("g") or []),
        url=links.get(ext) or urljoin(url, f"/kalendar-i-rezultaty/{ext}/"),
        raw={k: item[k] for k in ("lvl", "k", "ser", "loc", "pr", "st") if k in item},
    )


def _from_noscript(doc, url: str, result: ParseResult) -> None:
    for li in doc.xpath(f"//ul[{_cls('c3-noscript')}]/li"):
        anchor = next(iter(li.xpath(".//a[@href]")), None)
        if anchor is None:
            continue
        m = CARD_PATH.search(urlparse(urljoin(url, anchor.get("href"))).path)
        if not m:
            continue
        text = clean(li.text_content())
        parts = [clean(p) for p in text.split(" · ")]
        start, end = _dates(parts[0])
        count = re.search(r"протоколов:\s*(\d+)", text)
        venue = next((p for p in parts[2:] if not p.startswith("протоколов")), "")
        result.items.append(
            CompetitionRecord(
                external_id=m.group(1),
                title=clean(anchor.text_content()),
                season=_season_of(start),
                date_start=start,
                date_end=end,
                venue=venue,
                url=urljoin(url, anchor.get("href")),
                raw={"pr": int(count.group(1)) if count else 0, "fallback": "noscript"},
            )
        )


def parse_calendar(content: str | bytes, url: str) -> ParseResult[CompetitionRecord]:
    """Все события календаря (все сезоны). Нет ни данных H7C, ни списка `<noscript>` — `ParseError`."""
    doc = _doc(content)
    result: ParseResult[CompetitionRecord] = ParseResult()
    links = _card_links(doc, url)
    data = _h7c(doc)
    items = data.get("data") if isinstance(data, dict) else None
    if isinstance(items, list) and items:
        seen = set()
        for item in items:
            if not isinstance(item, dict) or "id" not in item or not item.get("n"):
                result.warnings.append(f"Запись календаря без id или названия пропущена: {str(item)[:80]}")
                continue
            if item["id"] in seen:
                continue
            seen.add(item["id"])
            record = _from_h7c(item, links, url)
            if record.date_start is None:
                result.warnings.append(f"«{record.title}»: дата не разобрана")
            result.items.append(record)
    else:
        result.warnings.append("Данные календаря (H7C) не найдены — разобран список <noscript>")
        _from_noscript(doc, url, result)
    if not result.items:
        raise ParseError("В календаре не найдено ни одного соревнования — вёрстка изменилась?")
    return result


def _facts(doc) -> dict[str, str]:
    facts = {}
    for fact in doc.xpath(f"//*[{_cls('m-org')}]/*[{_cls('m-fact')}]"):
        label = clean("".join(fact.xpath("./span[1]//text()")))
        value_nodes = fact.xpath("./b") or fact.xpath(f".//*[{_cls('m-tags')}]")
        if label and value_nodes:
            value = " · ".join(clean(t) for t in value_nodes[0].xpath(".//text()") if clean(t))
            facts[label] = value
    return facts


def _group_heading(text: str) -> tuple[date | None, str, str]:
    """«06.12.2026 · Cлалом-Гигант GS» → (дата, дисциплина, исходный текст дисциплины)."""
    value = clean(text)
    day, _ = _dates(value)
    discipline_raw = clean(re.sub(r"^\d{1,2}\.\d{1,2}\.\d{4}\s*·?\s*", "", value))
    code = re.search(r"\b(SL|GS|SG|DH|AC|PSL|PGS)\b\s*$", discipline_raw)
    discipline = discipline_from_code(code.group(1)) if code else discipline_from_text(discipline_raw)
    return day, discipline, discipline_raw


def _protocol_id(href: str) -> str | None:
    query = parse_qs(urlparse(href).query)
    pr = query.get("pr_id", [""])[0]
    return pr if pr.isdigit() else None


def parse_card(content: str | bytes, url: str) -> CompetitionCard:
    """Карточка соревнования. Без названия (`h1.m-name`) — `ParseError`."""
    doc = _doc(content)
    m = CARD_PATH.search(urlparse(url).path)
    if not m:
        raise ParseError(f"Адрес не похож на карточку соревнования: {url}")
    external_id = m.group(1)
    title = clean("".join(doc.xpath(f"//*[{_cls('m-name')}]//text()")))
    if not title:
        raise ParseError("В карточке нет названия соревнования (h1.m-name) — вёрстка изменилась?")
    chips = [clean(c.text_content()) for c in doc.xpath(f"//*[{_cls('m-hero')}]//*[{_cls('m-chip')}]")]
    dates_chip = next((c for c in chips if re.search(r"\d{1,2}\.\d{1,2}\.\d{4}", c)), "")
    start, end = _dates(dates_chip)
    season = next((re.sub(r"^Сезон\s*", "", c) for c in chips if c.startswith("Сезон")), "") or _season_of(start)
    facts = _facts(doc)
    ekp = facts.get("№ в ЕКП Минспорта") or next(
        (re.sub(r"^№\s*ЕКП\s*", "", c) for c in chips if c.startswith("№ ЕКП")), ""
    )
    kicker = clean("".join(doc.xpath(f"//*[{_cls('m-kicker')}]//text()")))
    status = facts.get("Статус") or kicker
    category = facts.get("Категория", "")
    protocols = []
    seen = set()
    disciplines = []
    for group in doc.xpath(f"//*[{_cls('m-group')}]"):
        heading = clean("".join(group.xpath(f"./*[{_cls('m-group__h')}]//text()")))
        day, discipline, discipline_raw = _group_heading(heading)
        if discipline_raw and discipline_raw not in disciplines:
            disciplines.append(discipline_raw)
        for card in group.xpath(f".//*[{_cls('m-prot')}]"):
            link = next(iter(card.xpath(f".//a[{_cls('m-prot__link')}][@href]")), None)
            if link is None:
                continue
            href = urljoin(url, link.get("href"))
            pr_id = _protocol_id(href)
            if pr_id is None or pr_id in seen:
                continue
            seen.add(pr_id)
            label = clean(link.text_content())
            count = re.search(r"\d+", "".join(card.xpath(f".//*[{_cls('m-prot__n')}]//text()")))
            pdf = next(iter(card.xpath(f".//a[{_cls('m-prot__pdf')}][@href]")), None)
            runs = [clean(r.text_content()) for r in card.xpath(f".//*[{_cls('m-runs')}]/*")]
            protocols.append(
                ProtocolRef(
                    external_id=f"{external_id}:{pr_id}",
                    url=href,
                    title=label,
                    date=day,
                    discipline=discipline,
                    discipline_raw=discipline_raw,
                    gender=gender_from_text(label),
                    age_group=label,
                    rows_count=int(count.group()) if count else None,
                    pdf_url=urljoin(url, pdf.get("href")) if pdf is not None else "",
                    raw={"group": heading, "runs": runs},
                )
            )
    venue = facts.get("Место проведения") or next(
        (c for c in chips if c and c != dates_chip and not c.startswith(("Сезон", "№"))), ""
    )
    competition = CompetitionRecord(
        external_id=external_id,
        title=title,
        season=season,
        date_start=start,
        date_end=end or start,
        venue=venue,
        region=facts.get("Регион проведения", ""),
        category=" · ".join(p for p in (status, category) if p),
        ekp_number=clean(ekp),
        disciplines_raw=", ".join(disciplines),
        url=url,
        raw={"status": status, "category": category, "chips": chips},
    )
    return CompetitionCard(competition=competition, protocols=tuple(protocols))


# --- Протокол (C5) -------------------------------------------------------------------------------

PROFILE_PATH = re.compile(r"/sportsmeny/(\d+)/?$")
STATUSES = ("DNS", "DNF", "DSQ")
# заголовок колонки → поле (сравнение по началу, без учёта регистра)
COLUMNS = {
    "место": "place",
    "номер": "bib",
    "спортсмен": "name",
    "дата рождения": "birth",
    "год рождения": "birth",
    "г.р": "birth",
    "разряд": "rank",
    "команда": "team",
    "регион": "region",
    "fis": "fis",
    "рускод": "ruscode",
    "спб-код": "spb",
    "ло-код": "lo",
    "очки соревнования": "points",
    "очки кубка": "cup_points",
    "выполнен разряд": "rank_achieved",
    "попытка 1": "run1",
    "попытка 2": "run2",
    "1-я": "run1",
    "2-я": "run2",
    "результат": "total",
    "отставание": "gap",
}


def _column_map(table) -> dict[int, str]:
    mapping = {}
    for index, th in enumerate(table.xpath("./thead/tr[1]/th")):
        label = clean(th.text_content()).lower()
        for prefix, name in COLUMNS.items():
            if label.startswith(prefix) and name not in mapping.values():
                mapping[index] = name
                break
    return mapping


def _int(text: str) -> int | None:
    value = clean(text)
    return int(value) if value.isdigit() else None


def _birth_year(text: str) -> int | None:
    m = re.search(r"(19|20)\d\d", clean(text))
    return int(m.group()) if m else None


def _run(cell, number: int) -> RunResult | None:
    raw = clean(cell.text_content())
    if not raw:
        return None
    small = cell.xpath(".//small")
    place = _int(clean(small[0].text_content()).strip("()")) if small else None
    time_text = clean("".join(cell.xpath("./text()"))) or raw.split("(")[0]
    ms = parse_time_ms(time_text)
    status = time_text.upper() if time_text.upper() in STATUSES else ""
    return RunResult(run=number, ms=ms, place=place, raw=status or time_text)


def _status_group(text: str) -> tuple[str, int | None]:
    """«DNF — не финишировали в 1-й попытке · 9» → ("DNF", 1)."""
    value = clean(text)
    status = next((s for s in STATUSES if value.upper().startswith(s)), "")
    run = re.search(r"(\d)-й\s+попытк", value)
    return status, int(run.group(1)) if run else None


def _row(tr, columns: dict[int, str], index: int, group: tuple[str, int | None], url: str) -> ResultRow | None:
    cells = tr.xpath("./td")
    by_name = {columns[i]: cell for i, cell in enumerate(cells) if i in columns}
    name_cell = by_name.get("name")
    if name_cell is None:
        return None
    name_node = next(iter(name_cell.xpath("./a | ./b")), None)
    name = clean(name_node.text_content()) if name_node is not None else clean(name_cell.text_content())
    if not name:
        return None
    profile, athlete_id = "", ""
    link = next(iter(name_cell.xpath(".//a[@href]")), None)
    if link is not None:
        profile = urljoin(url, link.get("href"))
        m = PROFILE_PATH.search(urlparse(profile).path)
        athlete_id = m.group(1) if m else ""

    def text(field: str) -> str:
        cell = by_name.get(field)
        return clean(cell.text_content()) if cell is not None else ""

    place_cell = by_name.get("place")
    place_text = ""
    if place_cell is not None:
        overall = place_cell.xpath(f".//*[{_cls('pv0')}]")
        place_text = clean((overall[0] if overall else place_cell).text_content())
    runs = tuple(r for n in (1, 2) if (cell := by_name.get(f"run{n}")) is not None and (r := _run(cell, n)))
    total_ms = parse_time_ms(text("total"))
    status = place_text.upper() if place_text.upper() in STATUSES else group[0]
    if not status:
        status = "FINISHED" if total_ms is not None else "UNKNOWN"
    identifiers = tuple(
        (kind, text(kind)) for kind in ("fis", "ruscode", "spb", "lo") if re.search(r"\w", text(kind))
    )  # прочерк «—» — кода нет
    spb_inactive = bool(by_name.get("spb") is not None and by_name["spb"].xpath(".//*[contains(@title, 'неактив')]"))
    return ResultRow(
        row_index=index,
        name_raw=name,
        status=status,
        place=_int(place_text) if status == "FINISHED" else None,
        status_run=group[1] if status in STATUSES else None,
        bib=_int(text("bib")),
        birth_year=_birth_year(text("birth")),
        team=text("team"),
        region=text("region"),
        rank_before=text("rank"),
        rank_achieved=text("rank_achieved"),
        points=parse_decimal(text("points")),
        cup_points=parse_decimal(text("cup_points")),
        total_ms=total_ms if status == "FINISHED" else None,
        gap_ms=parse_time_ms(text("gap")) if status == "FINISHED" else None,
        runs=runs,
        athlete_external_id=athlete_id,
        profile_url=profile,
        identifiers=identifiers,
        raw={"spb_code_inactive": True} if spb_inactive else {},
    )


def parse_protocol(content: str | bytes, url: str) -> ParseResult[ProtocolData]:
    """Протокол со всеми строками, включая незачётные. Нет таблицы или строк — `ParseError`."""
    doc = _doc(content)
    pr_id = _protocol_id(url)
    if pr_id is None:
        raise ParseError(f"Адрес не похож на протокол (нет pr_id): {url}")
    title = clean("".join(doc.xpath(f"//*[{_cls('p-name')}]//text()")))
    tables = [t for t in doc.xpath("//table") if t.xpath("./thead/tr/th")]
    table = next((t for t in tables if "name" in _column_map(t).values()), None)
    if table is None:
        raise ParseError("В протоколе нет таблицы результатов с колонкой «Спортсмен» — вёрстка изменилась?")
    columns = _column_map(table)
    result: ParseResult[ProtocolData] = ParseResult()
    rows: list[ResultRow] = []
    group: tuple[str, int | None] = ("", None)
    for tr in table.xpath("./tbody/tr"):
        cells = tr.xpath("./td")
        if len(cells) == 1 and cells[0].get("colspan"):
            group = _status_group(cells[0].text_content())
            continue
        row = _row(tr, columns, len(rows), group, url)
        if row is None:
            result.warnings.append(f"Строка без ФИО пропущена: {clean(tr.text_content())[:60]}")
            continue
        rows.append(row)
    if not rows:
        raise ParseError("В таблице протокола нет ни одной строки")
    comp_link = next(iter(doc.xpath(f"//a[{_cls('p-comp')}][@href]")), None)
    comp_id = ""
    if comp_link is not None:
        m = CARD_PATH.search(urlparse(urljoin(url, comp_link.get("href"))).path)
        comp_id = m.group(1) if m else ""
    comp_id = comp_id or parse_qs(urlparse(url).query).get("compt", [""])[0]
    chips = [clean(c.text_content()) for c in doc.xpath(f"//*[{_cls('p-hero')}]//*[{_cls('p-chip')}]")]
    day = next((d for c in chips if (d := parse_ru_date(c))), None)
    discipline_chip = next((c for c in chips if re.search(r"\b(SL|GS|SG|DH|AC|PSL)\b", c)), "")
    _, discipline, discipline_raw = _group_heading(discipline_chip)
    group_chip = next(
        (c for c in chips if gender_from_text(c) or re.search(r"\bU\d+|\d{4}", c) and not parse_ru_date(c)), ""
    )
    declared = re.search(r"(\d+)\s*</b>\s*<span>\s*участник", lxml_html.tostring(doc, encoding="unicode"))
    if declared and int(declared.group(1)) != len(rows):
        result.warnings.append(f"В протоколе заявлено {declared.group(1)} участников, разобрано строк: {len(rows)}")
    result.items.append(
        ProtocolData(
            external_id=f"{comp_id}:{pr_id}" if comp_id else pr_id,
            url=url,
            title=title,
            competition_external_id=comp_id,
            date=day,
            discipline=discipline,
            discipline_raw=discipline_raw,
            group=group_chip,
            gender=gender_from_text(group_chip) or gender_from_text(title),
            rows=tuple(rows),
            raw={"chips": chips, "columns": sorted(set(columns.values()))},
        )
    )
    return result


# --- Каталог и карточка спортсмена (C8) ----------------------------------------------------------


def _athlete_id(url: str) -> str:
    m = PROFILE_PATH.search(urlparse(url).path)
    return m.group(1) if m else ""


def _code(text: str) -> str:
    value = clean(text)
    return value if re.search(r"\d", value) else ""  # «—» и пустое — кода нет


def _gender(text: str) -> str:
    return {"м": "M", "ж": "F"}.get(clean(text).lower()[:1], "")


def parse_athlete_list(content: str | bytes, url: str) -> AthleteListPage:
    """Страница каталога. Нет списка спортсменов — `ParseError` (пустая страница каталога тоже список)."""
    doc = _doc(content)
    lists = doc.xpath(f"//*[{_cls('sportsmen_list')}]")
    if not lists:
        raise ParseError("На странице нет каталога спортсменов (.sportsmen_list)")
    athletes = []
    for item in lists[0].xpath(f".//*[{_cls('sprt_item')}]"):

        def col(name: str, item=item):
            nodes = item.xpath(f".//*[{_cls(name)}]")
            return nodes[0] if nodes else None

        name_col = col("sprt_name_col")
        link = next(iter(name_col.xpath(".//a[@href]")), None) if name_col is not None else None
        if link is None:
            continue
        profile = urljoin(url, link.get("href"))
        external_id = _athlete_id(profile)
        name = clean(link.text_content())
        if not external_id or not name:
            continue
        year = clean(col("sprt_birthyear_col").text_content()) if col("sprt_birthyear_col") is not None else ""
        spb = _code(col("sprt_spb_col").text_content()) if col("sprt_spb_col") is not None else ""
        athletes.append(
            AthleteRecord(
                external_id=external_id,
                profile_url=profile,
                full_name=name,
                birth_year=int(year) if re.fullmatch(r"(19|20)\d\d", year) else None,
                gender=_gender(col("sprt_gender_col").text_content()) if col("sprt_gender_col") is not None else "",
                team=clean(col("sprt_club_col").text_content()) if col("sprt_club_col") is not None else "",
                region=clean(col("sprt_region_col").text_content()) if col("sprt_region_col") is not None else "",
                identifiers=(("spb", spb),) if spb else (),
            )
        )
    nxt = doc.xpath(f"//*[{_cls('modern-page-navigation')}]//a[{_cls('modern-page-next')}]/@href")
    total = clean("".join(doc.xpath(f"//*[{_cls('sp-count')}]/b//text()")))
    return AthleteListPage(
        athletes=tuple(athletes),
        next_url=urljoin(url, nxt[0]) if nxt else "",
        total=int(total) if total.isdigit() else None,
    )


def parse_athlete(content: str | bytes, url: str) -> AthleteCard:
    """Карточка спортсмена. Нет имени — `ParseError`."""
    doc = _doc(content)
    external_id = _athlete_id(url)
    name = clean("".join(doc.xpath(f"//section[{_cls('hero')}]//h1//text()")))
    if not external_id or not name:
        raise ParseError(f"Не похоже на карточку спортсмена: {url}")
    facts = {
        clean(dt.text_content()).lower(): clean("".join(dt.xpath("following-sibling::dd[1]//text()")))
        for dt in doc.xpath(f"//dl[{_cls('kv')}]//dt")
    }
    year = next((v for k, v in facts.items() if k.startswith("год рожд")), "")
    team = next((v for k, v in facts.items() if k in ("клуб", "команда", "школа")), "")
    spb = _code("".join(doc.xpath(f"//*[{_cls('bib')}]//*[{_cls('num')}]//text()")))
    protocols = []
    for href in doc.xpath(f"//section[{_cls('res')}]//a[@href]/@href"):
        if _protocol_id(href):
            full = urljoin(url, href)
            if full not in protocols:
                protocols.append(full)
    return AthleteCard(
        athlete=AthleteRecord(
            external_id=external_id,
            profile_url=url,
            full_name=name,
            birth_year=int(year) if re.fullmatch(r"(19|20)\d\d", year) else None,
            team=team,
            identifiers=(("spb", spb),) if spb else (),
        ),
        protocol_urls=tuple(protocols),
    )
