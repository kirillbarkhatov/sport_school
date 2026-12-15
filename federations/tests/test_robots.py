"""Разбор robots.txt (RFC 9309): самое длинное правило, шаблоны `*` и `$`, группы агентов."""

import pytest

from federations.robots import RobotsRules

UA = "sport-school-federations-sync/1.0"

# Те же виды правил, что на сайтах федераций (адреса синтетические)
ROBOTS = """
User-Agent: *
Disallow: /bitrix/
Allow: /bitrix/templates/
Disallow: /kalendar/protokoli/
Allow: /kalendar/protokoli/?pr_id=
Disallow: /*.txt$
Allow: /robots.txt
Disallow: /*action=
Disallow: /*?print=
Disallow: /*index.php$
Disallow:

User-agent: BadBot
Disallow: /
"""


@pytest.fixture
def rules():
    return RobotsRules.parse(ROBOTS)


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://x.example/kalendar/", True),
        ("https://x.example/kalendar/123/", True),
        # раздел закрыт, но форма ?pr_id= открыта более длинным Allow
        ("https://x.example/kalendar/protokoli/?pr_id=1777&compt=6866", True),
        ("https://x.example/kalendar/protokoli/?compt=6866&pr_id=1777", False),
        ("https://x.example/kalendar/protokoli/", False),
        ("https://x.example/bitrix/admin/", False),
        ("https://x.example/bitrix/templates/a.css", True),
        # шаблоны * и $
        ("https://x.example/files/list.txt", False),
        ("https://x.example/files/list.txt?v=1", True),
        ("https://x.example/robots.txt", True),
        ("https://x.example/page/?action=logout", False),
        ("https://x.example/page/?print=Y", False),
        ("https://x.example/news/index.php", False),
        ("https://x.example/news/index.php?id=1", True),
    ],
)
def test_longest_match_and_wildcards(rules, url, allowed):
    assert rules.can_fetch(UA, url) is allowed


def test_agent_group_and_case(rules):
    assert rules.can_fetch("BadBot/2.0", "https://x.example/kalendar/") is False
    assert rules.can_fetch("badbot", "https://x.example/kalendar/") is False
    assert rules.can_fetch(UA, "https://x.example/kalendar/") is True


def test_cyrillic_paths_compared_decoded():
    rules = RobotsRules.parse("User-agent: *\nDisallow: /календарь/архив/\n")
    assert not rules.can_fetch(UA, "https://x.example/%D0%BA%D0%B0%D0%BB%D0%B5%D0%BD%D0%B4%D0%B0%D1%80%D1%8C/архив/")
    assert rules.can_fetch(UA, "https://x.example/%D0%BA%D0%B0%D0%BB%D0%B5%D0%BD%D0%B4%D0%B0%D1%80%D1%8C/")


def test_tie_prefers_allow_and_consecutive_agents_share_group():
    rules = RobotsRules.parse("User-agent: a\nUser-agent: *\nDisallow: /p\nAllow: /p\n")
    assert rules.can_fetch(UA, "https://x.example/p/1")
    assert rules.can_fetch("a", "https://x.example/p/1")


def test_allow_all_and_disallow_all():
    assert RobotsRules.allow_all().can_fetch(UA, "https://x.example/any")
    blocked = RobotsRules.disallow_all()
    assert not blocked.can_fetch(UA, "https://x.example/any")
    assert blocked.can_fetch(UA, "https://x.example/robots.txt")
    assert RobotsRules.parse("").can_fetch(UA, "https://x.example/any")
