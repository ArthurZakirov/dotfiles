import json
import os
from pathlib import Path
import subprocess
import sys
import uuid


EXPECTED_PLAN = "active\tVoice\npending\tAudio\n"


def test_plan_follows_chat_and_rejects_partial_updates(tmp_path: Path) -> None:
    def run(*rows: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, script, *rows], env=env, capture_output=True, text=True)

    script = Path(__file__).parents[2] / "home/dot_local/bin/executable_chat-plan"
    env = dict(os.environ, HOME=str(tmp_path), HC_TERMINAL_ID="t4", CODEX_THREAD_ID=str(uuid.uuid4()))

    assert run("active:Voice", "pending:Audio").returncode == 0
    current = tmp_path / ".local/share/codex-plans/t4.current"
    assert run("done:Voice", "bogus:Audio").returncode != 0
    assert current.read_text() == EXPECTED_PLAN
    original = env["CODEX_THREAD_ID"]
    env["CODEX_THREAD_ID"] = str(uuid.uuid4())
    assert run().stdout == ""
    assert not current.exists()
    env["CODEX_THREAD_ID"] = original
    assert run().stdout == current.read_text() == EXPECTED_PLAN


def _work_column(layout: Path) -> dict:
    root = json.loads(layout.read_text())
    work = next(node for node in root["children"] if node["id"] == "work")
    return work


def test_checklist_stays_above_terminal_when_sidebar_is_hidden() -> None:
    layout = Path(__file__).parents[2] / "home/dot_config/herdr-app/layouts/main-with-history.json"
    work = _work_column(layout)
    nodes = work["children"]
    index = next(i for i, node in enumerate(nodes) if node["id"] == "work-body")
    assert work["type"] == "column"
    assert index > 0
    assert nodes[index - 1]["content"] == {"mod": "chat-progress"}
    assert nodes[index - 1]["id"] == "conversation-progress"
    assert layout.read_text().count('"mod": "chat-progress"') == 1
