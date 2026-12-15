"""Разбор календаря и карточки соревнования fgsspb.ru (C4).

Календарь (`/kalendar-i-rezultaty/`): все сезоны приходят в первом HTTP-ответе дважды — данными для скрипта
страницы (`window.H7C = {...}`) и списком для браузеров без JavaScript (`<noscript>` → `ul.c3-noscript`).
Основной источник — данные H7C (дисциплины, группы, уровень, вид соревнований); если их нет или формат
изменился, разбирается список `<noscript>` с предупреждением. Ссылки на карточки берутся из страницы.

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
    CompetitionCard,
    CompetitionRecord,
    ParseError,
    ParseResult,
    ProtocolRef,
    clean,
    discipline_from_code,
    discipline_from_text,
    gender_from_text,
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
