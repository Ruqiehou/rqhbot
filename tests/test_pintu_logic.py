"""pintu 插件核心逻辑测试（对应 2.1.0 的单文件结构）"""

from __future__ import annotations

from unittest.mock import MagicMock

from plugins.pintu.main import PintuPlugin, _correct_order


def test_parse_swap() -> None:
    assert PintuPlugin._parse_swap("9换1") == (9, 1)
    assert PintuPlugin._parse_swap("9 换 1") == (9, 1)
    assert PintuPlugin._parse_swap("交换 4 7") == (4, 7)
    assert PintuPlugin._parse_swap("4和7") == (4, 7)
    assert PintuPlugin._parse_swap("4 7") == (4, 7)
    assert PintuPlugin._parse_swap("abc") is None


def test_count_correct_tiles() -> None:
    plugin = PintuPlugin()
    assert plugin._count_correct_tiles(_correct_order(3)) == 9
    assert plugin._count_correct_tiles([2, 1, 3, 4, 5, 6, 7, 8, 9]) == 7


def test_get_session_reuses_group_session() -> None:
    plugin = PintuPlugin()
    first = plugin._get_session(1001)
    second = plugin._get_session(1001)
    other = plugin._get_session(1002)

    assert first is second
    assert first is not other
    assert first.group_id == 1001


def _event(group_id: int, user_id: int, text: str = "", segments=None) -> MagicMock:
    event = MagicMock()
    event.group_id = group_id
    event.user_id = user_id
    event.message.plain_text = text
    event.message.segments = segments or []
    return event


def test_extract_target_user_id_from_text_and_at_segment() -> None:
    plugin = PintuPlugin()

    assert plugin._extract_target_user_id(_event(1, 1, "拼图加管 12345"), "拼图加管 12345", "拼图加管") == "12345"
    assert plugin._extract_target_user_id(_event(1, 1, "拼图加管 abc"), "拼图加管 abc", "拼图加管") is None

    event = _event(1, 1, "拼图加管", [{"type": "at", "data": {"qq": "67890"}}])
    assert plugin._extract_target_user_id(event, "拼图加管", "拼图加管") == "67890"
