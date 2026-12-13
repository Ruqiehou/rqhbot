# 配置指南

## 📋 概述

RqhBot 使用 YAML 配置文件 `config.yaml`，项目提供 `config.yaml.example` 作为模板。框架支持任何实现 OneBot 11 协议的后端，内置三个后端：

| `adapter` 值 | 说明 | 默认地址 | 多实例 | WebUI |
|--------------|------|----------|--------|-------|
| `onebot` | 通用 OneBot 11 实现（默认） | `ws://localhost:3000` | — | — |
| `napcat` | NapCat | `ws://localhost:3002` | — | 有 |
| `snowluma` | SnowLuma | `ws://localhost:3001` | 有 | 有 |

所有后端共用同一套配置键名，切换后端只需改顶层 `adapter` 字段，代码无需改动。

## 📁 配置文件结构

```yaml
# 适配器后端：onebot / napcat / snowluma（决定读取下面哪一段连接配置）
# 缺省时按已存在的配置段自动推断，无法推断则使用 onebot
adapter: "napcat"

# 通用 OneBot 11 连接（adapter: onebot 时生效；其他后端也可用它提供公共默认值）
onebot:
  ws_uri: "ws://127.0.0.1:3000"         # WebSocket 地址
  ws_token: ""                          # 访问令牌
  bot_uin: ""                           # 机器人 QQ 号
  root: ""                              # 管理员 QQ 号

# NapCat 连接（adapter: napcat 时生效）
napcat:
  ws_uri: "ws://127.0.0.1:3002"         # WebSocket 地址
  ws_token: ""                          # 访问令牌
  bot_uin: ""                           # 机器人 QQ 号
  root: ""                              # 管理员 QQ 号
  webui_uri: "http://localhost:6098"    # WebUI 地址
  webui_token: ""                       # WebUI 令牌

# SnowLuma 连接（adapter: snowluma 时生效）
# 单账号：段级键；多账号：instances + active（实例缺省的键回退到段级键）
snowluma:
  ws_uri: "ws://127.0.0.1:3001"         # WebSocket 地址
  ws_token: ""                          # 访问令牌
  bot_uin: ""                           # 机器人 QQ 号
  webui_uri: "http://localhost:5099"    # WebUI 地址
  enable_webui: true
  # instances:
  #   - name: "主号(3001)"
  #     ws_uri: "ws://127.0.0.1:3001"
  #     ws_token: ""
  #   - name: "小号(3002)"
  #     ws_uri: "ws://127.0.0.1:3002"
  #     ws_token: ""
  # active: 0

# 机器人
bot:
  load_plugins: true                    # 是否加载插件
  plugin_dir: "plugins"                 # 插件目录

# 日志（取值优先级：setup_logging() 显式参数 > 此处 > 环境变量 LOG_LEVEL / LOG_DIR）
logging:
  level: "INFO"                         # DEBUG/INFO/WARNING/ERROR/CRITICAL
  log_dir: "logs"                       # 日志目录
  log_file: "bot.log"                   # 日志文件名（按日期轮转为 bot.log.YYYY-MM-DD）

# 设置（由 ClientSettings.from_config() 快照给客户端）
settings:
  debug: false                          # 调试模式（BotClient.run 读取）
  auto_reconnect: true                  # 断线后是否自动重连
  reconnect_interval: 5                 # 重连间隔基数（秒），第 n 次失败等待 n * 该值
  max_reconnect_attempts: 5             # 单次连接的最大尝试次数
  api_timeout:                          # API 调用超时（秒），可选项
    default: 30                         # 全局缺省超时（内置默认 30）
    get_group_list: 60                  # 按 action 覆盖
```

### 键名与读取顺序

- **统一键名**：`ws_uri` / `ws_token` / `bot_uin` / `root` / `webui_uri` / `webui_token`，所有后端一致
- **旧键名兼容**：`ws_url` → `ws_uri`、`access_token` → `ws_token`；加载时自动迁移（内存中改写，下次 `save()` 落盘为统一键名）
- **读取顺序**：激活实例 → 当前后端配置段 → 通用 `onebot` 段 → 该后端内置默认值

## 🔧 ConfigManager API

```python
from sdk.config import config_manager

# 获取配置（点号分隔路径）
debug = config_manager.get("settings.debug", False)  # 任意点号路径
# 连接参数请用统一接口，避免写死后端：
ws_uri = config_manager.get_ws_uri()
debug = config_manager.get("settings.debug", False)

# 适配器后端（自动按当前 adapter 读取对应配置段，缺省回落到该后端默认地址）
adapter = config_manager.get_backend_name()          # "onebot" / "napcat" / "snowluma"
ws_uri = config_manager.get_ws_uri()                  # 当前后端的 WebSocket 地址
ws_token = config_manager.get_ws_token()              # 当前后端的访问令牌
config_manager.set_backend("snowluma")                # 切换后端并保存
bot_uin = config_manager.get_bot_uin()                # 机器人 QQ 号
webui = config_manager.get_webui_uri()                # WebUI 地址（后端不支持时为空串）

# 多实例（支持 instances 的后端，如 snowluma）
instances = config_manager.get_instances()
config_manager.set_active_instance(1)                 # 切换激活实例并保存

# 设置配置（仅写入内存，不落盘；需随后调用 config_manager.save()）
config_manager.set("settings.debug", True)

# 便捷方法（均自动保存）
config_manager.set_bot_uin("123456789")
config_manager.set_root("2654278608")
config_manager.set_ws_uri("ws://localhost:3002")
config_manager.set_ws_token("your_token")
config_manager.set_webui_uri("http://localhost:6098")
config_manager.set_webui_token("your_token")
config_manager.set_load_plugins(True)
config_manager.set_plugin_dir("plugins")
config_manager.set_log_level("DEBUG")
config_manager.set_log_dir("logs")
config_manager.set_debug(False)

# 重新加载 / 查看
config_manager.reload()
config_manager.show()
```

## 💡 常用示例

### 初始化首次配置

```python
from sdk.config import config_manager
import os

if not os.path.exists("config.yaml"):
    config_manager.set_ws_uri("ws://127.0.0.1:3001")
    config_manager.set_load_plugins(True)
    print("默认配置已创建")
```

### 在启动脚本中使用

```python
from sdk.config import config_manager

ws_uri = config_manager.get_ws_uri()          # 按 adapter 自动解析后端地址
load_plugins = config_manager.get("bot.load_plugins", True)
plugin_dir = config_manager.get("bot.plugin_dir", "plugins")

bot.api.ws_url = ws_uri
bot.start(load_plugins=load_plugins)
```

### 区分环境

```python
env = "production"
if env == "production":
    config_manager.set_debug(False)
    config_manager.set_log_level("WARNING")
else:
    config_manager.set_debug(True)
    config_manager.set_log_level("DEBUG")
```

## 🌱 环境变量

连接类环境变量与后端无关（读取 `.env` 或系统环境变量），优先级低于显式参数与 `config.yaml`：

| 变量 | 作用 | 兼容旧名 |
|------|------|----------|
| `ONEBOT_WS_URL` | 覆盖 WebSocket 地址 | `NAPCAT_WS_URL` |
| `ONEBOT_ACCESS_TOKEN` | 覆盖访问令牌 | `NAPCAT_ACCESS_TOKEN` |
| `ONEBOT_WEBUI_TOKEN` | WebUI 令牌 | `NAPCAT_WEBUI_TOKEN` |

`LOG_LEVEL` / `LOG_DIR` / `BOT_DEBUG` 与环境变量同名。

## ⚠️ 注意事项

1. `set_*()` 便捷方法调用后会自动保存到 `config.yaml`；裸 `set()` 只改内存，需手动 `save()`
2. 项目没有命令行参数解析。YAML（`ConfigManager`，读取 `config.yaml`）与环境变量（`Config`，读取 `.env`/系统环境变量）是两套互不合并的来源：
   - 顶层 `adapter` 字段选择后端（`onebot` / `napcat` / `snowluma`，或自行注册的后端），`BotClient.run()` 据此通过 `config_manager.get_ws_uri()` / `get_ws_token()` 读取对应配置段；对应段缺省时回落到该后端默认地址（onebot `ws://localhost:3000`、NapCat `ws://localhost:3002`、SnowLuma `ws://localhost:3001`）
   - `BotClient.run()` 从 YAML 读取 `bot.plugin_dir` / `bot.load_plugins` / `settings.debug`
   - 日志级别、目录与文件名按「`setup_logging()` 显式参数 > YAML `logging.*` > 环境变量 `LOG_LEVEL` / `LOG_DIR`」解析
   - 重连参数（`settings.auto_reconnect` / `reconnect_interval` / `max_reconnect_attempts`）与 `settings.api_timeout` 由 `ClientSettings.from_config()` 快照后注入客户端
3. 连接参数优先级：**显式参数 > `config.yaml`（当前后端）> 环境变量 > 后端默认值**，因此 `ONEBOT_*` 变量只在 YAML 对应值为空时生效
4. 后端配置段里不认识的键（如 `enable_webui`、`auto_start`、`ws_listen_ip`）会被忽略但不删除，可放心保留后端原生字段
5. 握手返回 `HTTP 401` 表示 `ws_token` 与后端实际令牌不一致：
   - SnowLuma → `config/onebot_<UIN>.json` 中 `wsServers[].accessToken`
   - NapCat → WebUI 中的 WebSocket 访问令牌
6. 客户端类名为 `OneBotClient`；旧名 `NapCatClient` 作为兼容别名保留，新代码请使用 `OneBotClient`
7. `config.yaml.example` 为模板，实际使用 `config.yaml`

---

**版本**: 3.9.0
