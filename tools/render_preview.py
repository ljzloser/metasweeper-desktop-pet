"""Render each pet mood to PNG for visual checks.

Usage (from the repository root, with the host ``src`` on PYTHONPATH):

    python tools/render_preview.py .preview
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication

from desktop_pet.model import PetMood, PetSettings
from desktop_pet.pet_window import PetWindow


def main(argv: list[str]) -> int:
    output = Path(argv[1] if len(argv) > 1 else ".preview")
    output.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication([])
    pet = PetWindow(
        output / "state.json",
        PetSettings(speech_bubble=True, idle_sleep_minutes=0),
    )
    pet.show()
    app.processEvents()

    for mood in (
        PetMood.IDLE,
        PetMood.PLAYING,
        PetMood.WIN,
        PetMood.LOSE,
        PetMood.SLEEP,
    ):
        pet.set_mood(mood)
        app.processEvents()
        pet.grab().save(str(output / f"{mood.value}.png"))

    pet.set_mood(PetMood.WIN)
    pet.say("赢了！12.34 秒")
    app.processEvents()
    if pet._bubble is not None:
        pet._bubble.grab().save(str(output / "bubble.png"))

    pet.close_pet()
    print(f"previews written to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
