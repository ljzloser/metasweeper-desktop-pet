"""Settings exposed on the plugin's generated settings page."""
from __future__ import annotations

from plugin_sdk import BoolConfig, FloatConfig, IntConfig, OtherInfoBase
from utils.plugin_i18n import PluginTranslate

from .model import PetSettings

_translate = PluginTranslate("DesktopPet")


class DesktopPetConfig(OtherInfoBase):
    """Desktop pet settings."""

    show_on_start = BoolConfig(
        True,
        _translate("DesktopPet", "启动时显示桌宠"),
        description=_translate(
            "DesktopPet", "插件启动后自动把桌宠放到桌面上；关闭后可从插件页手动显示"
        ),
    )

    scale = FloatConfig(
        1.0,
        _translate("DesktopPet", "大小"),
        min_value=0.5,
        max_value=2.5,
        step=0.1,
        decimals=1,
        description=_translate("DesktopPet", "桌宠的显示比例"),
    )

    opacity = FloatConfig(
        1.0,
        _translate("DesktopPet", "不透明度"),
        min_value=0.3,
        max_value=1.0,
        step=0.05,
        decimals=2,
        description=_translate("DesktopPet", "数值越低越透明"),
    )

    always_on_top = BoolConfig(
        True,
        _translate("DesktopPet", "总在最前"),
        description=_translate("DesktopPet", "关闭后桌宠可能被其他窗口挡住"),
    )

    click_through = BoolConfig(
        False,
        _translate("DesktopPet", "鼠标穿透"),
        description=_translate(
            "DesktopPet",
            "开启后鼠标会穿过桌宠；需要回到插件设置页关闭，开启期间无法拖动或右键",
        ),
    )

    game_reactions = BoolConfig(
        True,
        _translate("DesktopPet", "响应游戏事件"),
        description=_translate(
            "DesktopPet", "开始、胜利、失败时切换表情；只读取官方插件事件"
        ),
    )

    speech_bubble = BoolConfig(
        True,
        _translate("DesktopPet", "显示对话气泡"),
        description=_translate("DesktopPet", "胜利、失败和被戳时显示短句"),
    )

    animation_fps = IntConfig(
        20,
        _translate("DesktopPet", "动画帧率"),
        min_value=8,
        max_value=30,
        step=1,
        description=_translate("DesktopPet", "帧率越高越顺滑，也越占 CPU"),
    )

    idle_sleep_minutes = IntConfig(
        5,
        _translate("DesktopPet", "空闲入睡时间（分钟）"),
        min_value=1,
        max_value=60,
        step=1,
        description=_translate("DesktopPet", "长时间没有游戏事件后进入睡觉动画"),
    )

    mouse_reactions = BoolConfig(True, "响应游戏鼠标事件")
    metric_reactions = BoolConfig(True, "响应实时指标")
    show_metrics = BoolConfig(True, "显示指标牌")
    quiet_mode = BoolConfig(False, "安静陪玩", description="保留动作，关闭自动台词")
    reduced_motion = BoolConfig(False, "减少动态效果")
    poll_interval_ms = IntConfig(1000, "指标查询间隔（毫秒）", min_value=500, max_value=5000, step=500)

    def snapshot(self) -> PetSettings:
        """Build an immutable snapshot for the GUI thread."""
        return PetSettings(
            scale=float(self.scale),
            opacity=float(self.opacity),
            always_on_top=bool(self.always_on_top),
            click_through=bool(self.click_through),
            game_reactions=bool(self.game_reactions),
            speech_bubble=bool(self.speech_bubble),
            animation_fps=int(self.animation_fps),
            idle_sleep_minutes=int(self.idle_sleep_minutes),
            show_on_start=bool(self.show_on_start),
            mouse_reactions=bool(self.mouse_reactions),
            metric_reactions=bool(self.metric_reactions),
            show_metrics=bool(self.show_metrics),
            quiet_mode=bool(self.quiet_mode),
            reduced_motion=bool(self.reduced_motion),
            poll_interval_ms=int(self.poll_interval_ms),
        )
