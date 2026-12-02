"""Render a validated pet animation frame to a transparent PNG without the host."""
from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--animation", default="idle")
    parser.add_argument("--frame", type=int, default=0)
    parser.add_argument("--size", type=int, default=376)
    args = parser.parse_args()
    if not 32 <= args.size <= 2048 or args.frame < 0:
        parser.error("size must be 32..2048 and frame must be nonnegative")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QFontDatabase, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    if not QFontDatabase.families() and os.name == "nt":
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("msyh.ttc", "segoeui.ttf"):
            QFontDatabase.addApplicationFont(str(fonts / name))
    module_path = Path(__file__).resolve().parents[1] / "desktop_pet" / "packs.py"
    spec = importlib.util.spec_from_file_location("preview_pet_packs", module_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    try:
        pet = module.load_pack(args.source)
        if args.animation not in pet.animations:
            raise ValueError(f"Unknown animation: {args.animation}")
        animation = pet.animations[args.animation]
        count = animation.sprite.count if animation.sprite else len(animation.frames)
        if args.frame >= count:
            raise ValueError(f"Frame must be below {count}")
        asset = animation.frames[0] if animation.sprite else animation.frames[args.frame]
        image = QImage(args.size, args.size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            width, height = pet.canvas
            factor = args.size / max(width, height)
            target = QRectF((args.size - width * factor) / 2,
                            (args.size - height * factor) / 2,
                            width * factor, height * factor)
            if asset.suffix.lower() == ".svg":
                renderer = QSvgRenderer(str(asset))
                if not renderer.isValid():
                    raise ValueError(f"Qt cannot render {asset.name}")
                renderer.render(painter, target)
            else:
                source_image = QImage(str(asset))
                if source_image.isNull():
                    raise ValueError(f"Qt cannot render {asset.name}")
                source = QRectF(source_image.rect())
                if animation.sprite:
                    sprite = animation.sprite
                    source = QRectF(args.frame % sprite.columns * sprite.frame_width,
                                    args.frame // sprite.columns * sprite.frame_height,
                                    sprite.frame_width, sprite.frame_height)
                painter.drawImage(target, source_image, source)
        finally:
            painter.end()
        output = args.output.resolve()
        if output.is_relative_to(pet.root):
            raise ValueError("Preview output must be outside the pet resource directory")
        output.parent.mkdir(parents=True, exist_ok=True)
        if not image.save(str(output), "PNG"):
            raise OSError("Cannot save preview PNG")
        print(output)
        return 0
    except (module.PackError, OSError, ValueError) as error:
        print(f"Preview failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
