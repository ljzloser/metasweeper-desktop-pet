from __future__ import annotations

import json
import stat
import zipfile

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtSvg import QSvgRenderer

from desktop_pet.packs import (
    MAX_FILES,
    MAX_TOTAL_BYTES,
    PackError,
    bundled_packs,
    discover_packs,
    install_pack,
    load_pack,
    pack_directory,
)


def _make_pack(path, **overrides):
    path.mkdir(parents=True)
    (path / "assets").mkdir()
    (path / "assets" / "idle.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 188 188"><circle cx="94" cy="94" r="40" fill="#ffcc88"/></svg>', encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "id": "custom-pet",
        "name": "自定义桌宠",
        "version": "1.0.0",
        "author": "Tester",
        "license": "CC0-1.0",
        "canvas": [188, 188],
        "animations": {"idle": {"frames": ["assets/idle.svg"], "fps": 8, "loop": True}},
    }
    manifest.update(overrides)
    (path / "pet.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_bundled_original_pets_load_and_render(qapp):
    pets = bundled_packs()
    assert {pet.id for pet in pets} == {"leiling", "orbit"}
    for pet in pets:
        assert {"idle", "playing", "win", "lose", "sleep", "poke", "drag", "study", "replay"} <= pet.animations.keys()
        for animation in pet.animations.values():
            for frame in animation.frames:
                assert QSvgRenderer(str(frame)).isValid()


def test_minimal_pack_defaults(tmp_path):
    pet = load_pack(_make_pack(tmp_path / "pet"))
    assert pet.id == "custom-pet"
    assert pet.canvas == (188, 188)
    assert pet.animations["idle"].fps == 8
    assert pet.animations["idle"].frames[0].is_absolute()
    assert pet.reactions == {}


@pytest.mark.parametrize("overrides", [
    {"schema_version": 2}, {"schema_version": True}, {"id": "../pet"}, {"id": "Dog Pet"},
    {"name": ""}, {"author": None}, {"canvas": [0, 188]}, {"canvas": [True, 188]},
    {"animations": {}}, {"animations": {"idle": {"frames": []}}},
    {"animations": {"idle": {"frames": ["assets/idle.svg"], "fps": float("nan")}}},
    {"animations": {"idle": {"frames": ["assets/idle.svg"], "loop": 1}}},
    {"reactions": {"game.win": {"animation": "missing"}}},
    {"reactions": {"game.win": {"animation": "idle", "duration": float("inf")}}},
    {"metric_rules": [{"metric": "progress", "event": "half", "threshold": "half"}]},
    {"metric_rules": [{"metric": "unknown", "event": "half", "threshold": 1}]},
    {"metric_rules": [{"metric": "progress", "event": "half", "threshold": 1, "phase": "unknown"}]},
    {"metric_rules": [{"metric": "progress", "event": "half", "threshold": 1, "operator": "=="}]},
    {"animations": {"idle": {"frames": ["assets/idle.svg"], "motion": []}}},
    {"reactions": {"game.win": {"animation": []}}},
])
def test_manifest_rejects_invalid_fields(tmp_path, overrides):
    with pytest.raises(PackError):
        load_pack(_make_pack(tmp_path / "pet", **overrides))


@pytest.mark.parametrize("resource", ["../escape.svg", "/absolute.svg", "C:/escape.svg", "assets\\idle.svg", "assets//idle.svg", "assets/./idle.svg", "assets/CON.svg", "assets/idle.svg."])
def test_resource_paths_cannot_escape_or_alias(tmp_path, resource):
    with pytest.raises(PackError):
        load_pack(_make_pack(tmp_path / "pet", animations={"idle": {"frames": [resource]}}))


@pytest.mark.parametrize("body", [
    '<script>alert(1)</script>', '<image href="https://example.com/remote.png"/>',
    '<foreignObject/>', '<animate attributeName="x"/>', '<path onclick="run()"/>',
    '<path fill="url(https://example.com/a.svg#b)"/>', '<style>@import "https://example.com/a.css";</style>',
    '<path style="fill:url(data:image/png;base64,AAAA)"/>',
])
def test_svg_rejects_active_or_remote_content(tmp_path, body):
    root = _make_pack(tmp_path / "pet")
    (root / "assets" / "idle.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 188 188">{body}</svg>', encoding="utf-8")
    with pytest.raises(PackError):
        load_pack(root)


def test_svg_rejects_entities(tmp_path):
    root = _make_pack(tmp_path / "pet")
    (root / "assets" / "idle.svg").write_text('<!DOCTYPE svg [<!ENTITY data "test">]><svg/>', encoding="utf-8")
    with pytest.raises(PackError):
        load_pack(root)


def test_png_and_sprite_support(qapp, tmp_path):
    root = _make_pack(tmp_path / "pet", animations={"idle": {"frames": ["assets/sheet.png"], "sprite": {"frame_width": 32, "frame_height": 32, "count": 4, "columns": 2}}})
    image = QImage(64, 64, QImage.Format.Format_ARGB32)
    image.fill(QColor("#77ccff"))
    assert image.save(str(root / "assets" / "sheet.png"))
    pet = load_pack(root)
    assert pet.animations["idle"].sprite.count == 4


def test_sprite_bounds_are_checked(qapp, tmp_path):
    root = _make_pack(tmp_path / "pet", animations={"idle": {"frames": ["assets/sheet.png"], "sprite": {"frame_width": 32, "frame_height": 32, "count": 5, "columns": 2}}})
    image = QImage(64, 64, QImage.Format.Format_ARGB32)
    image.fill(QColor("#77ccff"))
    image.save(str(root / "assets" / "sheet.png"))
    with pytest.raises(PackError, match="beyond"):
        load_pack(root)


def test_pack_install_roundtrip_and_no_overwrite(tmp_path):
    source = _make_pack(tmp_path / "source")
    output = pack_directory(source, tmp_path / "custom.zip")
    pet = install_pack(output, tmp_path / "installed")
    assert pet.id == "custom-pet"
    assert pet.root == (tmp_path / "installed" / "custom-pet").resolve()
    assert (pet.root / "assets" / "idle.svg").is_file()
    with pytest.raises(PackError, match="already installed"):
        install_pack(output, tmp_path / "installed")
    assert not list((tmp_path / "installed").glob(".pet-import-*"))


def test_nested_zip_supported(tmp_path):
    source = _make_pack(tmp_path / "source")
    output = tmp_path / "nested.zip"
    with zipfile.ZipFile(output, "w") as archive:
        for path in source.rglob("*"):
            if path.is_file():
                archive.write(path, "custom/" + path.relative_to(source).as_posix())
    assert install_pack(output, tmp_path / "installed").id == "custom-pet"


@pytest.mark.parametrize("name", ["../escape.txt", "/escape.txt", "C:/escape.txt", "folder\\escape.txt", "safe/../../escape.txt", "CON.txt"])
def test_zip_path_traversal_rejected_and_cleaned(tmp_path, name):
    output = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(name, "payload")
    with pytest.raises(PackError):
        install_pack(output, tmp_path / "installed")
    assert not list((tmp_path / "installed").iterdir())


def test_zip_symlink_rejected(tmp_path):
    output = tmp_path / "unsafe.zip"
    info = zipfile.ZipInfo("linked.svg")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(info, "../target")
    with pytest.raises(PackError, match="linked"):
        install_pack(output, tmp_path / "installed")


def test_executable_content_rejected(tmp_path):
    root = _make_pack(tmp_path / "pet")
    (root / "run.py").write_text("print('no')", encoding="utf-8")
    with pytest.raises(PackError, match="Executable"):
        load_pack(root)


def test_cannot_replace_bundled_pet(tmp_path):
    source = _make_pack(tmp_path / "source", id="leiling")
    output = pack_directory(source, tmp_path / "replacement.zip")
    with pytest.raises(PackError, match="bundled"):
        install_pack(output, tmp_path / "installed")


def test_discovery_ignores_broken_and_duplicate_packs(tmp_path):
    _make_pack(tmp_path / "custom")
    _make_pack(tmp_path / "duplicate", id="leiling")
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "pet.json").write_text("{}", encoding="utf-8")
    assert {pet.id for pet in discover_packs(tmp_path)} == {"leiling", "orbit", "custom-pet"}


def test_file_budget(tmp_path):
    root = _make_pack(tmp_path / "pet")
    for index in range(MAX_FILES):
        (root / f"extra-{index}.txt").touch()
    with pytest.raises(PackError, match="budget"):
        load_pack(root)


def test_zip_size_budget(tmp_path):
    output = tmp_path / "large.zip"
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("huge.txt", b"0" * (MAX_TOTAL_BYTES + 1))
    with pytest.raises(PackError, match="budget"):
        install_pack(output, tmp_path / "installed")


def test_cannot_pack_output_into_source(tmp_path):
    source = _make_pack(tmp_path / "pet")
    with pytest.raises(PackError, match="outside"):
        pack_directory(source, source / "self.zip")
