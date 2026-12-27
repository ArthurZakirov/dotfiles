import os
from pathlib import Path
import subprocess
import sys
import uuid


def test_plan_follows_chat_and_rejects_partial_updates(tmp_path):
    script = Path(__file__).parents[2] / "home/dot_local/bin/executable_chat-plan"
    env = dict(os.environ, HOME=str(tmp_path), HC_TERMINAL_ID="t4", CODEX_THREAD_ID=str(uuid.uuid4()))

    def run(*rows):
        return subprocess.run([sys.executable, script, *rows], env=env, capture_output=True, text=True)

    assert run("active:Voice", "pending:Audio").returncode == 0
    current = tmp_path / ".local/share/codex-plans/t4.current"
    assert run("done:Voice", "bogus:Audio").returncode != 0
    assert current.read_text() == "active\tVoice\npending\tAudio\n"
    original = env["CODEX_THREAD_ID"]
    env["CODEX_THREAD_ID"] = str(uuid.uuid4())
    assert run().stdout == ""
    assert not current.exists()
    env["CODEX_THREAD_ID"] = original
    assert run().stdout == current.read_text() == "active\tVoice\npending\tAudio\n"
