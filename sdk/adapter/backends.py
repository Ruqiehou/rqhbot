"""
OneBot 后端注册表

所有 OneBot 11 实现端（NapCat / SnowLuma / 任意自建服务）都通过正向 WebSocket
暴露同一套接口，差异只在默认端口、是否支持多实例以及是否附带 WebUI。
此处登记各后端的元信息（含配置段名），供配置解析与启动流程按顶层 ``adapter``
字段自选后端；上层代码不再硬编码任何具体后端名。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BackendSpec:
    """OneBot 后端描述

    Attributes:
        name: 后端标识（写入配置 ``adapter`` 字段，不区分大小写）。
        display_name: 日志与交互提示中展示的名称。
        config_section: 该后端在 ``config.yaml`` 中的配置段名。
        default_ws_uri: 配置段缺省时使用的 WebSocket 地址。
        auto_start_capable: 是否可由框架自动拉起后端进程。
        multi_instance: 是否支持 ``instances`` 多实例配置。
        supports_webui: 是否带有可选的 WebUI（``webui_uri`` / ``webui_token``）。
    """

    name: str
    display_name: str
    config_section: str
    default_ws_uri: str
    auto_start_capable: bool = False
    multi_instance: bool = False
    supports_webui: bool = False


# 通用后端：任何只暴露 OneBot 11 正向 WebSocket 的实现都可通过 ``adapter: onebot`` 接入
GENERIC_BACKEND: str = "onebot"

BACKENDS: dict[str, BackendSpec] = {
    GENERIC_BACKEND: BackendSpec(
        name=GENERIC_BACKEND,
        display_name="OneBot",
        config_section="onebot",
        default_ws_uri="ws://localhost:3000",
    ),
    "napcat": BackendSpec(
        name="napcat",
        display_name="NapCat",
        config_section="napcat",
        default_ws_uri="ws://localhost:3002",
        auto_start_capable=True,
        supports_webui=True,
    ),
    "snowluma": BackendSpec(
        name="snowluma",
        display_name="SnowLuma",
        config_section="snowluma",
        default_ws_uri="ws://localhost:3001",
        multi_instance=True,
        supports_webui=True,
    ),
}

# 未显式配置 ``adapter`` 且无法从配置段推断时使用的后端
DEFAULT_BACKEND: str = GENERIC_BACKEND


def get_backend(name: str | None = None) -> BackendSpec:
    """按名称获取后端描述，缺省返回默认后端。

    Args:
        name: 后端名称（不区分大小写），None/空串时返回默认后端。

    Returns:
        对应的 ``BackendSpec``。

    Raises:
        ValueError: 名称不在 ``BACKENDS`` 中。
    """
    key: str = (name or DEFAULT_BACKEND).strip().lower()
    spec: BackendSpec | None = BACKENDS.get(key)
    if spec is None:
        raise ValueError(
            f"未知的适配器后端: {name!r}，可选值: {', '.join(BACKENDS)}"
        )
    return spec
