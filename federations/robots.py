"""Разбор robots.txt по RFC 9309 для клиента сайтов федераций.

`urllib.robotparser` не подходит: он применяет первое совпавшее правило (а не самое длинное) и не понимает
шаблоны `*` и `$`. На fgsspb.ru раздел протоколов закрыт, а форма `?pr_id=…` открыта более длинным Allow,
и есть запреты вида `/*action=` — стандартный разбор ошибается в обе стороны.

Правила:
- группа выбирается по токену агента (без учёта регистра), иначе группа `*`; одинаковые группы сливаются;
- выигрывает самое длинное совпавшее правило; при равной длине — Allow;
- `*` — любая последовательность символов, `$` в конце — конец адреса;
- сравнение по пути с query, после декодирования %-последовательностей (кириллица в адресах ski47.ru);
- `/robots.txt` всегда разрешён.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit


@dataclass(frozen=True)
class _Rule:
    allow: bool
    pattern: str
    regex: re.Pattern

    @property
    def length(self) -> int:
        return len(self.pattern)


def _compile(pattern: str) -> re.Pattern:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile(regex + ("$" if anchored else ""), re.S)


@dataclass
class RobotsRules:
    groups: dict[str, list[_Rule]] = field(default_factory=dict)
    allow_everything: bool = False
    disallow_everything: bool = False

    @classmethod
    def allow_all(cls) -> RobotsRules:
        return cls(allow_everything=True)

    @classmethod
    def disallow_all(cls) -> RobotsRules:
        return cls(disallow_everything=True)

    @classmethod
    def parse(cls, text: str) -> RobotsRules:
        groups: dict[str, list[_Rule]] = {}
        agents: list[str] = []
        in_rules = False
        for raw_line in text.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if in_rules:  # начинается новая группа
                    agents, in_rules = [], False
                agents.append(value.lower())
                for agent in agents:
                    groups.setdefault(agent, [])
            elif key in ("allow", "disallow"):
                in_rules = True
                if not agents or not value:
                    continue  # правило вне группы; пустой Disallow — ничего не запрещает
                pattern = unquote(value)
                rule = _Rule(allow=key == "allow", pattern=pattern, regex=_compile(pattern))
                for agent in agents:
                    groups[agent].append(rule)
        return cls(groups=groups)

    def _rules_for(self, user_agent: str) -> list[_Rule]:
        token = re.split(r"[/\s]", user_agent.strip(), maxsplit=1)[0].lower()
        for agent, rules in self.groups.items():
            if agent != "*" and agent and (agent == token or agent in token):
                return rules
        return self.groups.get("*", [])

    def can_fetch(self, user_agent: str, url: str) -> bool:
        if self.allow_everything:
            return True
        parts = urlsplit(url)
        path = unquote(parts.path or "/")
        if path == "/robots.txt":
            return True
        if self.disallow_everything:
            return False
        target = path + (f"?{unquote(parts.query)}" if parts.query else "")
        best: _Rule | None = None
        for rule in self._rules_for(user_agent):
            if rule.regex.match(target) and (
                best is None or rule.length > best.length or (rule.length == best.length and rule.allow)
            ):
                best = rule
        return best is None or best.allow
