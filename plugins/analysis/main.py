"""群词云插件（标准版）

基于群总结（group_summary）插件记录的发言做高频词统计，自己不做任何消息落盘：

- ``词云 [N天]``   文本 Top20 高频词榜
- ``词云图 [N天]`` 渲染 PNG 词云图（PIL 绘制，落 ``data/wordclouds/``，只保留最近 30 张）

jieba 可选（缺失时正则切词）；Pillow 或中文字体缺失时 ``词云图`` 自动降级为文字榜。
依赖插件未加载时给出提示。
"""

from __future__ import annotations

import logging
import math
import random
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

logger = logging.getLogger(__name__)

DEFAULT_DAYS = 7
MAX_DAYS = 30
TOP_N = 20
IMAGE_TOP_N = 80
MAX_IMAGES = 30
IMAGE_SIZE = (1200, 800)

COLORS = (
    "#2563eb", "#16a34a", "#dc2626", "#9333ea",
    "#ea580c", "#0891b2", "#be123c", "#4f46e5",
)

# 中文字体候选：先系统名，再常见绝对路径
FONT_CANDIDATES = (
    "msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc",
    "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)

HELP_TEXT = (
    "☁ 词云命令：\n"
    "词云 - 本群最近 7 天高频词榜\n"
    "词云 <天数> - 最近 N 天（上限 30）\n"
    "词云图 [天数] - 生成词云图片（缺字体/Pillow 时自动降级为文字榜）\n"
    "词云帮助 - 显示本说明\n"
    "数据源：群总结（group_summary）插件记录的发言"
)

# 停用词（参考群总结插件 STOP_WORDS 扩充）
STOP_WORDS = {
    "的", "了", "是", "我", "你", "他", "她", "它", "和", "就", "都", "也", "很",
    "在", "有", "没", "不", "啊", "吗", "吧", "呢", "一个", "这个", "那个", "什么",
    "怎么", "为什么", "可以", "不是", "还是", "然后", "如果", "但是", "所以", "因为", "已经",
    "没有", "自己", "大家", "现在", "一下", "一些", "一样", "一般", "比较", "非常",
    "真的", "还有", "只是", "不过", "其实", "可能", "应该", "这样", "那样", "这里",
    "那里", "以后", "之前", "而且", "或者", "虽然", "哈哈", "哈哈哈", "嘿嘿", "嗯嗯",
    "哦哦", "呜呜", "嗷嗷", "emm", "emmm", "hhh", "ok", "OK", "xswl", "yyds", "nb",
    "之类的", "什么的", "是吧", "对吧", "怎么样", "好吧", "这样子的",
}

# 非内容标记清理
_NOISE_RES = (
    re.compile(r"\[上方为合并[^\]]*\]"),
    re.compile(r"\[表情:[^\]]*\]"),
    re.compile(r"https?://\S+"),
    re.compile(r"@\d+"),
    re.compile(r"\[图片\]|\[语音\]|\[视频\]|\[文件\]"),
)
_FALLBACK_WORD_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9_]{2,}")


class AnalysisPlugin(PluginBase):
    """群词云插件：高频词文本榜 + 词云图"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "analysis"
        self.version = "2.1.0"
        self.description = "群词云：基于群总结发言记录的高频词文本榜与词云图"
        self.author = "rqh"
        self._font_path: str | None = None
        self._font_checked = False

    @filter_registry.group_server(prefixes=["词云"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理词云 / 词云图命令"""
        text: str = event.message.get_plain_text().strip()
        if text in ("词云帮助", "词云图帮助"):
            await self.reply_with_event(event, HELP_TEXT)
            return

        rest: str = text[len("词云"):].strip()
        want_image: bool = rest.startswith("图")
        if want_image:
            rest = rest[len("图"):].strip()
        days: int = self._parse_days(rest)

        try:
            if want_image:
                await self._send_image(event, days)
            else:
                await self.reply_with_event(event, await self._report(str(event.group_id), days))
        except RuntimeError as e:
            # 依赖缺失等可预期错误：原样回显，不加"统计失败"前缀
            await self.reply_with_event(event, str(e))
        except Exception as e:  # 兜底：不向宿主抛异常
            logger.warning("词云统计失败：%s", e)
            await self.reply_with_event(event, f"词云统计失败：{e}")

    @staticmethod
    def _parse_days(arg: str) -> int:
        if not arg:
            return DEFAULT_DAYS
        if any(word in arg for word in ("今日", "今天")):
            return 1
        m = re.search(r"\d+", arg)
        if not m:
            return DEFAULT_DAYS
        return max(1, min(int(m.group(0)), MAX_DAYS))

    # ==================== 取数 ====================

    def _records(self, group_id: str, days: int) -> list[dict[str, Any]]:
        """从 group_summary 取该群最近 days 天的发言记录"""
        manager = self._plugin_manager
        if manager is None:
            raise RuntimeError("词云功能依赖「群总结」插件，当前插件管理器未就绪，无法统计。")
        summary = manager.get_plugin("group_summary")
        if summary is None:
            raise RuntimeError("词云功能依赖「群总结」插件的发言记录，当前 group_summary 插件未加载，无法统计。")
        try:
            return list(summary._iter_records(group_id, days))
        except Exception as e:
            logger.warning("读取群发言记录失败：%s", e)
            raise RuntimeError("读取群发言记录失败，请稍后再试。") from e

    def _texts(self, group_id: str, days: int) -> list[str]:
        texts = [self._clean(str(r.get("text", ""))) for r in self._records(group_id, days)]
        return [t for t in texts if t]

    def _word_counter(self, texts: list[str]) -> Counter[str]:
        counter: Counter[str] = Counter()
        for t in texts:
            counter.update(self._extract_words(t))
        return counter

    # ==================== 文本榜 ====================

    async def _report(self, group_id: str, days: int) -> str:
        texts = self._texts(group_id, days)
        period = "最近 7 天" if days == DEFAULT_DAYS else f"最近 {days} 天"
        if not texts:
            return f"☁ 本群{period}暂无发言记录，多聊聊天再来生成词云吧~"
        top = self._word_counter(texts).most_common(TOP_N)
        if not top:
            return f"☁ 本群{period}有 {len(texts)} 条发言，但没有提取到有效词语（可能都太短或是表情）。"
        lines: list[str] = [f"☁ 本群词云榜（{period}，{len(texts)} 条发言）", ""]
        for idx, (word, count) in enumerate(top, 1):
            lines.append(f"{idx}. {word} ×{count}")
        return "\n".join(lines)

    # ==================== 词云图 ====================

    async def _send_image(self, event: GroupMessageEvent, days: int) -> None:
        group_id = str(event.group_id)
        texts = self._texts(group_id, days)
        period = "今日" if days == 1 else f"最近{days}天"
        if not texts:
            await self.reply_with_event(event, f"☁ 本群{period}暂无发言记录，生成不了词云图~")
            return
        top = self._word_counter(texts).most_common(IMAGE_TOP_N)
        if not top:
            await self.reply_with_event(event, f"☁ 本群{period}有 {len(texts)} 条发言，但没有提取到有效词语。")
            return

        try:
            png = await self.run_in_executor(self._render_wordcloud, group_id, days, top)
        except Exception as e:
            logger.warning("渲染词云图失败：%s", e, exc_info=True)
            png = None

        if png is None:
            # Pillow / 中文字体缺失：降级为文字榜，功能不中断
            await self.reply_with_event(
                event, "☁ 词云图渲染不可用（缺 Pillow 或中文字体），改发文字榜\n\n" + await self._report(group_id, days)
            )
            return

        summary = "、".join(f"{word}({count})" for word, count in top[:15])
        message = f"☁ 群词云已生成\n范围：{period}\n发言：{len(texts)} 条\n高频词：{summary}"
        try:
            await self.api.post_group_message(
                group_id=event.group_id, message=message, image_path=str(png)
            )
        except Exception as e:
            logger.warning("发送词云图片失败：%s", e)
            await self.reply_with_event(event, f"{message}\n图片已保存：{png}")

    def _render_wordcloud(
        self, group_id: str, days: int, words: list[tuple[str, int]]
    ) -> Path | None:
        """渲染 PNG 词云图并返回路径；缺 Pillow 或字体时返回 None"""
        try:
            from PIL import Image, ImageDraw, ImageFont
        except ImportError:
            logger.warning("未安装 Pillow，词云图不可用")
            return None

        font_path = self._find_font()
        if font_path is None:
            logger.warning("找不到可用的中文字体，词云图不可用")
            return None

        width, height = IMAGE_SIZE
        max_count = max(count for _, count in words)
        min_count = min(count for _, count in words)
        rng = random.Random(f"{group_id}-{days}-{max_count}")

        layouts: list[tuple[str, float, float, float, str]] = []
        placed: list[tuple[float, float, float, float]] = []
        for index, (word, count) in enumerate(words[:IMAGE_TOP_N]):
            size = self._scale_font(count, min_count, max_count)
            x, y = self._find_position(rng, width, height, word, size, placed, index)
            layouts.append((word, x, y, size, COLORS[index % len(COLORS)]))

        title = f"群 {group_id} {'今日' if days == 1 else f'最近{days}天'}词云"
        try:
            title_font = ImageFont.truetype(font_path, 34)
        except OSError:
            title_font = ImageFont.load_default()

        img = Image.new("RGB", (width, height), "#f8fafc")
        draw = ImageDraw.Draw(img)
        draw.text((width / 2, 20), title, fill="#0f172a", font=title_font, anchor="mt")
        for word, x, y, size, color in layouts:
            try:
                font = ImageFont.truetype(font_path, int(size))
            except OSError:
                font = ImageFont.load_default()
            draw.text((x, y), word, fill=color, font=font, anchor="mm")

        out_dir = self._resolve_plugin_dir() / "data" / "wordclouds"
        out_dir.mkdir(parents=True, exist_ok=True)
        png_path = out_dir / f"wordcloud_{group_id}_{time.strftime('%Y%m%d_%H%M%S')}.png"
        img.save(png_path, "PNG")
        self._prune_images(out_dir)
        return png_path

    @staticmethod
    def _prune_images(out_dir: Path, keep: int = MAX_IMAGES) -> None:
        """只保留最近 keep 张词云图，避免插件目录无限膨胀"""
        try:
            files = sorted(
                (p for p in out_dir.glob("wordcloud_*.png")),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        except OSError:
            return
        for old in files[keep:]:
            try:
                old.unlink()
            except OSError:
                continue

    def _find_font(self) -> str | None:
        """按候选列表找可用中文字体，结果缓存"""
        if self._font_checked:
            return self._font_path
        from PIL import ImageFont

        self._font_checked = True
        for candidate in FONT_CANDIDATES:
            try:
                ImageFont.truetype(candidate, 20)
            except (OSError, IOError):
                continue
            self._font_path = candidate
            return candidate
        self._font_path = None
        return None

    @staticmethod
    def _scale_font(count: int, min_count: int, max_count: int) -> float:
        if max_count == min_count:
            return 42.0
        ratio = (count - min_count) / (max_count - min_count)
        return 20 + math.sqrt(ratio) * 58

    @staticmethod
    def _find_position(
        rng: random.Random,
        width: int,
        height: int,
        word: str,
        size: float,
        placed: list[tuple[float, float, float, float]],
        index: int,
    ) -> tuple[float, float]:
        """阿基米德螺旋找空位；放不下就退回随机位置"""
        estimate_w = max(30.0, len(word) * size * 0.62)
        estimate_h = size * 1.15
        cx, cy = width / 2, height / 2 + 20
        for step in range(600):
            angle = step * 0.55 + index
            radius = 8 + step * 2.2
            x = cx + math.cos(angle) * radius + rng.uniform(-8, 8)
            y = cy + math.sin(angle) * radius * 0.62 + rng.uniform(-8, 8)
            box = (x - estimate_w / 2, y - estimate_h, x + estimate_w / 2, y + estimate_h / 3)
            if box[0] < 20 or box[1] < 80 or box[2] > width - 20 or box[3] > height - 20:
                continue
            if not any(AnalysisPlugin._overlap(box, other) for other in placed):
                placed.append(box)
                return x, y
        x = rng.randint(80, width - 80)
        y = rng.randint(120, height - 60)
        placed.append((x - estimate_w / 2, y - estimate_h, x + estimate_w / 2, y + estimate_h / 3))
        return float(x), float(y)

    @staticmethod
    def _overlap(
        a: tuple[float, float, float, float], b: tuple[float, float, float, float]
    ) -> bool:
        padding = 8
        return not (
            a[2] + padding < b[0]
            or a[0] - padding > b[2]
            or a[3] + padding < b[1]
            or a[1] - padding > b[3]
        )

    # ==================== 文本处理 ====================

    @staticmethod
    def _clean(text: str) -> str:
        for pattern in _NOISE_RES:
            text = pattern.sub(" ", text)
        return text.strip()

    @staticmethod
    def _extract_words(text: str) -> list[str]:
        """分词：优先 jieba，缺失时降级为正则切词；过滤停用词与纯数字"""
        try:
            import jieba
            words: list[str] | list[Any] = jieba.lcut(text)
        except ImportError:
            words = _FALLBACK_WORD_RE.findall(text)
        result: list[str] = []
        for w in words:
            w = w.strip()
            if len(w) < 2 or w in STOP_WORDS or w.isdigit():
                continue
            if not re.search(r"[\u4e00-\u9fffA-Za-z0-9_]", w):
                continue
            result.append(w)
        return result
