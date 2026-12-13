"""
配置模块
YAML 配置管理、环境变量加载与日志系统，全部采用强类型声明
"""

from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path
from typing import Any, Dict, Optional, TypeAlias

import yaml
from dotenv import load_dotenv

from sdk.adapter import BACKENDS, AdapterResolver

# 日志器
logger = logging.getLogger(__name__)

# 加载环境变量（项目根目录 .env：sdk/config/config.py → 上三级）
_env_path: Path = Path(__file__).parent.parent.parent / ".env"
load_dotenv(_env_path)

# ---- 类型别名 ----
YamlConfig: TypeAlias = Dict[str, Any]

# ---- 旧版配置键 → 统一键名 ----
LEGACY_KEY_ALIASES: Dict[str, str] = {
    "ws_url": "ws_uri",
    "access_token": "ws_token",
}


class ConfigError(RuntimeError):
    """配置读写错误

    在「配置无法安全序列化」或「加载失败后拒绝写入」时抛出，
    避免把配置文件静默清空成 ``{}``。
    """


class ConfigManager:
    """YAML 配置管理器"""

    def __init__(self, config_path: str = "config.yaml") -> None:
        """初始化配置管理器

        Args:
            config_path: 配置文件路径
        """
        _raw: Path = Path(config_path)
        if not _raw.is_absolute():
            # 相对路径解析到项目根目录
            _raw = Path(__file__).parent.parent.parent / _raw
        self.config_path: Path = _raw
        self.config: YamlConfig = {}
        self._load_failed: bool = False
        self._load_config()

    def _load_config(self) -> None:
        """加载配置文件

        读取失败（YAML 语法错误、``safe_load`` 不认识的 ``!!python/...`` 标签等）
        时不会静默当成空配置：记录错误并置位 ``_load_failed``，让后续
        ``save()`` 拒绝写入，避免用 ``{}`` 覆盖磁盘上仍然有效的文件。
        """
        self._load_failed = False

        if not self.config_path.exists():
            self.config = {}
            return

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                loaded: Any = yaml.safe_load(f)
        except Exception as e:
            self.config = {}
            self._load_failed = True
            logger.error(
                "[配置] 加载失败: %s：%s；已拒绝后续写入以避免覆盖该文件",
                self.config_path,
                e,
            )
            return

        if loaded is None:
            # 空文件视为空配置（可安全写入）
            self.config = {}
        elif isinstance(loaded, dict):
            self.config = loaded
        else:
            self.config = {}
            self._load_failed = True
            logger.error(
                "[配置] 加载失败: %s 顶层不是映射（实际为 %s）；已拒绝后续写入以避免覆盖该文件",
                self.config_path,
                type(loaded).__name__,
            )
            return

        self._migrate_legacy_keys()

    def _migrate_legacy_keys(self) -> None:
        """把旧版后端配置键就地迁移为统一键名（仅在内存中改写）

        - 各后端配置段：``ws_url`` → ``ws_uri``、``access_token`` → ``ws_token``
        - 各后端多实例列表：同样的两份键名

        迁移不会立即落盘，下一次 ``save()`` 时写入统一键名。
        """
        renamed: list[str] = []
        for spec in BACKENDS.values():
            section: Any = self.config.get(spec.config_section)
            if not isinstance(section, dict):
                continue
            renamed.extend(
                self._rename_keys(section, spec.config_section)
            )
            for index, instance in enumerate(section.get("instances") or []):
                if isinstance(instance, dict):
                    renamed.extend(
                        self._rename_keys(
                            instance,
                            f"{spec.config_section}.instances[{index}]",
                        )
                    )
        if renamed:
            logger.info(
                "[配置] 已迁移旧配置键为统一键名（保存后生效）: %s",
                ", ".join(renamed),
            )

    @staticmethod
    def _rename_keys(target: Dict[str, Any], path: str) -> list[str]:
        """把 ``target`` 内的旧键名替换为统一键名，返回迁移记录"""
        renamed: list[str] = []
        for old_key, new_key in LEGACY_KEY_ALIASES.items():
            if old_key in target:
                if new_key not in target:
                    target[new_key] = target[old_key]
                    renamed.append(f"{path}.{old_key} → {new_key}")
                del target[old_key]
        return renamed

    def _save_config(self) -> None:
        """保存配置文件（原子写入）

        用与 ``_load_config`` 对称的 ``yaml.safe_dump`` 序列化：无法安全表示的值
        会立即报错，而不是写成 ``safe_load`` 读不回来的 ``!!python/...`` 标签。
        先写同目录临时文件再 ``os.replace``，因此任何一步失败都不会截断现有配置。

        Raises:
            ConfigError: 加载曾失败（拒绝用空配置覆盖磁盘文件）或序列化失败。
        """
        if self._load_failed:
            raise ConfigError(
                f"[配置] {self.config_path} 加载失败，已拒绝写入以避免覆盖原文件；"
                "请修复该文件的 YAML 内容后调用 reload()"
            )

        try:
            text: str = yaml.safe_dump(
                self.config,
                default_flow_style=False,
                allow_unicode=True,
                sort_keys=False,
            )
        except yaml.YAMLError as e:
            message = f"[配置] 无法安全序列化为 YAML（存在不可表示的值）: {e}"
            logger.error(message)
            raise ConfigError(message) from e

        tmp_path: Path = self.config_path.with_name(self.config_path.name + ".tmp")
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.config_path)
        except Exception as e:
            logger.error("[配置] 保存失败: %s", e)
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise

    # ---- 通用读写 ----

    def get(self, key: str, default: Any = None) -> Any:
        """获取配置值（支持点号分隔路径）

        Args:
            key: 配置键，如 'onebot.ws_uri'
            default: 默认值

        Returns:
            配置值
        """
        keys: list[str] = key.split(".")
        value: Any = self.config

        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
            else:
                return default

        return value if value is not None else default

    def set(self, key: str, value: Any) -> None:
        """设置配置值（支持点号分隔路径）

        路径中间若已存在的值不是映射（手写配置里常见的 ``onebot:``，即 null，
        或 ``onebot: "ws://x"`` 这类标量），会用新的空映射替换它并记录警告，
        保证写入行为可预测，而不是抛出裸 ``TypeError``。

        Args:
            key: 配置键
            value: 配置值
        """
        keys: list[str] = key.split(".")
        current: Dict[str, Any] = self.config

        for index, k in enumerate(keys[:-1]):
            child: Any = current.get(k)
            if not isinstance(child, dict):
                if child is not None:
                    logger.warning(
                        "[配置] %s 不是映射（实际为 %s），已替换为空映射以写入 %s",
                        ".".join(keys[: index + 1]),
                        type(child).__name__,
                        key,
                    )
                child = {}
                current[k] = child
            current = child

        current[keys[-1]] = value

    def save(self) -> None:
        """保存配置到文件"""
        self._save_config()

    def reload(self) -> None:
        """重新加载配置"""
        self._load_config()

    def show(self) -> None:
        """显示当前配置"""
        config_str = yaml.dump(
            self.config,
            default_flow_style=False,
            allow_unicode=True,
            sort_keys=False,
        )
        logger.info("当前配置:\n%s", config_str)

    # ==================== 适配器后端配置 ====================

    @property
    def adapter(self) -> AdapterResolver:
        """适配器解析器（按顶层 ``adapter`` 字段解析连接参数）"""
        return AdapterResolver(self)

    def get_backend_name(self) -> str:
        """获取当前适配器后端名称（顶层 ``adapter`` 字段，缺省为默认后端）"""
        return self.adapter.name

    def set_backend(self, name: str) -> None:
        """设置适配器后端（写入顶层 ``adapter`` 字段并保存）

        Args:
            name: 后端名称，如 "napcat" / "snowluma"

        Raises:
            ValueError: 名称不在已注册后端中。
        """
        self.adapter.set_backend(name)
        self._save_config()

    def get_ws_uri(self) -> str:
        """按当前后端读取 WebSocket 地址，缺省回落到该后端默认值

        对于支持多实例配置的后端（如 snowluma），从 active 索引读取当前实例。
        """
        return self.adapter.ws_uri()

    def get_ws_token(self) -> str:
        """按当前后端读取访问令牌，缺省为空串

        对于支持多实例配置的后端（如 snowluma），从 active 索引读取当前实例。
        """
        return self.adapter.ws_token()

    def get_bot_uin(self) -> str:
        """按当前后端读取机器人 QQ 号，缺省为空串"""
        return self.adapter.bot_uin()

    def get_root(self) -> str:
        """按当前后端读取管理员 QQ 号，缺省为空串"""
        return self.adapter.root()

    def get_webui_uri(self) -> str:
        """按当前后端读取 WebUI 地址，缺省为空串"""
        return self.adapter.webui_uri()

    def get_webui_token(self) -> str:
        """按当前后端读取 WebUI 令牌，缺省为空串"""
        return self.adapter.webui_token()

    def get_instances(self) -> list[dict]:
        """获取当前后端的多实例配置列表"""
        return self.adapter.instances()

    def get_active_instance_index(self) -> int:
        """获取当前激活的实例索引"""
        return self.adapter.active_index()

    def set_active_instance(self, index: int) -> None:
        """设置当前激活的实例索引并保存"""
        self.adapter.set_active(index)
        self._save_config()

    # ---- 向后兼容：早期版本仅 SnowLuma 支持多实例，方法名带前缀 ----

    def get_snowluma_instances(self) -> list[dict]:
        """（兼容别名）获取当前后端的多实例配置列表，请改用 get_instances()"""
        return self.get_instances()

    def get_active_snowluma_index(self) -> int:
        """（兼容别名）获取当前激活的实例索引，请改用 get_active_instance_index()"""
        return self.get_active_instance_index()

    def set_active_snowluma(self, index: int) -> None:
        """（兼容别名）设置当前激活的实例索引，请改用 set_active_instance()"""
        self.set_active_instance(index)

    # ==================== API 超时配置 ====================

    @staticmethod
    def _coerce_timeout(raw: Any) -> Optional[float]:
        """把配置值转为正数超时秒数，非法值返回 None

        支持 int/float 及数字字符串；非正数或无法转换的值会记警告并忽略。
        """
        if raw is None:
            return None
        try:
            value: float = float(raw)
        except (TypeError, ValueError):
            logger.warning("[配置] API 超时值 %r 不是数字，已忽略", raw)
            return None
        if value <= 0:
            logger.warning("[配置] API 超时值 %r 非正数，已忽略", raw)
            return None
        return value

    def get_api_timeout(self, action: str, default: float = 30.0) -> float:
        """按 API action 读取调用超时（秒）

        配置结构::

            settings:
              api_timeout:
                default: 30          # 全局缺省超时
                get_group_list: 60   # 按 action 覆盖

        取值优先级：``settings.api_timeout.<action>`` > ``settings.api_timeout.default``
        > ``default`` 参数。

        Args:
            action: API 动作名称，如 'get_group_list'
            default: 未配置时的缺省秒数

        Returns:
            超时秒数
        """
        base: Any = self.get("settings.api_timeout", {})
        raw: Any = None
        if isinstance(base, dict):
            raw = base.get(action, base.get("default"))

        value: Optional[float] = self._coerce_timeout(raw)
        return value if value is not None else default

    # ==================== 后端连接配置（按当前 adapter 写入对应配置段） ====================

    def set_bot_uin(self, bot_uin: str) -> None:
        """设置机器人 QQ 号（写入当前后端的配置段）"""
        self.adapter.set_bot_uin(bot_uin)
        self._save_config()

    def set_root(self, root: str) -> None:
        """设置管理员 QQ 号（写入当前后端的配置段）"""
        self.adapter.set_root(root)
        self._save_config()

    def set_ws_uri(self, ws_uri: str) -> None:
        """设置 WebSocket 地址（写入当前后端的配置段）"""
        self.adapter.set_ws_uri(ws_uri)
        self._save_config()

    def set_ws_token(self, ws_token: str) -> None:
        """设置 WebSocket Token（写入当前后端的配置段）"""
        self.adapter.set_ws_token(ws_token)
        self._save_config()

    def set_webui_uri(self, webui_uri: str) -> None:
        """设置 WebUI 地址（写入当前后端的配置段）

        Raises:
            ValueError: 当前后端不支持 WebUI。
        """
        self.adapter.set_webui_uri(webui_uri)
        self._save_config()

    def set_webui_token(self, webui_token: str) -> None:
        """设置 WebUI Token（写入当前后端的配置段）

        Raises:
            ValueError: 当前后端不支持 WebUI。
        """
        self.adapter.set_webui_token(webui_token)
        self._save_config()

    # ==================== Bot 配置 ====================

    def set_load_plugins(self, load_plugins: bool) -> None:
        """设置是否加载插件"""
        self.set("bot.load_plugins", load_plugins)
        self._save_config()

    def set_plugin_dir(self, plugin_dir: str) -> None:
        """设置插件目录"""
        self.set("bot.plugin_dir", plugin_dir)
        self._save_config()

    # ==================== 日志配置 ====================

    def set_log_level(self, level: str) -> None:
        """设置日志级别"""
        self.set("logging.level", level)
        self._save_config()

    def set_log_dir(self, log_dir: str) -> None:
        """设置日志目录"""
        self.set("logging.log_dir", log_dir)
        self._save_config()

    # ==================== 其他 ====================

    def set_debug(self, debug: bool) -> None:
        """设置调试模式"""
        self.set("settings.debug", debug)
        self._save_config()


# 全局配置实例
config_manager: ConfigManager = ConfigManager()


# ==================== 环境变量配置类 ====================

def _env_first(name: str, *legacy: str, default: str = "") -> str:
    """读取环境变量，未设置时依次回退到旧变量名，最后回落到 ``default``"""
    for key in (name, *legacy):
        value: Optional[str] = os.getenv(key)
        if value:
            return value
    return default


class Config:
    """环境变量配置类（与后端无关，统一使用 ONEBOT_* 变量名）

    环境变量只在类定义时读取一次，提升性能。
    支持通过 reload_env() 热更新配置。

    连接类变量的旧名 ``NAPCAT_WS_URL`` / ``NAPCAT_ACCESS_TOKEN`` 仍作为回退读取，
    以便从仅支持 NapCat 的旧版本平滑升级。
    """

    # 适配器连接配置（未设置时回落到所选后端的默认地址）
    ONEBOT_WS_URL: str = _env_first("ONEBOT_WS_URL", "NAPCAT_WS_URL")
    ONEBOT_ACCESS_TOKEN: str = _env_first("ONEBOT_ACCESS_TOKEN", "NAPCAT_ACCESS_TOKEN")

    # 兼容旧名（只读镜像，值始终等于对应的 ONEBOT_* 变量）
    NAPCAT_WS_URL: str = ONEBOT_WS_URL
    NAPCAT_ACCESS_TOKEN: str = ONEBOT_ACCESS_TOKEN

    # 日志配置
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    LOG_FORMAT: str = (
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )
    LOG_DIR: str = os.getenv("LOG_DIR", "logs")

    # 机器人配置
    BOT_DEBUG: bool = os.getenv("BOT_DEBUG", "false").lower() == "true"

    @classmethod
    def reload_env(cls, env_file: Optional[str] = None) -> None:
        """重新加载环境变量（热更新用）

        Args:
            env_file: 环境变量文件路径，默认项目根目录 .env
        """
        if env_file:
            load_dotenv(env_file, override=True)
        else:
            load_dotenv(Path(__file__).parent.parent.parent / ".env", override=True)
        # 更新类属性
        cls.ONEBOT_WS_URL = _env_first(
            "ONEBOT_WS_URL", "NAPCAT_WS_URL", default=cls.ONEBOT_WS_URL
        )
        cls.ONEBOT_ACCESS_TOKEN = _env_first(
            "ONEBOT_ACCESS_TOKEN", "NAPCAT_ACCESS_TOKEN", default=cls.ONEBOT_ACCESS_TOKEN
        )
        # 旧名镜像保持同步，避免历史代码读到过期值
        cls.NAPCAT_WS_URL = cls.ONEBOT_WS_URL
        cls.NAPCAT_ACCESS_TOKEN = cls.ONEBOT_ACCESS_TOKEN
        cls.LOG_LEVEL = os.getenv("LOG_LEVEL", cls.LOG_LEVEL)
        cls.LOG_DIR = os.getenv("LOG_DIR", cls.LOG_DIR)
        cls.BOT_DEBUG = os.getenv("BOT_DEBUG", str(cls.BOT_DEBUG)).lower() == "true"

    @classmethod
    def get(cls, key: str, default: str = "") -> str:
        """获取配置值

        Args:
            key: 配置键名
            default: 默认值

        Returns:
            配置值
        """
        return os.getenv(key, default)

    @classmethod
    def get_bool(cls, key: str, default: bool = False) -> bool:
        """获取布尔配置值

        Args:
            key: 配置键名
            default: 默认值

        Returns:
            布尔配置值
        """
        raw: str = os.getenv(key, str(default)).lower()
        return raw in ("true", "1", "yes", "y")


# ==================== 日志系统 ====================

_logging_setup_done: bool = False


def setup_logging(
    log_level: Optional[str] = None,
    log_dir: Optional[str] = None,
    log_file: Optional[str] = None,
    backup_count: int = 30,
    force: bool = False,
) -> None:
    """设置日志系统（按日期轮转，保留最近30天，幂等调用）

    取值优先级：显式参数 > ``config.yaml`` 的 ``logging.*`` > 环境变量
    ``LOG_LEVEL`` / ``LOG_DIR`` > 内置默认值。

    Args:
        log_level: 日志级别，缺省读 config.yaml 的 logging.level
        log_dir: 日志目录，缺省读 config.yaml 的 logging.log_dir
        log_file: 日志文件名，缺省读 config.yaml 的 logging.log_file
        backup_count: 保留的日志文件数量，默认30
        force: 为 True 时关闭并重建已有处理器（用于运行时切换日志级别）
    """
    global _logging_setup_done
    if _logging_setup_done and not force:
        return

    root: logging.Logger = logging.getLogger()

    # force 重建前先关闭旧处理器，避免文件句柄泄漏（Windows 下尤其明显）
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    _logging_setup_done = True

    level: str = log_level or config_manager.get("logging.level") or Config.LOG_LEVEL
    directory: str = (
        log_dir or config_manager.get("logging.log_dir") or Config.LOG_DIR
    )
    filename: str = (
        log_file or config_manager.get("logging.log_file") or "bot.log"
    )

    # 创建日志目录
    log_path: Path = Path(directory)
    log_path.mkdir(parents=True, exist_ok=True)

    log_file_path: Path = log_path / filename

    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    # 文件处理器（按日期轮转）
    fh: logging.handlers.TimedRotatingFileHandler = (
        logging.handlers.TimedRotatingFileHandler(
            str(log_file_path),
            when="midnight",
            interval=1,
            backupCount=backup_count,
            encoding="utf-8",
        )
    )
    fh.suffix = "%Y-%m-%d"
    fh.setLevel(getattr(logging, level.upper(), logging.INFO))
    fh.setFormatter(logging.Formatter(Config.LOG_FORMAT))
    root.addHandler(fh)

    # 控制台处理器
    ch: logging.StreamHandler = logging.StreamHandler()
    ch.setLevel(getattr(logging, level.upper(), logging.INFO))
    ch.setFormatter(logging.Formatter(Config.LOG_FORMAT))
    root.addHandler(ch)

    # 抑制第三方库日志
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """获取日志器

    Args:
        name: 日志器名称

    Returns:
        logging.Logger 实例
    """
    return logging.getLogger(name)
