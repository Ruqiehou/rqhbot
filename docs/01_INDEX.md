# RqhBot 文档导航

基于 OneBot 11 协议的 Python QQ 机器人 SDK（内置 onebot / NapCat / SnowLuma 后端）。

> 📦 本仓为**对外发布版（release，已去敏）**；开发主仓为 `rqhbot-dev`。

## ⚡ 快速开始

```bash
pip install -r requirements.txt
cp config.yaml.example config.yaml   # 编辑 config.yaml 配置连接信息
python run.py                         # 启动机器人
```

## 📚 文档目录

| 文档 | 说明 |
|------|------|
| [02_OVERVIEW.md](./02_OVERVIEW.md) | 项目概述、架构设计 |
| [03_QUICK_START.md](./03_QUICK_START.md) | 5 分钟上手指南 |
| [04_CONFIG_GUIDE.md](./04_CONFIG_GUIDE.md) | 配置管理器 API 与 config.yaml 详解 |
| [05_API.md](./05_API.md) | OneBotClient（旧名 NapCatClient）、PluginBase、事件类型完整参考 |
| [06_PLUGIN_DEVELOPMENT.md](./06_PLUGIN_DEVELOPMENT.md) | 插件开发指南（含过滤器和范式速查） |

## 🎯 阅读路径

**新手入门**：02_OVERVIEW → 03_QUICK_START → 04_CONFIG_GUIDE  
**插件开发**：06_PLUGIN_DEVELOPMENT → 05_API  
**深入理解**：阅读 `sdk/` 源码和 `plugins/` 示例

## 🆘 帮助

- 提交 [Issue](https://github.com/your-repo/rqhbot/issues)

---

**版本**: 4.0.0 | **更新**: 2026-11
