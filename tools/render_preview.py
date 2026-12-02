"""Render runtime contact sheet and manager page with synthetic telemetry only."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter
from PySide6.QtWidgets import QApplication

from desktop_pet.model import PetSettings
from desktop_pet.packs import bundled_packs
from desktop_pet.pet_window import PetWindow
from desktop_pet.widgets import DesktopPetWidget


def main() -> int:
    output = Path(sys.argv[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    if not QFontDatabase.families() and os.name == "nt":
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("msyh.ttc", "segoeui.ttf"):
            QFontDatabase.addApplicationFont(str(fonts / name))
        app.setFont(QFont("Microsoft YaHei UI", 9))
    packs = bundled_packs()
    sheet = QImage(1000, 820, QImage.Format.Format_ARGB32_Premultiplied)
    sheet.fill(QColor("#edf3fa"))
    painter = QPainter(sheet)
    painter.setPen(QColor("#16334d"))
    painter.setFont(QFont("Microsoft YaHei UI", 18, QFont.Weight.Bold))
    painter.drawText(QRectF(30, 15, 940, 50), "通用桌宠 · 雷灵 / 轨道光球")
    painter.setFont(QFont("Microsoft YaHei UI", 10))
    scenes = [(packs[0], name) for name in ("idle", "playing", "win", "lose", "sleep", "poke", "study", "replay")]
    scenes.append((packs[1], "idle"))
    for index, (pack, name) in enumerate(scenes):
        pet = PetWindow(output / "preview-state.json", PetSettings(speech_bubble=False, idle_sleep_minutes=0), pack)
        try:
            pet.set_animation(name)
            pet._metrics = {"game_time": 12.3, "mines_remaining": 8}
            frame = pet.grab()
            frame.save(str(output / f"{pack.id}-{name}.png"))
            left = 30 + index % 3 * 325
            top = 75 + index // 3 * 240
            painter.drawPixmap(left + 60, top, frame)
            painter.drawText(QRectF(left, top + 190, 300, 30), Qt.AlignmentFlag.AlignCenter, f"{pack.name} · {name}")
        finally:
            pet.close_pet()
    painter.end()
    sheet.save(str(output / "contact-sheet.png"))
    manager = DesktopPetWidget()
    manager.set_packs(packs, packs[0].id)
    manager.set_metrics({"game_time": 12.3, "mines_remaining": 8, "bbbv": 20})
    manager.set_status("离屏预览 · 合成指标，非真实游戏成绩")
    manager.resize(880, 480)
    manager.show()
    app.processEvents()
    manager.grab().save(str(output / "manager.png"))
    manager.close()
    print(output / "contact-sheet.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
