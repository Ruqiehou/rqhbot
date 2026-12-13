"""
RqhBot SDK —— 适配器模块

封装 OneBot 11 实现端的注册表与连接参数解析（通用 onebot / NapCat / SnowLuma
等），与具体配置存储解耦。
"""

from __future__ import annotations

from .backends import (
    BACKENDS,
    DEFAULT_BACKEND,
    GENERIC_BACKEND,
    BackendSpec,
    get_backend,
)
from .resolver import AdapterResolver, ConfigLike

__all__: list[str] = [
    "BackendSpec",
    "BACKENDS",
    "DEFAULT_BACKEND",
    "GENERIC_BACKEND",
    "get_backend",
    "AdapterResolver",
    "ConfigLike",
]
