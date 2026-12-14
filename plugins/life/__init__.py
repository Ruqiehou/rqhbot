from .main import LifePlugin

def setup(bot):
    """插件入口函数"""
    plugin = LifePlugin()
    bot.register_plugin(plugin)

__all__ = ["LifePlugin"]
