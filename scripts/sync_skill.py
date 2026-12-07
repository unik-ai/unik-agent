#!/usr/bin/env python3
"""Copy skills/unik-media into the plugin (plugins/unik/skills/unik-media).

Usage: python3 scripts/sync_skill.py
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills" / "unik-media"
TARGET = ROOT / "plugins" / "unik" / "skills" / "unik-media"

if __name__ == "__main__":
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(SOURCE, TARGET, ignore=shutil.ignore_patterns("__pycache__"))
    print(f"{SOURCE.relative_to(ROOT)} -> {TARGET.relative_to(ROOT)}")
