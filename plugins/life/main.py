# ==================== 系统必要导入 ====================
import os
import ipaddress
import logging
import datetime
import re
from sdk.pluginsystem import PluginBase, filter_registry
from sdk.core.events import GroupMessageEvent, PrivateMessageEvent

# ==================== 功能自主导入 ====================
from .abcapi import IPInfoAPI, NumberToChineseAPI, TextToImageAPI, close_http_client
from .zm import zimu

logger = logging.getLogger(__name__)

config_dir = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(config_dir, "help.md"), "r", encoding="utf-8") as f:
    helptxt = f.read()

# 生成图片的临时目录
temp_dir = os.path.join(config_dir, "temp")
if not os.path.exists(temp_dir):
    os.makedirs(temp_dir)

# ==================== 指令前缀 ====================
NUMBER_PREFIXES = ["数字转中文", "数字转汉字", "转中文", "转汉字"]
TEXT_IMAGE_PREFIXES = ["文字转图", "文字转图片", "文字图片", "转图片"]
IP_PREFIXES = ["IP查询", "ip查询", "IP地址查询", "ip地址查询", "查IP", "查ip"]
ALPHABET_PREFIXES = ["字母拼图", "拼字"]

MAX_ALPHABET_LENGTH = 60


class LifePlugin(PluginBase):
    """Life实用工具 - 数字转中文、文字转图、IP查询、字母拼图"""

    def __init__(self):
        super().__init__()
        self.name = "life"
        self.version = "2.2.0"
        self.description = "实用工具 - 数字转中文、文字转图、IP查询、字母拼图"
        self.author = "rqh"
        self.enabled = True
        self.config = {}

        self.help_keywords = ["帮助", "使用说明", "功能"]
        self.command_prefixes = NUMBER_PREFIXES + TEXT_IMAGE_PREFIXES + IP_PREFIXES + ALPHABET_PREFIXES

        self.number_api = NumberToChineseAPI()
        self.text_image_api = TextToImageAPI()
        self.ip_api = IPInfoAPI()

    async def on_load(self, api, event_bus, plugin_dir=None):
        """插件加载时调用"""
        await super().on_load(api, event_bus, plugin_dir)
        self.config = await self.load_config()

    async def on_unload(self):
        """插件卸载时调用"""
        await close_http_client()
        await super().on_unload()

    @filter_registry.group_server
    async def rqhbase_group(self, event: GroupMessageEvent):
        raw_message = event.message.plain_text.strip()
        await self._process_keywords(event, raw_message)

    @filter_registry.private_server
    async def rqhbase_private(self, event: PrivateMessageEvent):
        raw_message = event.message.plain_text.strip()
        await self._process_keywords(event, raw_message)

    # ==================== 指令路由 ====================

    @filter_registry.group_server(prefixes=NUMBER_PREFIXES)
    @filter_registry.private_server(prefixes=NUMBER_PREFIXES)
    async def cmd_number_to_chinese(self, event):
        """数字转中文 —— 例：数字转中文 1234"""
        raw_message = event.message.plain_text.strip()
        number_text = self._strip_prefix(raw_message, NUMBER_PREFIXES)
        if not number_text:
            await self._reply(event, "用法：数字转中文 1234")
            return

        try:
            result = self.number_api.convert(number_text)
            await self._reply(event, f"{number_text} = {result}")
        except (ValueError, TypeError) as e:
            await self._reply(event, f"转换失败：{e}")

    @filter_registry.group_server(prefixes=TEXT_IMAGE_PREFIXES)
    @filter_registry.private_server(prefixes=TEXT_IMAGE_PREFIXES)
    async def cmd_text_to_image(self, event):
        """文字转图 —— 例：文字转图 你好世界"""
        raw_message = event.message.plain_text.strip()
        text = self._strip_prefix(raw_message, TEXT_IMAGE_PREFIXES)
        if not text:
            await self._reply(event, "用法：文字转图 你好世界")
            return

        try:
            image_path = await self.run_in_executor(
                self.text_image_api.convert_for_bot, text, temp_dir
            )
            await self._reply_image(event, "已为你生成文字图片", image_path)
        except Exception as e:
            logger.error(f"文字转图失败: {e}", exc_info=True)
            await self._reply(event, f"生成图片失败：{e}")

    @filter_registry.group_server(prefixes=IP_PREFIXES)
    @filter_registry.private_server(prefixes=IP_PREFIXES)
    async def cmd_ip_query(self, event):
        """IP 查询 —— 例：IP查询 8.8.8.8"""
        raw_message = event.message.plain_text.strip()
        ip_text = self._strip_prefix(raw_message, IP_PREFIXES)
        if not ip_text:
            await self._reply(event, "用法：IP查询 8.8.8.8")
            return

        try:
            ipaddress.ip_address(ip_text)
        except ValueError:
            await self._reply(event, "请输入合法的 IP 地址，例如：IP查询 8.8.8.8")
            return

        result = await self.ip_api.query_ip(ip_text)
        if result.startswith("Error:"):
            logger.warning(f"IP 查询失败: {result}")
            await self._reply(event, "查询失败：IP 接口暂时不可用，请稍后再试")
            return

        if len(result) > 1500:
            result = result[:1500] + "..."
        await self._reply(event, f"🌐 IP 查询：{ip_text}\n{result}")

    @filter_registry.group_server(prefixes=ALPHABET_PREFIXES)
    @filter_registry.private_server(prefixes=ALPHABET_PREFIXES)
    async def cmd_alphabet_image(self, event):
        """字母拼图 —— 例：字母拼图 hello"""
        raw_message = event.message.plain_text.strip()
        letters = self._strip_prefix(raw_message, ALPHABET_PREFIXES)
        if not letters:
            await self._reply(event, "用法：字母拼图 hello")
            return
        if len(letters) > MAX_ALPHABET_LENGTH:
            await self._reply(event, f"输入过长，最多 {MAX_ALPHABET_LENGTH} 个字符")
            return
        if not re.fullmatch(r"[A-Za-z ]+", letters):
            await self._reply(event, "只支持英文字母和空格，例如：字母拼图 hello")
            return

        try:
            image_path = await self.run_in_executor(self._render_alphabet_image, letters)
            await self._reply_image(event, f"字母拼图：{letters}", image_path)
        except Exception as e:
            logger.error(f"字母拼图失败: {e}", exc_info=True)
            await self._reply(event, f"生成图片失败：{e}")

    def _render_alphabet_image(self, letters: str) -> str:
        """合成字母图片并保存到临时目录，返回文件路径"""
        image = zimu.combine_images(letters)
        filename = f"alphabet_{int(datetime.datetime.now().timestamp() * 1000)}.png"
        image_path = os.path.join(temp_dir, filename)
        image.save(image_path)
        return image_path

    @staticmethod
    def _strip_prefix(text: str, prefixes: list) -> str:
        """去掉指令前缀，返回后续参数"""
        for prefix in prefixes:
            if text.startswith(prefix):
                return text[len(prefix):].strip()
        return ""

    async def _reply(self, event, message: str):
        """统一回复文本消息（自动区分群聊/私聊）"""
        group_id = getattr(event, 'group_id', None)
        if group_id:
            await self.api.post_group_message(group_id=group_id, message=message)
        else:
            await self.api.post_private_message(user_id=event.user_id, message=message)

    async def _reply_image(self, event, message: str, image_path: str):
        """统一回复图文消息（自动区分群聊/私聊）"""
        group_id = getattr(event, 'group_id', None)
        if group_id:
            await self.api.post_group_message(
                group_id=group_id, message=message, image_path=str(image_path)
            )
        else:
            await self.api.post_private_message(
                user_id=event.user_id, message=message, image_path=str(image_path)
            )

    async def _process_keywords(self, event, raw_message: str):
        """处理用户关键词"""
        # 已由独立指令路由处理的消息，不再走关键词逻辑，避免重复回复
        if any(raw_message.startswith(prefix) for prefix in self.command_prefixes):
            return

        # 帮助
        if any(keyword in raw_message for keyword in self.help_keywords):
            await self._reply(event, helptxt)
