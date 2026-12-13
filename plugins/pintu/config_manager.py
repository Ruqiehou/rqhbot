import json
import logging
from pathlib import Path
from typing import Dict, List, Tuple

from sdk.config import config_manager as global_config

logger = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).with_name("config.json")
# 不再硬编码管理员 QQ：首个管理员由 config.yaml 配置的管理员(root) 引导
DEFAULT_CONFIG = {
    "admins": [],
    "scores": {}  # {user_id: total_score}
}


def default_admins() -> List[str]:
    """引导用管理员：取 config.yaml 里的管理员 QQ（root）"""
    try:
        root = str(global_config.get_root() or "").strip()
    except Exception:
        return []
    return [root] if root else []

_config = None


def load_config():
    if not CONFIG_PATH.exists():
        save_config(DEFAULT_CONFIG.copy())
        return DEFAULT_CONFIG.copy()

    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as file:
            config = json.load(file)
    except Exception:
        config = DEFAULT_CONFIG.copy()

    if "admins" not in config or not isinstance(config["admins"], list):
        config["admins"] = DEFAULT_CONFIG["admins"].copy()
        save_config(config)

    if "scores" not in config or not isinstance(config["scores"], dict):
        config["scores"] = {}
        save_config(config)

    config["admins"] = [str(user_id) for user_id in config.get("admins", [])]

    if not config["admins"]:
        # 空列表会让插件永远引导不出第一个管理员（开拼图/加管都要求已是管理员），
        # 因此用 config.yaml 的管理员(root) 兜底，而不是在代码里写死账号
        fallback = [str(user_id) for user_id in default_admins()]
        if fallback:
            config["admins"] = fallback
            save_config(config)
        else:
            logger.warning(
                "pintu 未配置管理员：请在 config.yaml 设置管理员 QQ（root），"
                "或在 plugins/pintu/config.json 的 admins 中填写"
            )

    group_admins = config.get("group_admins")
    if not isinstance(group_admins, dict):
        group_admins = {}
    config["group_admins"] = {
        str(group_id): [str(user_id) for user_id in members]
        for group_id, members in group_admins.items()
        if isinstance(members, list)
    }
    return config


def save_config(config):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CONFIG_PATH.open("w", encoding="utf-8") as file:
        json.dump(config, file, ensure_ascii=False, indent=4)


def get_config():
    global _config
    if _config is None:
        _config = load_config()
    return _config


def get_admins(group_id=None):
    """返回管理员列表；给定群号时返回 全局管理员 + 该群管理员"""
    config = get_config()
    global_admins = list(config.get("admins", []))
    if group_id is None:
        return global_admins
    group_admins = config.get("group_admins", {}).get(str(group_id), [])
    merged = list(global_admins)
    for user_id in group_admins:
        if user_id not in merged:
            merged.append(user_id)
    return merged


def is_puzzle_admin(user_id, group_id=None):
    uid = str(user_id)
    config = get_config()
    if uid in [str(admin) for admin in config.get("admins", [])]:
        return True
    if group_id is None:
        return False
    return uid in [str(admin) for admin in config.get("group_admins", {}).get(str(group_id), [])]


def add_admin(user_id, group_id=None):
    """添加管理员：给定群号时只对该群生效（不影响其他群）"""
    config = get_config()
    uid = str(user_id)
    if group_id is None:
        if uid in config["admins"]:
            return False
        config["admins"].append(uid)
    else:
        group_admins = config.setdefault("group_admins", {})
        members = group_admins.setdefault(str(group_id), [])
        if uid in members:
            return False
        members.append(uid)
    save_config(config)
    return True


def remove_admin(user_id, group_id=None):
    config = get_config()
    uid = str(user_id)
    if group_id is None:
        if uid not in config["admins"]:
            return False
        config["admins"].remove(uid)
    else:
        group_admins = config.get("group_admins", {})
        members = group_admins.get(str(group_id), [])
        if uid not in members:
            return False
        members.remove(uid)
        if not members:
            group_admins.pop(str(group_id), None)
    save_config(config)
    return True


# ========== 累计得分管理 ==========

def get_total_score(user_id) -> int:
    """获取玩家累计总分"""
    config = get_config()
    return config["scores"].get(str(user_id), 0)


def add_total_score(user_id, score: int) -> int:
    """增加玩家累计得分，返回新总分"""
    config = get_config()
    uid = str(user_id)
    current = config["scores"].get(uid, 0)
    config["scores"][uid] = current + score
    save_config(config)
    return config["scores"][uid]


def get_total_ranking(top_n: int = 10) -> List[Tuple[str, int]]:
    """获取累计得分排行，返回 [(user_id, score), ...]"""
    config = get_config()
    scores = config["scores"]
    ranking = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return [(uid, score) for uid, score in ranking[:top_n] if score > 0]
