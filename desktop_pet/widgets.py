"""Plugin tab page: manual controls for the desktop pet."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class DesktopPetWidget(QWidget):
    """Small control panel; detailed options live on the settings page."""

    show_pet_requested = Signal()
    hide_pet_requested = Signal()
    reset_position_requested = Signal()
    poke_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(
            QIcon(str(Path(__file__).with_name("icon.svg"))).pixmap(56, 56)
        )
        icon.setFixedSize(56, 56)
        header.addWidget(icon)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("黄土狗桌宠")
        title.setStyleSheet("font-size: 18px; font-weight: 600;")
        subtitle = QLabel("一只只会眯眼看的黄土狗。只读取官方插件事件，不读取游戏内存、不模拟输入。")
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #8a8f98;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)
        layout.addLayout(header)

        self._status = QLabel("桌宠已隐藏")
        self._status.setStyleSheet("color: #5f6672;")
        layout.addWidget(self._status)

        buttons = QHBoxLayout()
        self._show_button = QPushButton("显示桌宠")
        self._hide_button = QPushButton("隐藏桌宠")
        self._reset_button = QPushButton("重置位置")
        self._poke_button = QPushButton("打个招呼")
        buttons.addWidget(self._show_button)
        buttons.addWidget(self._hide_button)
        buttons.addWidget(self._reset_button)
        buttons.addWidget(self._poke_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        note = QLabel(
            "拖动桌宠可以换位置；右键桌宠可以暂停动画、重置位置或隐藏。"
            "大小、透明度、鼠标穿透等选项在插件设置中调整。"
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #8a8f98;")
        layout.addWidget(note)
        layout.addStretch(1)

        self._show_button.clicked.connect(self.show_pet_requested)
        self._hide_button.clicked.connect(self.hide_pet_requested)
        self._reset_button.clicked.connect(self.reset_position_requested)
        self._poke_button.clicked.connect(self.poke_requested)

    def set_status(self, text: str) -> None:
        self._status.setText(text)

    def set_visible_state(self, visible: bool) -> None:
        self.set_status("桌宠已显示" if visible else "桌宠已隐藏")
