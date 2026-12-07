"""Names the bot shows to users: marketplace, plugin, server, package, environment variables."""

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPO = "unik-ai/unik-agent"


def load(path: str) -> dict[str, Any]:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def test_claude_code_plugin_keeps_the_names_of_the_bot() -> None:
    marketplace = load(".claude-plugin/marketplace.json")
    plugin = load("plugins/unik/.claude-plugin/plugin.json")
    server = plugin["mcpServers"]["unik"]

    assert marketplace["name"] == "unik-agent"  # /plugin marketplace add <repo>
    assert (
        [item["name"] for item in marketplace["plugins"]]
        == [plugin["name"]]
        == ["unik"]
    )
    assert server["command"] == "uvx"
    assert server["args"] == ["--from", f"git+https://github.com/{REPO}", "unik-mcp"]
    assert server["env"] == {
        "UNIK_API_KEY": "${user_config.api_key}",
        "UNIK_API_URL": "${user_config.api_url}",
    }


def test_skill_follows_the_agent_skills_spec() -> None:
    skill = (ROOT / "skills" / "unik-media" / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = skill.split("---", 2)[1]
    description = next(
        line for line in frontmatter.splitlines() if line.startswith("description:")
    )

    assert "name: unik-media" in frontmatter  # the name is the folder name
    assert len(description) - len("description: ") <= 1024
    assert len(skill.splitlines()) < 500
