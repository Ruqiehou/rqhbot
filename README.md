# RqhBot

<div align="center">

![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)
![Version](https://img.shields.io/badge/Version-3.9.0-orange.svg)
![License](https://img.shields.io/badge/License-MIT-green.svg)
![OneBot](https://img.shields.io/badge/OneBot-11-00b894.svg)
![NapCat](https://img.shields.io/badge/NapCat-supported-6c5ce7.svg)
![SnowLuma](https://img.shields.io/badge/SnowLuma-supported-00cec9.svg)

基于 **OneBot 11** 协议的 Python QQ 机器人框架，支持 **NapCat**、**SnowLuma** 及任意 OneBot 11 实现端。

[English](#english) | 中文

</div>

> 📦 **对外发布版（release，已去敏）** · 开发主仓为 `rqhbot-dev`；本仓不含真实账号、令牌与运行时数据

---

## 三层结构

```
run.py
 └── sdk  3.9.0 (协议 / 插件 / 配置)
      └── plugins/  21 个插件
```

## 后端适配

顶层 `adapter` 字段选择后端，所有后端均走 OneBot 11 正向 WebSocket，且**共用同一套配置键名**（`ws_uri` / `ws_token` / `bot_uin` / `root` / `webui_uri` / `webui_token`），切换后端只需改一行 `adapter`。

| 后端 | 配置段 | 默认地址 | 可自动启动 | 多实例 | WebUI |
|------|--------|----------|------------|--------|-------|
| 通用 OneBot 11（默认） | `onebot` | `ws://localhost:3000` | 否 | — | — |
| NapCat | `napcat` | `ws://localhost:3002` | 是 | — | 有 |
| SnowLuma | `snowluma` | `ws://localhost:3001` | 否 | 是 | 有 |

```yaml
adapter: "snowluma"                 # onebot / napcat / snowluma，或自行注册的后端
onebot:                             # 通用段，也可作为其他后端的公共默认值
  ws_uri: "ws://127.0.0.1:3000"
napcat:
  ws_uri: "ws://127.0.0.1:3002"
  ws_token: ""
snowluma:
  ws_uri: "ws://127.0.0.1:3001"
  ws_token: ""
```

- 旧键名 `ws_url` / `access_token` 仍可读，加载时自动迁移为 `ws_uri` / `ws_token`
- 连接参数优先级：显式参数 > `config.yaml`（当前后端）> 环境变量 `ONEBOT_WS_URL` / `ONEBOT_ACCESS_TOKEN`（旧名 `NAPCAT_*` 兼容）> 后端默认值
- SnowLuma 支持 `instances` 多实例配置，启动前可用 `config_manager.adapter.select_instance()` 交互式切换
- 新增后端只需在 `sdk/adapter/backends.py` 的 `BACKENDS` 注册一项，其余代码无需改动

## 20 个插件

### 游戏与娱乐

| 插件 | 功能 | 数据存储 |
|------|------|----------|
| rqhshen | 修仙游戏（开灵/打坐/突破/排行榜） | JSON |
| pintu | 九宫格拼图游戏 | 内存 |
| eat | 今天吃什么（按时段随机推荐） | 静态 `dishes.json` |

### 群聊统计

| 插件 | 功能 | 数据存储 |
|------|------|----------|
| rqhspeech | 发言统计 / 日周月榜 / 每日签到 | JSON 文件 |
| group_summary | 群聊总结与用户风格报告 | JSONL |
| analysis | 群词云（文本榜 + `词云图` 出图） | 复用 group_summary 数据 |
| diary | 主题日记（自动记录 + 按日期/关键词/主题查询） | 插件 `data/` JSONL |
| checkin | 群打卡（连续天数 / 排行榜） | 插件 `data/` JSON |
| token_stats | Token 用量统计（按模型/日期汇总） | 读取 JSONL 账本 |

### 实用工具

| 插件 | 功能 | 数据存储 |
|------|------|----------|
| rqhmain | 运势、天气、新闻 | 静态 JSON 资源 |
| life | 数字转中文、文字转图、IP 查询、字母拼图 | 字母素材、临时图片 |
| rqhwenda | 关键词问答（精确/模糊匹配、管理员与黑名单、防抢词、回复截断） | JSON |
| tools | 查词 / 粗查 / 数字转写 / 搜索 | `data/dictionary.json` |
| search | DuckDuckGo 关键词搜索 | 无 |
| webpage | 抓取网页标题与正文 | 无 |
| screenshot | Playwright 网页截图 | 本地图片 |
| workspace | 受限工作区读写文本文件 | `data/workspace` |
| file_sender | 列出并定位工作区文件 | `data/workspace` |
| mail | 邮件只读查询（agently-cli） | `data/downloads` |
| qoder | Qoder Agent 编码任务 | `data/workspace` |
| self | 插件自省（清单与 manifest） | 无 |

> `mail` 需安装 `agently-cli`，`qoder` 需安装 `qodercn-agent-sdk`，缺失时插件会返回安装提示而不影响启动。

## 数据流

```
用户消息 → OneBot 11 WS（NapCat / SnowLuma）→ SDK EventBus → 插件 filter → 插件 handler → SDK API → 后端 → QQ
```

当前 SDK 特性：事件总线快照分发、filter 命中并发执行、任务异常统一记录、插件卸载顺序优化、`send_event_message` 统一回复、非幂等接口不自动重试。

## 核心模块

| 模块 | 说明 |
|------|------|
| `OneBotClient` | WebSocket 客户端 + OneBot API 封装（`NapCatClient` 为兼容别名） |
| `EventBus` | 事件总线（快照分发，并发 handler） |
| `PluginBase` | 插件基类（配置 / 数据 / 任务管理） |
| `HotReloadPluginManager` | 插件加载、热重载与生命周期管理 |
| `BotClient` | 装饰器模式机器人入口 |
| `AdapterResolver` | 按 `adapter` 字段解析后端连接参数与多实例 |

## 快速开始

```bash
pip install -r requirements.txt
cp config.yaml.example config.yaml   # 编辑配置，填写 adapter 与 ws_uri / ws_token
python run.py
```

## 项目结构

```text
rqhbot/
├── sdk/              # 框架核心（adapter / config / core / pluginsystem）
├── plugins/          # 21 个插件
├── docs/             # 文档
├── tests/            # 测试
├── config.yaml.example
├── requirements.txt
├── pyproject.toml
├── setup.py
└── run.py
```

## 一键安装

```bash
pip install .
```

---

## English

<div align="center">

[中文](#三层结构) | English

</div>

### Three-Layer Structure

```
run.py
 └── sdk  3.9.0 (protocol / plugins / config)
      └── plugins/  21 plugins
```

### Backend Adapters

Pick a backend via the top-level `adapter` field. All backends speak OneBot 11 forward WebSocket and share the same config keys (`ws_uri` / `ws_token` / `bot_uin` / `root` / `webui_uri` / `webui_token`).

| Backend | Config section | Default URL | Multi-instance | WebUI |
|---------|----------------|-------------|----------------|-------|
| Generic OneBot 11 (default) | `onebot` | `ws://localhost:3000` | — | — |
| NapCat | `napcat` | `ws://localhost:3002` | — | Yes |
| SnowLuma | `snowluma` | `ws://localhost:3001` | Yes | Yes |

```yaml
adapter: "snowluma"                 # onebot / napcat / snowluma
onebot:                             # shared defaults usable by any backend
  ws_uri: "ws://127.0.0.1:3000"
napcat:
  ws_uri: "ws://127.0.0.1:3002"
  ws_token: ""
snowluma:
  ws_uri: "ws://127.0.0.1:3001"
  ws_token: ""
```

- Legacy keys `ws_url` / `access_token` are still read and migrate to `ws_uri` / `ws_token` on load
- Priority: explicit args > `config.yaml` (current backend) > `ONEBOT_WS_URL` / `ONEBOT_ACCESS_TOKEN` (legacy `NAPCAT_*` fallback) > backend default
- SnowLuma supports multi-instance config via `instances`, switchable with `config_manager.adapter.select_instance()`

### 20 Plugins

| Plugin | Description | Storage |
|--------|-------------|---------|
| rqhshen | Cultivation game | JSON |
| pintu | Jigsaw puzzle game | In-memory |
| eat | Random meal picker | static `dishes.json` |
| rqhspeech | Message stats / leaderboards / check-in | JSON files |
| group_summary | Group chat summary & user style report | JSONL |
| analysis | Group word cloud (text ranking + `词云图` image) | reuses group_summary data |
| diary | Themed diary with date/keyword/topic queries | plugin `data/` JSONL |
| checkin | Group check-in with streaks / leaderboard | plugin `data/` JSON |
| token_stats | Token usage stats by model/date | reads JSONL ledger |
| rqhmain | Horoscope, weather, news | static JSON resources |
| life | Chinese numerals, text to image, IP lookup, alphabet collage | letter assets, temporary images |
| rqhwenda | Keyword auto-reply (precise/fuzzy match, admins & blacklist, skip-prefix guard, reply truncation) | JSON |
| tools | Dictionary / lookup / number-to-Chinese / search | `data/dictionary.json` |
| search | DuckDuckGo search | none |
| webpage | Fetch page title and body | none |
| screenshot | Playwright page screenshot | local images |
| workspace | Sandboxed text file read/write | `data/workspace` |
| file_sender | List and locate workspace files | `data/workspace` |
| mail | Read-only email lookup (agently-cli) | `data/downloads` |
| qoder | Qoder Agent coding tasks | `data/workspace` |
| self | Plugin introspection | none |

> `mail` requires `agently-cli` and `qoder` requires `qodercn-agent-sdk`; both degrade gracefully with an install hint when missing.

### Data Flow

```
User message → OneBot 11 WS (NapCat / SnowLuma) → SDK EventBus → plugin filter → handler → SDK API → backend → QQ
```

SDK features: EventBus snapshot dispatch, concurrent filter+handler execution, unified task exception logging, optimized plugin unload order, `send_event_message` unified reply, no auto-retry for non-idempotent actions.

### Core Modules

| Module | Description |
|--------|-------------|
| `OneBotClient` | WebSocket client + OneBot API wrapper (`NapCatClient` kept as alias) |
| `EventBus` | Event bus (snapshot dispatch, concurrent handlers) |
| `PluginBase` | Plugin base class (config / data / task management) |
| `HotReloadPluginManager` | Plugin loading, hot reload & lifecycle |
| `BotClient` | Decorator-based bot entry point |
| `AdapterResolver` | Resolves backend connection params and instances from `adapter` |

### Quick Start

```bash
pip install -r requirements.txt
cp config.yaml.example config.yaml   # set adapter and ws_uri / ws_token
python run.py
```

### One-Line Install

```bash
pip install .
```

---

<div align="center">

**RqhBot v3.9.0**

</div>
