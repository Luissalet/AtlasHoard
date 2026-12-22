"""One bridge answers many conversations: each call reaches Atlas as of the agent and the conversation that made it."""
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("atlas_mcp_server", Path(__file__).resolve().parents[1] / "mcp_server.py")
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


def test_what_the_call_says_comes_before_the_environment(monkeypatch):
    monkeypatch.setenv("HOARD_AGENT_ID", "cursor")
    monkeypatch.setenv("HOARD_AGENT_SESSION", "chat-7")
    assert bridge.said_by({"hoard/agent": "faustus", "hoard/session": "talk-1"}) == {"caller": "hub", "agent": "faustus", "session": "talk-1"}
    assert bridge.said_by(None) == {"caller": "hub", "agent": "cursor", "session": "chat-7"}
    monkeypatch.delenv("HOARD_AGENT_ID")
    monkeypatch.delenv("HOARD_AGENT_SESSION")
    assert bridge.said_by({}) == {"caller": "hub"}


def test_the_agent_reaches_every_project_and_not_only_its_own(tmp_path):
    from atlas_hoard.store import Workspace
    store = Workspace(tmp_path / "metadata", tmp_path / "files")
    try:
        said = bridge.said_by({"hoard/agent": "faustus", "hoard/session": "talk-1"})
        made = store.dispatch("atlas_project_create", {"name": "Show", "owner": "atlas", "members": ["cicero"]}, said["caller"])
        seen = store.dispatch("atlas_projects", {}, said["caller"])
        assert [row["id"] for row in seen["projects"]] == [made["project"]["id"]]
    finally:
        store.close()
