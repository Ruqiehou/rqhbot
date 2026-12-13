"""
pintu 插件 - 九宫格拼图游戏 (rqhbot 插件规范适配版)

将独立的 pintu 拼图游戏适配为 rqhbot 的 PluginBase 规范插件。
支持 2x2/3x3/4x4 多种难度，累计得分排行，原图提示等功能。
"""

import asyncio
import logging
import os
import random
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont
from sdk.pluginsystem import PluginBase, filter_registry
from sdk.core.events import GroupMessageEvent
from sdk.core.messages import MessageSegment

logger = logging.getLogger(__name__)

from .config_manager import (
    add_admin, get_admins, is_puzzle_admin, remove_admin,
    get_total_score, add_total_score, get_total_ranking,
)

PLUGIN_DIR = Path(__file__).resolve().parent
IMAGE_DIR = PLUGIN_DIR / "tupina"
TEMP_DIR = PLUGIN_DIR / "temp"
SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}

# 难度配置：grid_size -> (块数, 完成奖励分, 名称)
DIFFICULTY_MAP = {
    2: (4, 5, "简单"),
    3: (9, 10, "标准"),
    4: (16, 20, "困难"),
}
DEFAULT_GRID_SIZE = 3


def _correct_order(grid_size: int) -> List[int]:
    """生成指定难度的正确顺序"""
    return list(range(1, grid_size * grid_size + 1))


@dataclass
class GameSession:
    group_id: int
    active: bool = False
    grid_size: int = DEFAULT_GRID_SIZE
    original_image_path: str = ""
    tiles: List[Image.Image] = field(default_factory=list)
    arrangement: List[int] = field(default_factory=list)
    scores: Dict[str, int] = field(default_factory=dict)
    # 每个玩家本局已计过分的正确位置：同一位反复来回交换不再重复得分
    scored_positions: Dict[str, set] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    piece_size: Tuple[int, int] = (0, 0)
    hints_used: int = 0
    max_hints: int = 3  # 每局最多提示次数


class PintuPlugin(PluginBase):
    """拼图游戏插件"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "Pintu"
        self.version = "2.1.0"
        self.description = "拼图游戏，支持多种难度、累计得分排行"
        self.author = "pintu"
        self.games: Dict[int, GameSession] = {}
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        IMAGE_DIR.mkdir(parents=True, exist_ok=True)

    async def on_load(
        self,
        api,
        event_bus,
        plugin_dir: Optional[Path] = None,
    ) -> None:
        """插件加载：初始化"""
        await super().on_load(api, event_bus, plugin_dir)

    @filter_registry.group_server()
    async def on_group_message(self, event: GroupMessageEvent) -> None:
        """处理群聊消息 — 拼图游戏指令"""
        text = event.message.plain_text.strip()
        if not text:
            return

        group_id = event.group_id
        user_id = event.user_id

        if text in {"帮助", "/help"}:
            await self._send_help(group_id)
            return

        if text in {"状态", "/puzzle"}:
            await self._send_status(group_id)
            return

        if text in {"得分", "/score"}:
            await self._send_score(group_id)
            return

        if text in {"我的得分", "/myscore"}:
            await self._send_my_score(group_id, user_id)
            return

        if text in {"拼图排行", "/ranking"}:
            await self._send_ranking(group_id)
            return

        if text in {"提示", "/hint"}:
            await self._send_hint(group_id, user_id)
            return

        # 开拼图 [难度]
        if text.startswith("开拼图") or text.startswith("开始拼图") or text == "/startgame":
            await self._start_game(event, text)
            return

        if text in {"结算", "结束拼图", "/endgame"}:
            await self._end_game(event)
            return

        if text in {"重开", "重置拼图", "/resetpuzzle"}:
            await self._reset_current_puzzle(event)
            return

        if text.startswith("拼图加管"):
            await self._add_puzzle_admin(event, text)
            return

        if text.startswith("拼图删管"):
            await self._remove_puzzle_admin(event, text)
            return

        if text == "拼图管理":
            await self._list_puzzle_admins(event)
            return

        swap = self._parse_swap(text)
        if swap:
            await self._handle_swap(event, *swap)
            return

        # 仅对疑似交换指令的输入提示格式错误
        if text.startswith("交换") or re.search(r"\d\s*换|换\s*\d", text) or re.search(r"\d\s*和\s*\d", text):
            await self.api.post_group_message(group_id, "指令格式错误，示例：9换1 或 交换 4 7 或 4和7")
            return

    # ==================== 游戏管理 ====================

    async def _start_game(self, event: GroupMessageEvent, text: str) -> None:
        group_id = event.group_id
        if not await self._is_admin(event):
            await self.api.post_group_message(group_id, "只有拼图管理员可以开始游戏。")
            return

        # 解析难度
        grid_size = self._parse_difficulty(text)

        session = self._get_session(group_id)
        async with session.lock:
            if session.active:
                await self.api.post_group_message(group_id, "已有进行中的游戏，请先使用 结算 结束当前对局。")
                return

            image_path = self._choose_image()
            if not image_path:
                await self.api.post_group_message(group_id, f"本地图片文件夹为空，请先向 {IMAGE_DIR} 添加图片。")
                return

            try:
                tiles, piece_size = self._load_tiles(image_path, grid_size)
            except Exception:
                await self.api.post_group_message(group_id, "图片加载失败，请检查图片文件是否损坏。")
                return

            total_tiles = grid_size * grid_size
            session.active = True
            session.grid_size = grid_size
            session.original_image_path = str(image_path)
            session.tiles = tiles
            session.piece_size = piece_size
            session.scores = {}
            session.scored_positions = {}
            session.arrangement = _correct_order(grid_size)
            session.hints_used = 0
            self._shuffle(session)
            image = self._save_puzzle_image(session)

        difficulty_name = DIFFICULTY_MAP[grid_size][2]
        await self._send_image(group_id, image, f"游戏开始！难度：{difficulty_name}（{grid_size}x{grid_size}）。图片已随机选择并打乱。发送\"9换1\"或\"交换 4 7\"交换碎片。当前拼图如下：")

    async def _end_game(self, event: GroupMessageEvent) -> None:
        group_id = event.group_id
        if not await self._is_admin(event):
            await self.api.post_group_message(group_id, "只有拼图管理员可以结束游戏。")
            return

        session = self._get_session(group_id)
        async with session.lock:
            if not session.active:
                await self.api.post_group_message(group_id, "当前没有进行中的游戏，无需结束。")
                return

            session.active = False
            scores = session.scores.copy()

        if not scores:
            await self.api.post_group_message(group_id, "游戏结束！本局暂无玩家得分。")
            return

        ranking = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        highest = ranking[0][1]
        winners = [self._mention(uid) for uid, score in ranking if score == highest]
        detail = "，".join(f"{self._mention(uid)}({score}分)" for uid, score in ranking)
        if len(winners) > 1:
            text = f"游戏结束！并列第一：{'，'.join(winners)}，得分 {highest}。完整排行：{detail}。恭喜！"
        else:
            text = f"游戏结束！胜利者：{winners[0]}，得分 {highest}。完整排行：{detail}。恭喜！"
        await self._send_text(group_id, text)

    async def _reset_current_puzzle(self, event: GroupMessageEvent) -> None:
        group_id = event.group_id
        if not await self._is_admin(event):
            await self.api.post_group_message(group_id, "只有拼图管理员可以重置拼图。")
            return

        session = self._get_session(group_id)
        async with session.lock:
            if not session.active:
                await self.api.post_group_message(group_id, "当前没有进行中的游戏，请管理员使用 开拼图 开始新对局。")
                return
            self._shuffle(session)
            image = self._save_puzzle_image(session)

        await self._send_image(group_id, image, "拼图已重新打乱，游戏继续！")

    async def _handle_swap(self, event: GroupMessageEvent, first: int, second: int) -> None:
        group_id = event.group_id
        user_id = event.user_id

        session = self._get_session(group_id)
        async with session.lock:
            if not session.active:
                await self.api.post_group_message(group_id, "当前没有进行中的游戏，请管理员使用 开拼图 开始新对局。")
                return

            grid_size = session.grid_size
            max_pos = grid_size * grid_size
            if first == second:
                await self.api.post_group_message(group_id, "不能交换同一个位置，请输入两个不同的数字。")
                return
            if not 1 <= first <= max_pos or not 1 <= second <= max_pos:
                await self.api.post_group_message(group_id, f"交换位置必须在 1~{max_pos} 范围内。")
                return

            before_correct = self._count_correct_tiles(session.arrangement)
            session.arrangement[first - 1], session.arrangement[second - 1] = (
                session.arrangement[second - 1],
                session.arrangement[first - 1],
            )
            after_correct = self._count_correct_tiles(session.arrangement)
            # 防刷分：只对"新归位且该玩家本局尚未计过分"的位置给分，
            # 反复来回交换同一位置不再无限得分
            scored = session.scored_positions.setdefault(str(user_id), set())
            fresh = {
                index
                for index, tile in enumerate(session.arrangement, 1)
                if index == tile
            } - scored
            gained = bool(fresh)
            if fresh:
                scored |= fresh
            completed = session.arrangement == _correct_order(grid_size)

            score = 0
            completion_bonus = 0
            if gained:
                session.scores[str(user_id)] = session.scores.get(str(user_id), 0) + 1
                score = session.scores[str(user_id)]
                # 同步更新累计得分
                add_total_score(user_id, 1)

            if completed:
                # 完成奖励：给最后操作的玩家
                bonus = DIFFICULTY_MAP[grid_size][1]
                completion_bonus = bonus
                session.scores[str(user_id)] = session.scores.get(str(user_id), 0) + bonus
                score = session.scores[str(user_id)]
                add_total_score(user_id, bonus)
                # 重打乱
                self._shuffle(session)

            image = self._save_puzzle_image(session)

        # 构建回复
        if completed and gained:
            text = f"{self._mention(user_id)} 操作正确，获得 1 分，当前总分：{score}。🎉 拼图完成！获得额外奖励 {completion_bonus} 分！拼图已重新打乱，游戏继续！"
        elif completed:
            text = f"已交换位置 {first} 和 {second}。🎉 拼图完成！{self._mention(user_id)} 获得额外奖励 {completion_bonus} 分！拼图已重新打乱，游戏继续！"
        elif gained:
            text = f"{self._mention(user_id)} 操作正确，获得 1 分，当前总分：{score}。"
        else:
            text = f"已交换位置 {first} 和 {second}，本次未得分。"
        await self._send_image(group_id, image, text)

    # ==================== 状态查询 ====================

    async def _send_status(self, group_id: int) -> None:
        session = self._get_session(group_id)
        async with session.lock:
            if not session.active:
                await self.api.post_group_message(group_id, "当前没有进行中的游戏，请管理员使用 开拼图 开始新对局。")
                return
            image = self._save_puzzle_image(session)
        await self._send_image(group_id, image, "当前拼图状态：")

    async def _send_score(self, group_id: int) -> None:
        session = self._get_session(group_id)
        async with session.lock:
            scores = session.scores.copy()
            active = session.active

        if not active:
            await self.api.post_group_message(group_id, "当前没有进行中的游戏，请管理员使用 开拼图 开始新对局。")
            return

        if not scores:
            await self.api.post_group_message(group_id, "当前还没有玩家得分。")
            return

        ranking = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        segments: List[Dict] = [MessageSegment.text("当前得分排行：\n")]
        for index, (uid, score) in enumerate(ranking[:self.MAX_AT_USERS], 1):
            segments.append(MessageSegment.text(f"{index}. "))
            segments.append(MessageSegment.at(int(uid)))
            segments.append(MessageSegment.text(f"：{score} 分\n"))
        if len(ranking) > self.MAX_AT_USERS:
            segments.append(MessageSegment.text(f"等{len(ranking)}人\n"))
        await self.api.post_group_message_segments(group_id, segments)

    async def _send_my_score(self, group_id: int, user_id: int) -> None:
        """查询个人本局和累计得分"""
        session = self._get_session(group_id)
        async with session.lock:
            current_score = session.scores.get(str(user_id), 0)
            active = session.active

        total_score = get_total_score(user_id)
        if active:
            text = f"你的本局得分：{current_score} 分\n累计总分：{total_score} 分"
        else:
            text = f"当前没有进行中的游戏。\n你的累计总分：{total_score} 分"
        await self.api.post_group_message(group_id, text)

    async def _send_ranking(self, group_id: int) -> None:
        """发送累计得分排行"""
        ranking = get_total_ranking(10)
        if not ranking:
            await self.api.post_group_message(group_id, "暂无累计得分记录。")
            return

        lines = ["🏆 拼图累计得分排行："]
        for index, (uid, score) in enumerate(ranking, 1):
            if index == 1:
                medal = "🥇"
            elif index == 2:
                medal = "🥈"
            elif index == 3:
                medal = "🥉"
            else:
                medal = f"{index:2d}."
            lines.append(f"{medal} {self._mention(uid)}：{score} 分")
        await self._send_text(group_id, "\n".join(lines))

    async def _send_hint(self, group_id: int, user_id: int) -> None:
        """发送原图提示"""
        session = self._get_session(group_id)
        async with session.lock:
            if not session.active:
                await self.api.post_group_message(group_id, "当前没有进行中的游戏，无法使用提示。")
                return
            if session.hints_used >= session.max_hints:
                await self.api.post_group_message(group_id, f"本局提示次数已用完（最多 {session.max_hints} 次）。")
                return
            session.hints_used += 1
            remaining = session.max_hints - session.hints_used
            original_path = session.original_image_path

        if not original_path or not Path(original_path).exists():
            await self.api.post_group_message(group_id, "原图文件不存在。")
            return

        await self._send_image(group_id, Path(original_path), f"原图提示（剩余 {remaining} 次）：")

    async def _send_help(self, group_id: int) -> None:
        text = (
            "拼图游戏指令：\n"
            "【游戏管理】\n"
            "开拼图 [难度]：开始新对局（难度：2/3/4，默认3）\n"
            "结算：结束当前对局并结算\n"
            "重开：重新打乱当前拼图\n"
            "【游戏操作】\n"
            "9换1 或 交换 4 7 或 4和7：交换两个位置的碎片\n"
            "状态：查看当前拼图\n"
            "得分：查看本局得分排行\n"
            "我的得分：查看个人本局和累计得分\n"
            "提示：查看原图（每局限3次）\n"
            "【排行与权限】\n"
            "拼图排行：查看累计得分排行\n"
            "拼图加管 QQ号/@用户：添加拼图管理员\n"
            "拼图删管 QQ号/@用户：移除拼图管理员\n"
            "拼图管理：查看拼图管理员\n"
            "帮助：查看本帮助\n"
            "兼容旧命令：/startgame、/endgame、/resetpuzzle、/puzzle、/score、/myscore、/ranking、/hint"
        )
        await self.api.post_group_message(group_id, text)

    # ==================== 消息发送 ====================

    async def _send_image(self, group_id: int, image_path: Path, text: str) -> None:
        """发送棋盘图；无论成功与否都清掉临时文件，避免 temp 目录堆积"""
        try:
            if "[CQ:at" in text:
                segments = self._text_to_segments(text)
                segments.append(MessageSegment.image(str(image_path)))
                await self.api.post_group_message_segments(group_id, segments)
                return
            await self.api.post_group_message(group_id, text, image_path=str(image_path))
        finally:
            try:
                path = Path(image_path)
                if path.parent == TEMP_DIR:
                    path.unlink(missing_ok=True)
            except OSError:
                pass

    # ==================== 权限管理 ====================

    async def _is_admin(self, event: GroupMessageEvent) -> bool:
        return is_puzzle_admin(event.user_id, event.group_id)

    async def _add_puzzle_admin(self, event: GroupMessageEvent, text: str) -> None:
        group_id = event.group_id
        if not await self._is_admin(event):
            await self.api.post_group_message(group_id, "只有拼图管理员可以管理拼图权限。")
            return

        target = self._extract_target_user_id(event, text, "拼图加管")
        if not target:
            await self.api.post_group_message(group_id, "格式错误，请使用：拼图加管 QQ号 或 拼图加管 @用户")
            return

        if add_admin(target, group_id):
            await self.api.post_group_message(group_id, f"已将 {target} 添加为本群拼图管理员。")
        else:
            await self.api.post_group_message(group_id, f"{target} 已经是本群拼图管理员。")

    async def _remove_puzzle_admin(self, event: GroupMessageEvent, text: str) -> None:
        group_id = event.group_id
        user_id = event.user_id
        if not await self._is_admin(event):
            await self.api.post_group_message(group_id, "只有拼图管理员可以管理拼图权限。")
            return

        target = self._extract_target_user_id(event, text, "拼图删管")
        if not target:
            await self.api.post_group_message(group_id, "格式错误，请使用：拼图删管 QQ号 或 拼图删管 @用户")
            return

        if str(target) == str(user_id) and len(get_admins(group_id)) <= 1:
            await self.api.post_group_message(group_id, "不能移除最后一个拼图管理员。")
            return

        if remove_admin(target, group_id):
            await self.api.post_group_message(group_id, f"已移除本群拼图管理员 {target}。")
        else:
            await self.api.post_group_message(group_id, f"{target} 不是本群拼图管理员。")

    async def _list_puzzle_admins(self, event: GroupMessageEvent) -> None:
        group_id = event.group_id
        if not await self._is_admin(event):
            await self.api.post_group_message(group_id, "只有拼图管理员可以查看拼图权限。")
            return

        admins = get_admins(group_id)
        if not admins:
            await self.api.post_group_message(group_id, "本群暂无拼图管理员。")
            return

        admin_list = "\n".join(f"- {admin}" for admin in admins)
        await self.api.post_group_message(group_id, f"拼图管理员名单：\n{admin_list}")

    def _extract_target_user_id(self, event: GroupMessageEvent, text: str, prefix: str) -> Optional[str]:
        """从 @ 消息段中提取目标用户 ID"""
        for seg in event.message.segments:
            if seg.get("type") == "at":
                qq = seg.get("data", {}).get("qq", "")
                if qq:
                    return str(qq)

        target = text.removeprefix(prefix).strip()
        if target.isdigit():
            return target
        return None

    # ==================== 游戏逻辑 ====================

    def _get_session(self, group_id: int) -> GameSession:
        if group_id not in self.games:
            self.games[group_id] = GameSession(group_id=group_id)
        return self.games[group_id]

    def _parse_difficulty(self, text: str) -> int:
        """从指令文本解析难度，返回 grid_size"""
        # 匹配数字 2/3/4
        match = re.search(r"[234]", text)
        if match:
            return int(match.group())
        # 匹配中文难度
        if "简单" in text or "easy" in text.lower():
            return 2
        if "困难" in text or "hard" in text.lower():
            return 4
        return DEFAULT_GRID_SIZE

    def _choose_image(self) -> Optional[Path]:
        if not IMAGE_DIR.exists():
            return None
        images = [
            path
            for path in IMAGE_DIR.rglob("*")
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
        ]
        if not images:
            return None
        return random.choice(images)

    def _load_tiles(self, image_path: Path, grid_size: int) -> Tuple[List[Image.Image], Tuple[int, int]]:
        with Image.open(image_path) as image:
            image = image.convert("RGB")
            width, height = image.size
            piece = min(width, height) // grid_size
            left = (width - piece * grid_size) // 2
            top = (height - piece * grid_size) // 2
            image = image.crop((left, top, left + piece * grid_size, top + piece * grid_size))
            tiles = []
            for row in range(grid_size):
                for col in range(grid_size):
                    box = (col * piece, row * piece, (col + 1) * piece, (row + 1) * piece)
                    tiles.append(image.crop(box).copy())
        return tiles, (piece, piece)

    def _shuffle(self, session: GameSession) -> None:
        correct = _correct_order(session.grid_size)
        arrangement = correct.copy()
        while arrangement == correct:
            random.shuffle(arrangement)
        session.arrangement = arrangement
        # 新棋盘：清空已计分位置，允许在新一波里正常得分
        session.scored_positions.clear()

    def _count_correct_tiles(self, arrangement: List[int]) -> int:
        return sum(1 for index, tile in enumerate(arrangement, 1) if index == tile)

    def _save_puzzle_image(self, session: GameSession) -> Path:
        piece_w, piece_h = session.piece_size
        grid_size = session.grid_size
        image = Image.new("RGB", (piece_w * grid_size, piece_h * grid_size), "white")
        for index, tile_index in enumerate(session.arrangement):
            row, col = divmod(index, grid_size)
            image.paste(session.tiles[tile_index - 1], (col * piece_w, row * piece_h))

        draw = ImageDraw.Draw(image)
        font = self._get_font(max(18, piece_w // 6))
        for index in range(grid_size * grid_size):
            row, col = divmod(index, grid_size)
            x = col * piece_w
            y = row * piece_h
            draw.rectangle(
                (x, y, x + piece_w - 1, y + piece_h - 1),
                outline=(255, 255, 255),
                width=max(2, piece_w // 80),
            )
            label = str(index + 1)
            bbox = draw.textbbox((0, 0), label, font=font)
            label_w = bbox[2] - bbox[0]
            label_h = bbox[3] - bbox[1]
            padding = max(6, piece_w // 35)
            draw.rectangle(
                (x + padding, y + padding, x + padding * 2 + label_w, y + padding * 2 + label_h),
                fill=(0, 0, 0),
            )
            draw.text(
                (x + padding * 1.5, y + padding * 1.2),
                label,
                fill=(255, 255, 255),
                font=font,
            )

        # 每次渲染用唯一文件名：并发交换时不会互相覆盖
        output = TEMP_DIR / f"puzzle_{session.group_id}_{uuid.uuid4().hex}.jpg"
        image.save(output, "JPEG", quality=90)
        return output

    @staticmethod
    def _get_font(size: int) -> ImageFont.FreeTypeFont:
        """加载字体，带多级 fallback"""
        font_candidates = [
            "msyh.ttc", "simhei.ttf", "arial.ttf", "DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        for font_name in font_candidates:
            try:
                return ImageFont.truetype(font_name, size)
            except Exception:
                pass
        # 尝试加载插件目录下的字体
        local_font = PLUGIN_DIR / "fonts" / "default.ttf"
        if local_font.exists():
            try:
                return ImageFont.truetype(str(local_font), size)
            except Exception:
                pass
        return ImageFont.load_default()

    @staticmethod
    def _parse_swap(text: str) -> Optional[Tuple[int, int]]:
        """解析交换指令，支持多种格式"""
        # 格式1: 9换1
        match = re.fullmatch(r"(\d+)\s*换\s*(\d+)", text)
        if match:
            return int(match.group(1)), int(match.group(2))
        # 格式2: 交换 4 7
        match = re.fullmatch(r"交换\s+(\d+)\s+(\d+)", text)
        if match:
            return int(match.group(1)), int(match.group(2))
        # 格式3: 4和7 / 4 与 7
        match = re.fullmatch(r"(\d+)\s*(?:和|与)\s*(\d+)", text)
        if match:
            return int(match.group(1)), int(match.group(2))
        # 格式4: 4 7（两个数字空格分隔）
        match = re.fullmatch(r"(\d+)\s+(\d+)", text)
        if match:
            return int(match.group(1)), int(match.group(2))
        return None

    # 单条消息里最多展示的 at 人数（与发布版一致，避免 @ 过多被风控）
    MAX_AT_USERS = 10

    # 文本中的 at 标记（[CQ:at,qq=N]）匹配器
    _AT_PATTERN = re.compile(r"\[CQ:at,qq=(\d+)\]")

    @classmethod
    def _text_to_segments(cls, text: str) -> List[Dict]:
        """把文本里的 [CQ:at,qq=N] 标记转成真正的 at 消息段

        数组格式后端不会解析字面 CQ 码，直接发文本会让用户看到 "[CQ:at,qq=...]"。
        """
        segments: List[Dict] = []
        pos = 0
        for match in cls._AT_PATTERN.finditer(text):
            if match.start() > pos:
                segments.append(MessageSegment.text(text[pos:match.start()]))
            segments.append(MessageSegment.at(int(match.group(1))))
            pos = match.end()
        if pos < len(text):
            segments.append(MessageSegment.text(text[pos:]))
        return segments

    async def _send_text(self, group_id: int, text: str) -> None:
        """发送文本；含 at 时改用消息段发送"""
        if "[CQ:at" in text:
            await self.api.post_group_message_segments(
                group_id, self._text_to_segments(text)
            )
        else:
            await self.api.post_group_message(group_id, text)

    @staticmethod
    def _mention(user_id) -> str:
        return f"[CQ:at,qq={user_id}]"
