"""The plugin ships a copy of the skill; the two must stay identical."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills" / "unik-media"
COPY = ROOT / "plugins" / "unik" / "skills" / "unik-media"


def _files(folder: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def test_plugin_skill_is_a_copy_of_the_skill() -> None:
    assert _files(COPY) == _files(SOURCE), "Run python3 scripts/sync_skill.py"
