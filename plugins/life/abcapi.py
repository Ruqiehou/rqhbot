#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
数字转中文、文字转图片等功能
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

import httpx
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

# 全局 httpx 异步客户端（复用连接池）
_http_client: Optional[httpx.AsyncClient] = None


def get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(timeout=httpx.Timeout(10.0))
    return _http_client


async def close_http_client() -> None:
    global _http_client
    if _http_client is not None:
        await _http_client.aclose()
        _http_client = None


class NumberToChineseAPI:
    """数字转中文API"""

    def __init__(self) -> None:
        self.digits = "零一二三四五六七八九"
        self.units = ["", "十", "百", "千"]
        self.big_units = ["", "万", "亿", "兆", "京", "垓", "秭", "穰", "沟", "涧", "正", "载"]

    def convert(self, num) -> str:
        if isinstance(num, str):
            num = num.strip()
            if not num:
                raise ValueError("输入不能为空")

            if "e" in num.lower():
                try:
                    num_float = float(num)
                    num = f"{num_float:.15f}".rstrip("0").rstrip(".")
                except ValueError:
                    raise ValueError("无效的数字格式")

            if "." in num:
                return self._convert_float(num)
            else:
                if not num.lstrip("-").lstrip("+").isdigit():
                    raise ValueError("无效的整数格式")
                return self._convert_integer(num)

        elif isinstance(num, (int, float)):
            if isinstance(num, int):
                return self._convert_integer(str(num))
            else:
                num_str = f"{num:.15f}".rstrip("0").rstrip(".")
                return self._convert_float(num_str)
        else:
            raise TypeError("输入类型不支持，请传入 int、float 或 str")

    def _convert_integer(self, num_str: str) -> str:
        if num_str.startswith("-"):
            return "负" + self._convert_positive_integer(num_str[1:])

        num_str = num_str.lstrip("0")
        if not num_str:
            return "零"

        return self._convert_positive_integer(num_str)

    def _convert_float(self, num_str: str) -> str:
        if "e" in num_str.lower():
            try:
                num_float = float(num_str)
                num_str = f"{num_float:.15f}".rstrip("0").rstrip(".")
            except ValueError:
                raise ValueError("无效的科学计数法格式")

        if "." in num_str:
            parts = num_str.split(".")
            integer_part = parts[0]
            decimal_part = parts[1]

            integer_chinese = self._convert_integer(integer_part)
            decimal_chinese = "".join(
                self.digits[int(d)] for d in decimal_part if d.isdigit()
            )
            return f"{integer_chinese}点{decimal_chinese}"
        else:
            return self._convert_integer(num_str)

    def _convert_positive_integer(self, num_str: str) -> str:
        if num_str == "0":
            return "零"

        if len(num_str) > 36:
            raise ValueError(
                f"数字过长，最大支持36位数，当前为{len(num_str)}位"
            )

        result = ""
        group = 0

        for i in range(len(num_str), 0, -4):
            start = max(0, i - 4)
            section_str = num_str[start:i]
            section_num = int(section_str) if section_str else 0

            if section_num != 0:
                section_chinese = self._convert_section(section_num)
                if group > 0:
                    section_chinese += self.big_units[group]
                result = section_chinese + result
            elif group > 0 and result:
                if not result.startswith("零"):
                    result = "零" + result

            group += 1

        if result.startswith("一十"):
            result = result[1:]

        return result

    def _convert_section(self, n: int) -> str:
        if n == 0:
            return "零"

        result = ""
        str_n = str(n)
        length = len(str_n)

        for i, digit in enumerate(str_n):
            d = int(digit)
            unit = self.units[length - i - 1]
            if d != 0:
                result += self.digits[d] + unit
            else:
                if result and result[-1] != "零":
                    result += "零"

        return result.rstrip("零")


class TextToImageAPI:
    """文字转图片API"""

    def __init__(
        self,
        font_path: Optional[str] = None,
        font_size: int = 36,
        text_color: str = "#2E86AB",
        background_color: str = "#F8F9FA",
        padding: int = 20,
        line_spacing: int = 10,
        max_width: int = 800,
        max_height: int = 2000,
        max_text_length: int = 2000,
    ):
        self.font_size = font_size
        self.text_color = self._parse_color(text_color)
        self.background_color = self._parse_color(background_color)
        self.padding = padding
        self.line_spacing = line_spacing
        self.max_width = max_width
        self.max_height = max_height
        self.max_text_length = max_text_length

        self.font = self._load_font(font_path, font_size)
        self._font_metrics_cache: Dict[str, Tuple[int, int, int, int]] = {}

    def _parse_color(self, color_str: str) -> Tuple[int, int, int]:
        if color_str.startswith("#"):
            color_str = color_str.lstrip("#")
            if len(color_str) == 3:
                color_str = "".join(c * 2 for c in color_str)
            return tuple(int(color_str[i : i + 2], 16) for i in (0, 2, 4))
        if color_str.startswith("rgb"):
            match = re.match(r"rgb\((\d+),\s*(\d+),\s*(\d+)\)", color_str)
            if match:
                return tuple(int(x) for x in match.groups())
        return (0, 0, 0)

    def _load_font(
        self, font_path: Optional[str], font_size: int
    ) -> ImageFont.FreeTypeFont:
        # 跨平台中文字体候选路径
        system_fonts = [
            # Windows
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simsun.ttc",
            # Linux
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/arphic/uming.ttc",
            # macOS
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
        ]

        try:
            if font_path and os.path.exists(font_path):
                return ImageFont.truetype(font_path, font_size)

            for font in system_fonts:
                if os.path.exists(font):
                    return ImageFont.truetype(font, font_size)

            logger.warning("未找到可用中文字体，回退到默认字体（中文可能无法显示）")
            return ImageFont.load_default()

        except Exception as e:
            logger.error(f"字体加载失败: {e}", exc_info=True)
            return ImageFont.load_default()

    def _get_text_bbox(self, text: str) -> Tuple[int, int, int, int]:
        if text in self._font_metrics_cache:
            return self._font_metrics_cache[text]

        bbox = self.font.getbbox(text)
        self._font_metrics_cache[text] = bbox
        return bbox

    def _wrap_text_smart(self, text: str, max_width: int) -> List[str]:
        if not self.font:
            return [text]

        lines: List[str] = []
        current_line = ""
        words: List[str] = []

        for char in text:
            if char.isspace():
                if words:
                    current_line = "".join(words)
                    words = []
                current_line += char
            elif ord(char) < 128:
                words.append(char)
            else:
                if words:
                    current_line = "".join(words)
                    words = []
                test_line = current_line + char
                bbox = self._get_text_bbox(test_line)
                test_width = bbox[2] - bbox[0]

                if test_width <= max_width - 2 * self.padding:
                    current_line = test_line
                else:
                    if current_line.strip():
                        lines.append(current_line.strip())
                    current_line = char

        if words:
            current_line = current_line + "".join(words)

        if current_line.strip():
            lines.append(current_line.strip())

        return lines

    def convert_to_image(
        self,
        text: str,
        output_path: Optional[str] = None,
        img_format: str = "PNG",
    ) -> Image.Image:
        if not text or not text.strip():
            raise ValueError("文本不能为空")

        if len(text) > self.max_text_length:
            text = text[: self.max_text_length] + "...(文本过长，已截断)"

        max_text_width = self.max_width - 2 * self.padding
        lines = self._wrap_text_smart(text, self.max_width)

        max_w = 0
        total_height = 0

        for line in lines:
            bbox = self._get_text_bbox(line)
            line_width = bbox[2] - bbox[0]
            line_height = bbox[3] - bbox[1]

            max_w = max(max_w, line_width)
            total_height += line_height + self.line_spacing

        if lines:
            total_height -= self.line_spacing

        width = min(max_w + 2 * self.padding, self.max_width)
        height = min(total_height + 2 * self.padding, self.max_height)

        image = Image.new("RGB", (width, height), self.background_color)
        draw = ImageDraw.Draw(image)

        y_position = self.padding

        for line in lines:
            if not line.strip():
                y_position += self.font_size + self.line_spacing
                continue

            bbox = self._get_text_bbox(line)
            line_height = bbox[3] - bbox[1]
            text_width = bbox[2] - bbox[0]

            x_position = (width - text_width) // 2

            draw.text((x_position, y_position), line, font=self.font, fill=self.text_color)

            y_position += line_height + self.line_spacing

        if output_path:
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            image.save(output_path, format=img_format, optimize=True)

        return image

    def convert_for_bot(
        self, text: str, save_dir: str = "plugins/life/picall"
    ) -> str:
        timestamp = int(time.time())
        text_hash = hashlib.md5(text.encode("utf-8")).hexdigest()[:8]
        filename = f"text_image_{timestamp}_{text_hash}.png"
        output_path = os.path.join(save_dir, filename)

        self.convert_to_image(text, output_path)

        return output_path


class IPInfoAPI:
    """IP信息查询API（异步）"""

    def __init__(self, base_url: str = "https://api.52vmy.cn/api/query/itad/pro"):
        self.base_url = base_url

    async def query_ip(self, ip_address: str) -> str:
        try:
            url = f"{self.base_url}?ip={urllib.parse.quote(ip_address)}"
            client = get_http_client()
            response = await client.get(url)
            response.raise_for_status()
            return response.text
        except httpx.HTTPError as e:
            return f"Error: {str(e)}"
