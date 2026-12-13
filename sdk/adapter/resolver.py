"""
适配器解析器

把「顶层 adapter 字段 → WebSocket 地址 / 令牌 / 账号信息 / 多实例选择」的解析
逻辑从 ``ConfigManager`` 中抽离出来，配置层只负责读写 YAML。

统一键名：所有后端统一使用 ``ws_uri`` / ``ws_token``；旧版 NapCat 配置段的
``ws_url`` / ``access_token`` 仍可读取（见 ``WS_URI_KEYS`` / ``WS_TOKEN_KEYS``），
读取顺序为「激活实例 → 当前后端配置段 → 通用 onebot 配置段」。
"""

from __future__ import annotations

from typing import Any, Protocol, Sequence

from .backends import BACKENDS, DEFAULT_BACKEND, GENERIC_BACKEND, BackendSpec, get_backend

# 统一键名（首位为规范键名，其后为兼容旧版的回退键名）
WS_URI_KEYS: tuple[str, ...] = ("ws_uri", "ws_url")
WS_TOKEN_KEYS: tuple[str, ...] = ("ws_token", "access_token")
BOT_UIN_KEYS: tuple[str, ...] = ("bot_uin",)
ROOT_KEYS: tuple[str, ...] = ("root", "admin")
WEBUI_URI_KEYS: tuple[str, ...] = ("webui_uri",)
WEBUI_TOKEN_KEYS: tuple[str, ...] = ("webui_token",)


class ConfigLike(Protocol):
    """解析器所需的最小配置接口"""

    def get(self, key: str, default: Any = None) -> Any:
        """读取配置值（支持点号路径）"""
        ...

    def set(self, key: str, value: Any) -> None:
        """写入配置值（支持点号路径）"""
        ...


class AdapterResolver:
    """按 ``adapter`` 字段解析当前适配器的连接参数"""

    def __init__(self, config: ConfigLike) -> None:
        self._config: ConfigLike = config

    # ==================== 后端选择 ====================

    @property
    def backend(self) -> BackendSpec:
        """当前适配器后端描述（显式 ``adapter`` 缺失时按已有配置段推断）"""
        raw: Any = self._config.get("adapter")
        if isinstance(raw, str) and raw.strip():
            return get_backend(raw)
        return self._infer_backend()

    @property
    def name(self) -> str:
        """当前适配器后端名称"""
        return self.backend.name

    @property
    def available(self) -> tuple[str, ...]:
        """所有可用后端名称"""
        return tuple(BACKENDS)

    def set_backend(self, name: str) -> None:
        """切换适配器后端（仅写入配置，持久化由调用方决定）"""
        self._config.set("adapter", get_backend(name).name)

    def _infer_backend(self) -> BackendSpec:
        """未配置 ``adapter`` 时，按已存在的配置段推断后端

        依次尝试：唯一非空的专属配置段 → 通用 ``onebot`` 段 → ``DEFAULT_BACKEND``。
        """
        sections: list[BackendSpec] = []
        for spec in BACKENDS.values():
            if spec.name == GENERIC_BACKEND:
                continue
            section: Any = self._config.get(spec.config_section)
            if isinstance(section, dict) and section:
                sections.append(spec)
        if len(sections) == 1:
            return sections[0]
        # 无配置段或存在多个并存（无法判定）时退回默认后端，而不是随机挑一个
        return get_backend(DEFAULT_BACKEND)

    # ==================== 连接参数 ====================

    def ws_uri(self) -> str:
        """读取 WebSocket 地址，缺省回落到该后端默认值"""
        return self._lookup(WS_URI_KEYS) or self.backend.default_ws_uri

    def ws_token(self) -> str:
        """读取访问令牌，缺省为空串"""
        return self._lookup(WS_TOKEN_KEYS) or ""

    def bot_uin(self) -> str:
        """读取机器人 QQ 号，缺省为空串"""
        return self._lookup(BOT_UIN_KEYS) or ""

    def root(self) -> str:
        """读取管理员 QQ 号，缺省为空串"""
        return self._lookup(ROOT_KEYS) or ""

    def webui_uri(self) -> str:
        """读取 WebUI 地址，缺省为空串（后端不支持 WebUI 时同样为空串）"""
        if not self.backend.supports_webui:
            return ""
        return self._lookup(WEBUI_URI_KEYS) or ""

    def webui_token(self) -> str:
        """读取 WebUI 令牌，缺省为空串"""
        if not self.backend.supports_webui:
            return ""
        return self._lookup(WEBUI_TOKEN_KEYS) or ""

    def set_ws_uri(self, value: str) -> None:
        """写入 WebSocket 地址（仅写入配置）"""
        self._store("ws_uri", value)

    def set_ws_token(self, value: str) -> None:
        """写入访问令牌（仅写入配置）"""
        self._store("ws_token", value)

    def set_bot_uin(self, value: str) -> None:
        """写入机器人 QQ 号（仅写入配置）"""
        self._store("bot_uin", value)

    def set_root(self, value: str) -> None:
        """写入管理员 QQ 号（仅写入配置）"""
        self._store("root", value)

    def set_webui_uri(self, value: str) -> None:
        """写入 WebUI 地址（仅写入配置）

        Raises:
            ValueError: 当前后端不支持 WebUI。
        """
        self._require_webui()
        self._store("webui_uri", value)

    def set_webui_token(self, value: str) -> None:
        """写入 WebUI 令牌（仅写入配置）

        Raises:
            ValueError: 当前后端不支持 WebUI。
        """
        self._require_webui()
        self._store("webui_token", value)

    # ==================== 多实例 ====================

    def instances(self) -> list[dict[str, Any]]:
        """获取当前后端的多实例配置列表（不支持多实例的后端返回空列表）"""
        raw: Any = self._config.get(f"{self.backend.config_section}.instances", [])
        return raw if isinstance(raw, list) else []

    def active_index(self) -> int:
        """获取当前激活的实例索引"""
        raw: Any = self._config.get(f"{self.backend.config_section}.active", 0)
        return raw if isinstance(raw, int) else 0

    def set_active(self, index: int) -> None:
        """切换当前实例（仅写入配置）

        Raises:
            ValueError: 索引超出范围。
        """
        instances: list[dict[str, Any]] = self.instances()
        if not 0 <= index < len(instances):
            raise ValueError(f"实例索引 {index} 超出范围 (0-{len(instances) - 1})")
        self._config.set(f"{self.backend.config_section}.active", index)

    def select_instance(self) -> int:
        """CLI 交互式选择当前后端的实例（仅多实例时调用）

        Returns:
            最终激活的实例索引
        """
        instances: list[dict[str, Any]] = self.instances()
        active: int = self.active_index()
        print(f"\n=== {self.backend.display_name} 实例选择 ===")
        for i, inst in enumerate(instances):
            name = inst.get("name", f"实例 {i + 1}")
            ws_uri = inst.get("ws_uri") or inst.get("ws_url") or "未知"
            marker = " [当前]" if i == active else ""
            print(f"  {i + 1}. {name} ({ws_uri}){marker}")
        print("  0. 直接启动（使用当前实例）")
        print()

        while True:
            try:
                choice = input(f"请选择实例 [0-{len(instances)}，默认 0]: ").strip()
                if not choice or choice == "0":
                    name = instances[active].get("name", f"实例 {active + 1}")
                    print(f"使用当前实例: {name}")
                    return active
                index = int(choice) - 1
                if 0 <= index < len(instances):
                    self.set_active(index)
                    save = getattr(self._config, "save", None)
                    if callable(save):
                        save()
                    print(f"已选择: {instances[index].get('name', f'实例 {index + 1}')}")
                    return index
                print(f"请输入 0-{len(instances)} 范围内的数字")
            except ValueError:
                print("请输入有效数字")
            except (EOFError, KeyboardInterrupt):
                print("\n已取消")
                return active

    # ==================== 内部 ====================

    def _sections(self) -> tuple[str, ...]:
        """查找顺序中的配置段：当前后端段 → 通用 onebot 段（同段时去重）"""
        section: str = self.backend.config_section
        if section == GENERIC_BACKEND:
            return (section,)
        return (section, GENERIC_BACKEND)

    def _lookup(self, keys: Sequence[str]) -> Any:
        """按「激活实例 → 当前后端段 → 通用 onebot 段」顺序查找配置值"""
        instance: dict[str, Any] | None = self._active_instance()
        if instance is not None:
            for key in keys:
                value: Any = instance.get(key)
                if value not in (None, ""):
                    return value

        for section in self._sections():
            for key in keys:
                value = self._config.get(f"{section}.{key}")
                if value not in (None, ""):
                    return value
        return None

    def _store(self, key: str, value: Any) -> None:
        """写入配置：多实例后端的激活实例优先，否则写入当前后端配置段"""
        instances: list[dict[str, Any]] = self.instances()
        active: int = self.active_index()
        if (
            self.backend.multi_instance
            and 0 <= active < len(instances)
            and isinstance(instances[active], dict)
        ):
            instances[active][key] = value
            # 显式回写，兼容 get() 返回拷贝的实现
            self._config.set(f"{self.backend.config_section}.instances", instances)
            return
        self._config.set(f"{self.backend.config_section}.{key}", value)

    def _require_webui(self) -> None:
        """校验当前后端支持 WebUI

        Raises:
            ValueError: 当前后端不支持 WebUI。
        """
        if not self.backend.supports_webui:
            raise ValueError(
                f"后端 {self.backend.display_name} 不支持 WebUI 配置"
            )

    def _active_instance(self) -> dict[str, Any] | None:
        """返回当前后端的激活实例配置（无多实例配置时为 None）"""
        instances: list[dict[str, Any]] = self.instances()
        active: int = self.active_index()
        if 0 <= active < len(instances):
            instance: Any = instances[active]
            if isinstance(instance, dict):
                return instance
        return None
