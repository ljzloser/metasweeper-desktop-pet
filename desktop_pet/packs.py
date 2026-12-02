"""Rendering-independent, bounded resource pack loading and installation."""
from __future__ import annotations

import json
import math
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

MAX_FILES = 256
MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_ASSET_BYTES = 4 * 1024 * 1024
MAX_IMAGE_SIDE = 4096
MAX_FRAMES = 256
_ID = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")
_EXECUTABLE = {".py", ".pyc", ".js", ".exe", ".dll", ".bat", ".cmd", ".ps1", ".sh", ".com", ".html"}
_METRICS = {
    "rtime", "left", "right", "double", "cl", "ce", "rce", "lce", "dce",
    "bbbv", "bbbv_solved", "zini", "flag", "path", "op", "isl", "pluck",
    "game_time", "progress", "bbbvs", "click_rate", "efficiency",
    "observed_left_presses", "observed_right_presses", "observed_chords",
    "mines_remaining", "rows", "cols", "mines", "level", "mode",
}


class PackError(ValueError):
    """A resource pack is invalid or exceeds a safety limit."""


@dataclass(frozen=True)
class SpriteSheet:
    frame_width: int
    frame_height: int
    count: int
    columns: int


@dataclass(frozen=True)
class Animation:
    frames: list[Path]
    fps: float = 8.0
    loop: bool = True
    sprite: SpriteSheet | None = None
    motion: str = "breathe"


@dataclass(frozen=True)
class PetPack:
    id: str
    name: str
    version: str
    root: Path
    animations: dict[str, Animation]
    canvas: tuple[int, int] = (188, 188)
    author: str = ""
    license: str = ""
    reactions: dict[str, dict] = field(default_factory=dict)
    metric_rules: list[dict] = field(default_factory=list)
    description: str = ""


def _number(value: object, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not minimum <= value <= maximum:
        raise PackError(f"{label} must be between {minimum} and {maximum}")
    return float(value)


def _integer(value: object, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise PackError(f"{label} must be an integer between {minimum} and {maximum}")
    return value


def _relative(name: object) -> PurePosixPath:
    if not isinstance(name, str) or not name or "\\" in name or ":" in name or any(ord(char) < 32 for char in name):
        raise PackError("Resource paths must be relative POSIX paths")
    path = PurePosixPath(name)
    if path.is_absolute() or any(not part or part in ("..", ".") or part.endswith((".", " ")) for part in name.split("/")):
        raise PackError(f"Unsafe resource path: {name}")
    if any(part.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))} for part in path.parts):
        raise PackError(f"Reserved resource path: {name}")
    return path


def _asset(root: Path, name: object) -> Path:
    relative = _relative(name)
    path = root.joinpath(*relative.parts)
    if not path.resolve().is_relative_to(root) or not path.is_file() or path.is_symlink():
        raise PackError(f"Missing or unsafe resource: {name}")
    return path


def _svg(path: Path) -> tuple[int, int]:
    raw = path.read_bytes()
    if len(raw) > MAX_ASSET_BYTES or re.search(rb"<!\s*(DOCTYPE|ENTITY)", raw, re.I):
        raise PackError("SVG declarations or file size are unsafe")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as error:
        raise PackError(f"Invalid SVG: {path.name}") from error
    allowed = {"svg", "g", "defs", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan", "linearGradient", "radialGradient", "stop", "clipPath", "title", "desc"}
    nodes = list(root.iter())
    if root.tag.split("}")[-1] != "svg" or len(nodes) > 2048:
        raise PackError("Invalid SVG root or excessive complexity")
    for node in nodes:
        if node.tag.split("}")[-1] not in allowed:
            raise PackError(f"Unsupported SVG element: {node.tag}")
        for key, value in node.attrib.items():
            attribute = key.split("}")[-1].lower()
            if attribute.startswith("on") or attribute in {"href", "src", "base"} or len(value) > 32768:
                raise PackError("SVG scripts and external references are prohibited")
            for reference in re.findall(r"url\s*\((.*?)\)", value, flags=re.I):
                if not re.fullmatch(r"\s*['\"]?#[A-Za-z_][\w.-]*['\"]?\s*", reference):
                    raise PackError("SVG external resources are prohibited")
            if attribute == "style" and any(token in value.lower() for token in ("@import", "expression", "javascript", "data:")):
                raise PackError("Unsafe SVG style")
    viewbox = root.get("viewBox", "").replace(",", " ").split()
    try:
        if len(viewbox) == 4:
            dimensions = float(viewbox[2]), float(viewbox[3])
        else:
            dimensions = float(root.get("width", "188")), float(root.get("height", "188"))
        return tuple(int(_number(value, "SVG dimension", 1, MAX_IMAGE_SIDE)) for value in dimensions)
    except (TypeError, ValueError) as error:
        raise PackError("SVG requires a finite viewBox or numeric dimensions") from error


def _image(path: Path) -> tuple[int, int]:
    if path.stat().st_size > MAX_ASSET_BYTES:
        raise PackError(f"Resource too large: {path.name}")
    if path.suffix.lower() == ".svg":
        return _svg(path)
    if path.suffix.lower() != ".png":
        raise PackError("Only SVG and PNG images are supported")
    from PySide6.QtGui import QImageReader

    reader = QImageReader(str(path))
    size = reader.size()
    if not reader.canRead() or size.width() < 1 or size.height() < 1 or max(size.width(), size.height()) > MAX_IMAGE_SIDE or size.width() * size.height() > MAX_IMAGE_SIDE ** 2:
        raise PackError(f"Invalid or oversized PNG: {path.name}")
    if reader.read().isNull():
        raise PackError(f"Corrupt PNG: {path.name}")
    return size.width(), size.height()


def _inventory(root: Path) -> list[Path]:
    files = []
    total = 0
    for path in root.rglob("*"):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise PackError("Linked resources are prohibited")
        _relative(path.relative_to(root).as_posix())
        if path.is_file():
            if path.suffix.lower() in _EXECUTABLE:
                raise PackError("Executable content is prohibited")
            files.append(path)
            total += path.stat().st_size
            if len(files) > MAX_FILES or total > MAX_TOTAL_BYTES:
                raise PackError("Resource pack exceeds its file or size budget")
    return files


def load_pack(path: str | Path) -> PetPack:
    if Path(path).is_symlink() or getattr(Path(path), "is_junction", lambda: False)():
        raise PackError("Linked resource packs are prohibited")
    root = Path(path).resolve()
    if not root.is_dir():
        raise PackError("Pet pack directory does not exist")
    _inventory(root)
    manifest = _asset(root, "pet.json")
    if manifest.stat().st_size > 256 * 1024:
        raise PackError("Manifest is too large")
    try:
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeError) as error:
        raise PackError("Invalid pet.json") from error
    if not isinstance(data, dict) or data.get("schema_version") != 1 or isinstance(data.get("schema_version"), bool):
        raise PackError("Unsupported pet schema_version")
    for key in ("id", "name", "version", "author", "license"):
        if not isinstance(data.get(key), str) or not data[key].strip() or len(data[key]) > 256:
            raise PackError(f"Missing or invalid {key}")
    if not _ID.fullmatch(data["id"]):
        raise PackError("Pet id must be lowercase ASCII letters, numbers, underscores or hyphens")
    canvas = data.get("canvas", [188, 188])
    if not isinstance(canvas, list) or len(canvas) != 2:
        raise PackError("canvas must contain width and height")
    canvas = tuple(_integer(value, "canvas dimension", 32, 2048) for value in canvas)
    raw_animations = data.get("animations")
    if not isinstance(raw_animations, dict) or "idle" not in raw_animations or not 1 <= len(raw_animations) <= 64:
        raise PackError("animations must include idle and contain at most 64 entries")
    animations = {}
    checked = {}
    total_frames = 0
    for name, spec in raw_animations.items():
        if not _ID.fullmatch(name) or not isinstance(spec, dict):
            raise PackError("Invalid animation name or definition")
        frame_names = spec.get("frames")
        if not isinstance(frame_names, list) or not 1 <= len(frame_names) <= MAX_FRAMES:
            raise PackError(f"{name}: frames must be a nonempty list")
        frames = [_asset(root, frame) for frame in frame_names]
        for frame in frames:
            if frame not in checked:
                checked[frame] = _image(frame)
        fps = _number(spec.get("fps", 8), "fps", 0.1, 60)
        loop = spec.get("loop", True)
        if not isinstance(loop, bool):
            raise PackError("loop must be a boolean")
        motion = spec.get("motion", "breathe")
        if not isinstance(motion, str) or motion not in {"none", "breathe", "bounce", "shake"}:
            raise PackError("Unknown animation motion")
        sprite = None
        if "sprite" in spec:
            raw_sprite = spec["sprite"]
            if len(frames) != 1 or frames[0].suffix.lower() != ".png" or not isinstance(raw_sprite, dict):
                raise PackError("sprite requires a single PNG frame")
            width = _integer(raw_sprite.get("frame_width"), "frame_width", 1, MAX_IMAGE_SIDE)
            height = _integer(raw_sprite.get("frame_height"), "frame_height", 1, MAX_IMAGE_SIDE)
            count = _integer(raw_sprite.get("count"), "count", 1, MAX_FRAMES)
            columns = _integer(raw_sprite.get("columns"), "columns", 1, MAX_FRAMES)
            image_width, image_height = checked[frames[0]]
            if columns * width > image_width or math.ceil(count / columns) * height > image_height:
                raise PackError("Sprite frames extend beyond the PNG")
            sprite = SpriteSheet(width, height, count, columns)
        total_frames += sprite.count if sprite else len(frames)
        if total_frames > 2048:
            raise PackError("Too many animation frames")
        animations[name] = Animation(frames, fps, loop, sprite, motion)
    reactions = data.get("reactions", {})
    if not isinstance(reactions, dict) or len(reactions) > 128:
        raise PackError("Invalid reactions")
    for event, reaction in reactions.items():
        if not isinstance(event, str) or len(event) > 100 or not isinstance(reaction, dict) or not isinstance(reaction.get("animation"), str) or reaction["animation"] not in animations:
            raise PackError("Reaction references an unknown animation")
        if not isinstance(reaction.get("text", ""), str) or len(reaction.get("text", "")) > 500:
            raise PackError("Reaction text is too long")
        _number(reaction.get("priority", 10), "priority", 0, 1000)
        _number(reaction.get("cooldown", 1), "cooldown", 0, 3600)
        _number(reaction.get("duration", 2), "duration", 0, 60)
    metric_rules = data.get("metric_rules", [])
    if not isinstance(metric_rules, list) or len(metric_rules) > 64:
        raise PackError("Invalid metric_rules")
    seen_rules = set()
    for rule in metric_rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("metric"), str) or rule["metric"] not in _METRICS or not isinstance(rule.get("event"), str) or not rule["event"]:
            raise PackError("Metric rules require a supported metric and event")
        _number(rule.get("threshold"), "threshold", -1e12, 1e12)
        _number(rule.get("cooldown", 30), "cooldown", 0, 3600)
        if rule.get("phase", "live") not in ("live", "finished", "replay", "any"):
            raise PackError("Metric rule phase must be live, finished, replay or any")
        if rule.get("operator", ">=") not in (">=", ">", "<=", "<"):
            raise PackError("Metric rule operator must be >=, >, <= or <")
        rule_id = rule.get("id", f"rule-{len(seen_rules)}")
        if not isinstance(rule_id, str) or not rule_id or len(rule_id) > 100 or rule_id in seen_rules:
            raise PackError("Metric rule ids must be unique nonempty strings")
        seen_rules.add(rule_id)
    description = data.get("description", "")
    if not isinstance(description, str) or len(description) > 2000:
        raise PackError("Invalid description")
    return PetPack(data["id"], data["name"], data["version"], root, animations, canvas, data["author"], data["license"], reactions, metric_rules, description)


def bundled_packs() -> list[PetPack]:
    return [load_pack(path) for path in sorted(Path(__file__).with_name("pets").iterdir()) if path.is_dir() and (path / "pet.json").is_file()]


def discover_packs(user_dir: str | Path) -> list[PetPack]:
    packs = bundled_packs()
    seen = {pack.id for pack in packs}
    directory = Path(user_dir)
    if directory.is_dir():
        for path in sorted(directory.iterdir()):
            if not path.is_dir() or path.name.startswith(".") or path.is_symlink():
                continue
            try:
                pack = load_pack(path)
            except (PackError, OSError):
                continue
            if pack.id not in seen:
                packs.append(pack)
                seen.add(pack.id)
    return packs


def install_pack(zip_path: str | Path, destination: str | Path) -> PetPack:
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".pet-import-", dir=destination))
    try:
        with zipfile.ZipFile(zip_path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_FILES or sum(item.file_size for item in entries) > MAX_TOTAL_BYTES:
                raise PackError("ZIP exceeds its file or size budget")
            seen = set()
            for entry in entries:
                name = entry.filename.rstrip("/")
                relative = _relative(name)
                key = relative.as_posix().casefold()
                if key in seen:
                    raise PackError("Duplicate ZIP paths")
                seen.add(key)
                mode = entry.external_attr >> 16
                if stat.S_ISLNK(mode) or entry.flag_bits & 1:
                    raise PackError("Encrypted and linked ZIP entries are prohibited")
                target = stage.joinpath(*relative.parts)
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    if entry.file_size > MAX_ASSET_BYTES or Path(name).suffix.lower() in _EXECUTABLE:
                        raise PackError("Unsafe ZIP file")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as source, target.open("xb") as output:
                        remaining = MAX_ASSET_BYTES + 1
                        while remaining > 0:
                            chunk = source.read(min(65536, remaining))
                            if not chunk:
                                break
                            output.write(chunk)
                            remaining -= len(chunk)
                        if remaining == 0:
                            raise PackError("ZIP entry exceeds its size budget")
        roots = [stage] if (stage / "pet.json").is_file() else [path for path in stage.iterdir() if path.is_dir() and (path / "pet.json").is_file()]
        if len(roots) != 1:
            raise PackError("ZIP must contain one pet.json at root or inside one top-level directory")
        pack = load_pack(roots[0])
        if pack.id in {builtin.id for builtin in bundled_packs()}:
            raise PackError("Cannot replace a bundled pet")
        target = destination / pack.id
        if target.exists():
            raise PackError("Pet already installed; uninstall it before importing another version")
        roots[0].rename(target)
        return load_pack(target)
    except (zipfile.BadZipFile, UnicodeError, KeyError) as error:
        raise PackError("Invalid pet ZIP") from error
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def pack_directory(source: str | Path, output: str | Path) -> Path:
    pack = load_pack(source)
    output = Path(output).resolve()
    if output.is_relative_to(pack.root):
        raise PackError("Output ZIP must be outside the resource pack")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(_inventory(pack.root)):
            archive.write(path, path.relative_to(pack.root).as_posix())
    return output
