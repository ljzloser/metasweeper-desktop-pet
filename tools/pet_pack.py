"""Validate, inspect and package desktop pet resources without starting the host."""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["validate", "pack"])
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    module_path = Path(__file__).resolve().parents[1] / "desktop_pet" / "packs.py"
    spec = importlib.util.spec_from_file_location("pet_pack_loader", module_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    try:
        pet = module.load_pack(args.source)
        if args.command == "pack":
            if args.output is None:
                parser.error("pack requires --output")
            print(module.pack_directory(args.source, args.output))
        else:
            print(f"OK: {pet.name} ({pet.id}) v{pet.version}; {len(pet.animations)} animations")
        return 0
    except (module.PackError, OSError) as error:
        print(f"Invalid pet pack: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
