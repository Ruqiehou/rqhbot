"""回归测试：pintu 2.1.0 的刷分防护、管理员引导/按群隔离、at 段上限与临时图清理"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from plugins.pintu import config_manager, main as pintu_main
from plugins.pintu.main import PintuPlugin, _correct_order

AT_LIMIT = PintuPlugin.MAX_AT_USERS


def _event(group_id: int, user_id: int, text: str = "") -> MagicMock:
    event = MagicMock()
    event.group_id = group_id
    event.user_id = user_id
    event.message.plain_text = text
    event.message.segments = []
    return event


def _make_plugin(tmp_path, monkeypatch) -> PintuPlugin:
    """构造插件，并把临时图片目录指向 tmp_path，绝不写真实插件目录"""
    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    monkeypatch.setattr(pintu_main, "TEMP_DIR", temp_dir)
    # 累计分写入走全局 config，测试里屏蔽掉，避免污染真实 plugins/pintu/config.json
    monkeypatch.setattr(pintu_main, "add_total_score", lambda *args, **kwargs: 0)
    plugin = PintuPlugin()
    plugin.api = MagicMock()
    plugin.api.send_group_message = AsyncMock(return_value={"status": "ok"})
    plugin.api.send_group_message_segments = AsyncMock(return_value={"status": "ok"})
    plugin.api.post_group_message = plugin.api.send_group_message
    plugin.api.post_group_message_segments = plugin.api.send_group_message_segments
    return plugin


def _use_config(tmp_path, monkeypatch, payload: dict):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(config_manager, "CONFIG_PATH", config_path)
    monkeypatch.setattr(config_manager, "_config", None)
    return config_path


def _ready_session(plugin: PintuPlugin, group_id: int = 1001):
    session = plugin._get_session(group_id)
    session.active = True
    session.grid_size = 3
    session.tiles = [Image.new("RGB", (30, 30), (i * 10, 0, 0)) for i in range(9)]
    session.piece_size = (30, 30)
    session.arrangement = [2, 1, 4, 3, 5, 6, 7, 8, 9]
    session.scores = {}
    session.scored_positions = {}
    return session


# ==================== 刷分防护 ====================


async def test_repeat_swap_cannot_farm_points(tmp_path, monkeypatch) -> None:
    plugin = _make_plugin(tmp_path, monkeypatch)
    session = _ready_session(plugin)

    event = _event(1001, 2001, "1换2")
    await plugin._handle_swap(event, 1, 2)
    score_after_first = session.scores.get("2001", 0)
    assert score_after_first == 1

    # 反复来回交换同一位置，分数不得再增长
    for _ in range(7):
        await plugin._handle_swap(event, 1, 2)

    assert session.scores.get("2001", 0) == score_after_first


async def test_new_correct_placement_still_scores(tmp_path, monkeypatch) -> None:
    plugin = _make_plugin(tmp_path, monkeypatch)
    session = _ready_session(plugin)
    # 用更乱的起始盘，避免第二次交换就整盘拼完（否则会叠加完成奖励并重打乱）
    session.arrangement = [2, 3, 1, 5, 4, 6, 7, 8, 9]

    event = _event(1001, 2001)
    await plugin._handle_swap(event, 1, 3)  # 位置 1 归位（首次）
    await plugin._handle_swap(event, 2, 3)  # 位置 2、3 归位（首次）

    assert session.scores.get("2001", 0) == 2


# ==================== 管理员引导 ====================


async def test_fresh_install_default_admin_can_start_game(tmp_path, monkeypatch) -> None:
    # 空 admins 时由 config.yaml 的管理员(root) 引导；测试注入假账号避免依赖真实 QQ
    monkeypatch.setattr(config_manager, "default_admins", lambda: ["10001"])
    _use_config(tmp_path, monkeypatch, {"admins": []})

    plugin = _make_plugin(tmp_path, monkeypatch)
    source = tmp_path / "source.png"
    Image.new("RGB", (90, 90), (10, 20, 30)).save(source)
    monkeypatch.setattr(plugin, "_choose_image", lambda: source)

    assert config_manager.is_puzzle_admin(10001) is True

    await plugin._start_game(_event(1001, 10001, "开拼图"), "开拼图")

    assert plugin._get_session(1001).active is True


async def test_random_user_cannot_self_promote(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(config_manager, "default_admins", lambda: ["10001"])
    config_path = _use_config(tmp_path, monkeypatch, {"admins": []})

    plugin = _make_plugin(tmp_path, monkeypatch)
    await plugin._add_puzzle_admin(_event(1001, 999999, "拼图加管 999999"), "拼图加管 999999")

    assert config_manager.is_puzzle_admin(999999) is False
    saved = json.loads(config_path.read_text(encoding="utf-8"))
    assert "999999" not in saved.get("admins", [])
    assert config_manager.is_puzzle_admin("10001") is True


# ==================== 管理员按群隔离 ====================


async def test_group_admins_are_isolated_per_group(tmp_path, monkeypatch) -> None:
    _use_config(tmp_path, monkeypatch, {"admins": ["111"]})

    plugin = _make_plugin(tmp_path, monkeypatch)
    source = tmp_path / "source.png"
    Image.new("RGB", (90, 90), (10, 20, 30)).save(source)
    monkeypatch.setattr(plugin, "_choose_image", lambda: source)

    # 全局管理员 111 在 A 群把 222 提升为本群管理员
    await plugin._add_puzzle_admin(_event(2001, 111, "拼图加管 222"), "拼图加管 222")

    # 222 不能管理 B 群
    await plugin._start_game(_event(2002, 222, "开拼图"), "开拼图")
    assert plugin._get_session(2002).active is False

    await plugin._add_puzzle_admin(_event(2002, 222, "拼图加管 333"), "拼图加管 333")
    assert config_manager.is_puzzle_admin(333, 2002) is False

    # 222 只在 A 群是管理员；全局管理员 111 在所有群都有效
    assert config_manager.is_puzzle_admin(222, 2001) is True
    assert config_manager.is_puzzle_admin(222, 2002) is False
    assert config_manager.is_puzzle_admin(111, 2002) is True


def test_legacy_flat_admin_list_still_reads_as_global(tmp_path, monkeypatch) -> None:
    _use_config(tmp_path, monkeypatch, {"admins": ["111"]})

    assert config_manager.is_puzzle_admin("111") is True
    assert config_manager.is_puzzle_admin("111", group_id=999) is True


# ==================== at 段上限 ====================


async def test_score_ranking_caps_at_segments(tmp_path, monkeypatch) -> None:
    plugin = _make_plugin(tmp_path, monkeypatch)
    session = plugin._get_session(1001)
    session.active = True
    session.scores = {str(1000 + i): i for i in range(1, 26)}

    await plugin._send_score(1001)

    segments = plugin.api.post_group_message_segments.await_args.args[1]
    assert sum(1 for seg in segments if seg.get("type") == "at") <= AT_LIMIT
    text = "".join(seg["data"]["text"] for seg in segments if seg.get("type") == "text")
    assert "等25人" in text


def test_text_to_segments_uses_real_at() -> None:
    segments = PintuPlugin._text_to_segments("🥇 [CQ:at,qq=123456]：5 分")
    assert {"type": "at", "data": {"qq": "123456"}} in segments
    assert all("[CQ:at" not in json.dumps(seg, ensure_ascii=False) for seg in segments)


# ==================== 临时棋盘图 ====================


def test_temp_board_path_unique_per_render(tmp_path, monkeypatch) -> None:
    plugin = _make_plugin(tmp_path, monkeypatch)
    session = _ready_session(plugin)

    session.arrangement = _correct_order(3)
    first = plugin._save_puzzle_image(session)
    session.arrangement = list(reversed(_correct_order(3)))
    second = plugin._save_puzzle_image(session)

    assert first != second
    assert first.exists() and second.exists()


async def test_sent_temp_image_is_cleaned_up(tmp_path, monkeypatch) -> None:
    plugin = _make_plugin(tmp_path, monkeypatch)
    image = tmp_path / "temp" / "board.jpg"
    image.write_bytes(b"fake-jpeg")

    await plugin._send_image(1001, image, "当前拼图状态：")

    assert image.exists() is False


async def test_swap_does_not_leave_temp_files(tmp_path, monkeypatch) -> None:
    """连续操作后 temp 目录不应堆积棋盘图"""
    plugin = _make_plugin(tmp_path, monkeypatch)
    session = _ready_session(plugin)
    event = _event(1001, 2001)

    for _ in range(3):
        await plugin._handle_swap(event, 1, 2)

    leftovers = list((tmp_path / "temp").glob("puzzle_*.jpg"))
    assert leftovers == []
