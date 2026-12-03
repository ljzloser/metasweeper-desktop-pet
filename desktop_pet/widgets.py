"""Pet resource management and isolated action previews."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class DesktopPetWidget(QWidget):
    show_pet_requested = Signal()
    hide_pet_requested = Signal()
    reset_position_requested = Signal()
    poke_requested = Signal()
    pack_selected = Signal(str)
    import_requested = Signal(str)
    uninstall_requested = Signal(str)
    preview_requested = Signal(str)
    open_folder_requested = Signal()
    recover_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        title = QLabel("通用桌宠 · 扫雷陪伴")
        title.setStyleSheet("font-size:20px;font-weight:600")
        layout.addWidget(title)
        note = QLabel("原创雷灵 / 自制 SVG、PNG 宠物包。只使用官方状态、鼠标事件和无棋盘指标查询；不需要开启作弊。")
        note.setWordWrap(True)
        layout.addWidget(note)
        self._packs = QComboBox()
        layout.addWidget(self._packs)
        self._description = QLabel()
        self._description.setWordWrap(True)
        layout.addWidget(self._description)
        self._status = QLabel("正在启动…")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        self._metrics = QLabel("实时指标：等待宿主")
        self._metrics.setWordWrap(True)
        layout.addWidget(self._metrics)
        self._forecast = QLabel("滚动预测：等待宿主")
        self._forecast.setWordWrap(True)
        layout.addWidget(self._forecast)
        controls = QHBoxLayout()
        for text, signal in (("显示", self.show_pet_requested), ("隐藏", self.hide_pet_requested),
                             ("回到主屏", self.reset_position_requested), ("打招呼", self.poke_requested),
                             ("恢复鼠标交互", self.recover_requested)):
            button = QPushButton(text)
            button.clicked.connect(signal)
            controls.addWidget(button)
        layout.addLayout(controls)
        resources = QHBoxLayout()
        import_button = QPushButton("导入宠物 ZIP")
        import_button.clicked.connect(self._import)
        uninstall_button = QPushButton("卸载当前资源包")
        uninstall_button.clicked.connect(lambda: self.uninstall_requested.emit(self._packs.currentData() or ""))
        folder_button = QPushButton("打开资源目录")
        folder_button.clicked.connect(self.open_folder_requested)
        for button in (import_button, uninstall_button, folder_button):
            resources.addWidget(button)
        layout.addLayout(resources)
        preview = QHBoxLayout()
        self._preview = QComboBox()
        self._preview.addItems(["idle", "playing", "win", "lose", "sleep", "poke", "study", "replay"])
        preview.addWidget(self._preview)
        simulate = QPushButton("预览动作（不影响游戏）")
        simulate.clicked.connect(lambda: self.preview_requested.emit(self._preview.currentText()))
        preview.addWidget(simulate)
        layout.addLayout(preview)
        capability = QLabel("实时：用时、剩余雷数、难度等；有效点击与 3BV/s 等以官方结算为准。鼠标事件若被宿主关闭，不会尝试绕过。详细设置在插件设置页。")
        capability.setWordWrap(True)
        layout.addWidget(capability)
        layout.addStretch()
        self._packs.currentIndexChanged.connect(self._select)
        self._pack_objects = []

    def _select(self, index: int) -> None:
        if 0 <= index < len(self._pack_objects):
            pack = self._pack_objects[index]
            self._description.setText(f"{pack.name} · {pack.version} · {pack.author}\n{pack.description}\n授权：{pack.license}")
            self.pack_selected.emit(pack.id)

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入宠物包", "", "Pet packs (*.zip)")
        if path:
            self.import_requested.emit(path)

    def set_packs(self, packs: list, selected: str) -> None:
        self._packs.blockSignals(True)
        self._pack_objects = packs
        self._packs.clear()
        for pack in packs:
            self._packs.addItem(pack.name, pack.id)
        index = max(0, self._packs.findData(selected))
        self._packs.setCurrentIndex(index)
        self._packs.blockSignals(False)
        if self._pack_objects:
            pack = self._pack_objects[index]
            self._description.setText(f"{pack.name} · {pack.version} · {pack.author}\n{pack.description}\n授权：{pack.license}")

    def set_metrics(self, metrics: dict) -> None:
        labels = {"game_time": "用时", "mines_remaining": "剩余雷数", "bbbv": "3BV", "bbbvs": "3BV/s", "click_rate": "点击/s", "efficiency": "有效率"}
        values = []
        for key, label in labels.items():
            value = metrics.get(key)
            rendered = f"{value:.2f}" if isinstance(value, (int, float)) else "—"
            values.append(f"{label} {rendered}")
        self._metrics.setText("  |  ".join(values))

    def set_forecast(self, text: str) -> None:
        self._forecast.setText(text)

    def set_status(self, text: str) -> None:
        self._status.setText(text)

    def set_visible_state(self, visible: bool) -> None:
        self.set_status("桌宠已显示" if visible else "桌宠已隐藏")
