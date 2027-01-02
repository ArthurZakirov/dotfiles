"""CLI-to-filesystem tests using real Git and disposable local remotes only."""

from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import time

import pytest


ROOT = Path(__file__).resolve().parents[2]
CLI = Path(os.environ.get("REPO_REFRESH_SOURCE", ROOT.parent.parent / "repo-refresh/repo-refresh"))
if not CLI.is_file() and "REPO_REFRESH_SOURCE" not in os.environ:
    CLI = ROOT.parent / "repo-refresh/repo-refresh"


def git(repo, *args, check=True):
    result = subprocess.run(["git", "-C", str(repo), *map(str, args)],
                            capture_output=True, text=True, timeout=30)
    if check:
        assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@dataclass
class Scenario:
    repo: Path
    upstream: Path
    remote: Path
    config: Path
    state: Path
    worktrees: Path

    @property
    def command(self):
        return [sys.executable, str(CLI), "--config", str(self.config),
                "--state-dir", str(self.state)]

    def outcome(self):
        return json.loads((self.state / "status.json").read_text())["repositories"][0]

    def advance(self):
        (self.upstream / "upstream.txt").write_text("new upstream content\n")
        git(self.upstream, "add", ".")
        git(self.upstream, "commit", "-m", "Upstream change")
        git(self.upstream, "push", "origin", "HEAD")


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    # No developer credentials, hooks, identity, Git config or repository routing.
    monkeypatch.setenv("REPO_REFRESH_SOURCE", str(CLI))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for key in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_COMMON_DIR"):
        monkeypatch.delenv(key, raising=False)
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.invalid")
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-b", "main")
    (upstream / "tracked.txt").write_text("original\n")
    (upstream / ".gitignore").write_text("ignored/\n")
    git(upstream, "add", ".")
    git(upstream, "commit", "-m", "Initial")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "clone", "--bare", str(upstream), str(remote)],
                   check=True, capture_output=True)
    git(upstream, "remote", "add", "origin", remote)
    root = tmp_path / "Repos"
    repo = root / "project"
    repo.parent.mkdir(parents=True)
    subprocess.run(["git", "clone", str(remote), str(repo)], check=True, capture_output=True)
    config = tmp_path / "config.json"
    worktrees = root / "project.worktrees"
    config.write_text(json.dumps({"root": str(root)}))
    return Scenario(repo, upstream, remote, config, tmp_path / "state", worktrees)

@pytest.mark.parametrize("profile", ["personal", "professional"])
def test_chezmoi_installs_executable_schedule_and_reconciles_configuration(
        scenario, profile_factory, profile):
    rendered = profile_factory.render(profile)
    home = Path.home()  # scenario fixture supplies a disposable HOME
    command = ["chezmoi", "--source", str(ROOT), "--config", str(rendered.config),
               "--destination", str(home), "apply", "--exclude", "scripts", "--force"]

    subprocess.run(command, check=True, capture_output=True)

    executable = home / ".local/bin/repo-refresh"
    assert os.access(executable, os.X_OK)
    config = home / ".config/repo-refresh/config.json"
    assert json.loads(config.read_text())["enabled"] is True
    plist = home / "Library/LaunchAgents/com.arthur.repo-refresh.plist"
    schedule = plistlib.loads(plist.read_bytes())
    assert schedule["StartInterval"] == 60
    # A locally changed config no longer overrides the versioned feature setting.
    config.write_text(scenario.config.read_text())
    subprocess.run(command, check=True, capture_output=True)
    assert json.loads(config.read_text())["enabled"] is True
    # Explicitly disabling the feature still overrides the enabled default.
    disabled_command = [
        "chezmoi", "--source", str(ROOT), "--config", str(rendered.config),
        "--destination", str(home), "--override-data",
        json.dumps({"repoRefresh": {"enabled": False}, "reposDir": str(scenario.repo.parent)}),
        "apply", "--exclude", "scripts", "--force",
        str(config),
    ]
    subprocess.run(disabled_command, check=True, capture_output=True)
    assert json.loads(config.read_text()) == {
        "enabled": False, "root": str(scenario.repo.parent), "remote": "origin",
        "archiveRecoveries": True, **({"mode": "safe"} if profile == "personal" else {}),
    }
    enabled_command = [
        "chezmoi", "--source", str(ROOT), "--config", str(rendered.config),
        "--destination", str(home), "--override-data",
        json.dumps({"repoRefresh": {"enabled": True}, "reposDir": str(scenario.repo.parent)}),
        "apply", "--exclude", "scripts", "--force", str(config),
    ]
    subprocess.run(enabled_command, check=True, capture_output=True)
    assert json.loads(config.read_text())["enabled"] is True
    scenario.advance()

    result = subprocess.run([sys.executable, str(executable)], capture_output=True, text=True)

    if not CLI.is_file():
        assert result.returncode == 1
        assert "Install the repo-refresh checkout" in result.stderr
        assert not (scenario.repo / "upstream.txt").exists()
        return
    assert result.returncode == 0, result.stdout + result.stderr
    assert (scenario.repo / "upstream.txt").exists()


@pytest.mark.parametrize("profile", ["personal", "professional"])
def test_repo_refresh_switch_controls_config_and_agent_guidance(
        scenario, profile_factory, profile):
    rendered = profile_factory.render(profile)
    home = Path.home()
    config = home / ".config/repo-refresh/config.json"
    guidance = home / ".codex/AGENTS.md"
    guidance.parent.mkdir(parents=True, exist_ok=True)
    config.parent.mkdir(parents=True, exist_ok=True)
    for enabled in (False, True, False):
        command = [
            "chezmoi", "--source", str(ROOT), "--config", str(rendered.config),
            "--destination", str(home), "--override-data",
            json.dumps({"repoRefresh": {"enabled": enabled}}),
            "apply", "--exclude", "scripts", "--force", str(config), str(guidance),
        ]

        result = subprocess.run(command, text=True, capture_output=True)

        assert result.returncode == 0, result.stderr
        assert json.loads(config.read_text())["enabled"] is enabled
        assert ("Automatic repository and worktree maintenance" in guidance.read_text()) is enabled
        assert "Creating or relocating a linked Git worktree" in guidance.read_text()


def test_install_hook_reconciles_enabled_state_and_loaded_revision(
        scenario, profile_factory, monkeypatch):
    rendered = profile_factory.render("personal")
    home = Path.home()
    destination = home / "Library/LaunchAgents/com.arthur.repo-refresh.plist"
    destination.parent.mkdir(parents=True)
    template = ROOT / "home/private_Library/private_LaunchAgents/com.arthur.repo-refresh.plist.tmpl"
    destination.write_text(profile_factory.chezmoi(
        rendered.config, "execute-template", "--file", str(template)))
    revision = plistlib.loads(destination.read_bytes())[
        "EnvironmentVariables"]["REPO_REFRESH_AGENT_REVISION"]
    hook = profile_factory.render_hook(rendered.config, "personal",
                                      "run_after_25-ensure-repo-refresh.sh.tmpl", "repo-refresh")
    fake_bin = home / "fake-bin"
    fake_bin.mkdir()
    service = home / "fake-service"
    service.mkdir()
    for name, contents in {
        "uname": "#!/bin/sh\necho Darwin\n",
        "plutil": "#!/bin/sh\nexit 0\n",
        "launchctl": """#!/bin/sh
set -eu
dir="$TEST_AGENT_DIR"
assert_refresh_locked() {
  python3 - "$TEST_AGENT_LOCK" <<'PYLOCK'
import fcntl
import sys

with open(sys.argv[1], "a") as lock:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        pass
    else:
        raise SystemExit("launchctl transition ran without a held refresh lock")
PYLOCK
}
case "$1" in
  print)
    test -e "$dir/loaded" || exit 3
    printf 'REPO_REFRESH_AGENT_REVISION => %s\n' "$(cat "$dir/revision")"
    ;;
  enable)
    rm -f "$dir/disabled"
    printf 'enable\n' >> "$dir/actions"
    ;;
  disable)
    touch "$dir/disabled"
    printf 'disable\n' >> "$dir/actions"
    ;;
  bootstrap)
    test ! -e "$dir/disabled" || exit 10
    if test -e "$dir/restarting"; then
      assert_refresh_locked
      rm "$dir/restarting"
    fi
    touch "$dir/loaded"
    printf '%s\n' "$TEST_DESIRED_REVISION" > "$dir/revision"
    printf 'bootstrap\n' >> "$dir/actions"
    ;;
  bootout)
    assert_refresh_locked
    touch "$dir/restarting"
    rm -f "$dir/loaded"
    printf 'bootout\n' >> "$dir/actions"
    ;;
  *)
    exit 97
    ;;
esac
""",
    }.items():
        command = fake_bin / name
        command.write_text(contents)
        command.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake_bin) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("TEST_AGENT_DIR", str(service))
    monkeypatch.setenv("TEST_DESIRED_REVISION", revision)
    monkeypatch.setenv("TEST_AGENT_LOCK", str(home / ".local/state/repo-refresh/run.lock"))
    config = home / ".config/repo-refresh/config.json"
    config.parent.mkdir(parents=True)
    marker = home / "Library/Caches/chezmoi/com.arthur.repo-refresh.sha256"
    root = home / "fresh-repository-root"

    def apply(enabled):
        config.write_text(json.dumps({"enabled": enabled, "root": str(root)}))
        return subprocess.run(["sh", str(hook)], capture_output=True, text=True)

    # Disabled applies must not create the repository root or load the service.
    assert not root.exists()
    assert apply(False).returncode == 0
    assert not root.exists()
    assert (service / "disabled").is_file()
    assert not (service / "loaded").exists()
    assert not marker.exists()

    # Fresh installs create the configured root before loading the service.
    assert apply(True).returncode == 0
    assert root.is_dir()
    assert apply(True).returncode == 0
    assert not (service / "disabled").exists()
    assert (service / "loaded").is_file()
    assert marker.read_text().strip() == hashlib.sha256(destination.read_bytes()).hexdigest()

    # A running transaction blocks a restart rather than being terminated.
    (service / "revision").write_text("old-launchagent-definition\n")
    lock = home / ".local/state/repo-refresh/run.lock"
    lock.parent.mkdir(parents=True)
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        blocked = apply(True)
        assert blocked.returncode == 1
        assert "running refresh" in blocked.stderr
        assert (service / "loaded").exists()
    assert apply(True).returncode == 0

    # Disabling persists immediately, but never interrupts an active refresh.
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        blocked = apply(False)
        assert blocked.returncode == 1
        assert (service / "disabled").exists()
        assert (service / "loaded").exists()
    assert apply(False).returncode == 0
    assert apply(False).returncode == 0
    assert not (service / "loaded").exists()
    assert (service / "disabled").exists()
    assert not marker.exists()
    assert (service / "actions").read_text().splitlines() == [
        "disable", "enable", "bootstrap", "enable", "enable", "enable",
        "bootout", "bootstrap", "disable", "disable", "bootout", "disable",
    ]


@pytest.mark.skipif(sys.platform != "darwin" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="Real launchd tests are restricted to ephemeral macOS CI")
def test_real_launchd_executes_installed_updater(scenario, profile_factory):
    rendered = profile_factory.render("personal")
    home = Path.home()
    subprocess.run(["chezmoi", "--source", str(ROOT), "--config", str(rendered.config),
                    "--destination", str(home), "apply", "--exclude", "scripts", "--force"],
                   check=True, capture_output=True)
    (scenario.repo.parent / "repo-refresh").mkdir()
    if CLI.is_file():
        (scenario.repo.parent / "repo-refresh/repo-refresh").write_bytes(CLI.read_bytes())
    (home / ".config/repo-refresh/config.json").write_text(scenario.config.read_text())
    plist = home / "Library/LaunchAgents/com.arthur.repo-refresh.plist"
    payload = plistlib.loads(plist.read_bytes())
    payload["Label"] += ".test-" + str(os.getpid())
    payload["StartInterval"] = 2  # Exercise a real periodic tick without waiting a minute.
    # The production environment is tested, with synthetic Git identity/config only.
    payload["EnvironmentVariables"].update({key: os.environ[key] for key in (
        "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM",
    )})
    plist.write_bytes(plistlib.dumps(payload))
    (home / "Library/Logs").mkdir(parents=True, exist_ok=True)
    domain = f"gui/{os.getuid()}"
    git(scenario.repo, "switch", "-c", "feature")
    (scenario.repo / "tracked.txt").write_text("scheduler feature\n")
    git(scenario.repo, "add", ".")
    git(scenario.repo, "commit", "-m", "Scheduler feature")
    git(scenario.repo, "switch", "main")
    scenario.advance()
    try:
        subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True, capture_output=True)
        deadline = time.monotonic() + 30
        status = home / ".local/state/repo-refresh/status.json"
        if not CLI.is_file():
            # Public CI has no access to the separately distributed dependency.
            # Verify real launchd invocation and a safe failure on two ticks.
            errors = Path(payload["StandardErrorPath"])
            while time.monotonic() < deadline:
                if errors.exists() and errors.read_text().count("Install the repo-refresh checkout") >= 2:
                    break
                time.sleep(0.2)
            assert errors.read_text().count("Install the repo-refresh checkout") >= 2
            assert not status.exists()
            assert not (scenario.repo / "upstream.txt").exists()
            return
        while not status.exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert status.exists()
        assert (scenario.repo / "upstream.txt").exists()
        assert git(scenario.repo, "branch", "--show-current") == "main"
        assert json.loads(status.read_text())["repositories"][0]["branches"][0]["state"] == "rebased"
        # Real launchd exposes the loaded generation used by the install hook.
        loaded = subprocess.run(["launchctl", "print", f"{domain}/{payload['Label']}"],
                                check=True, capture_output=True, text=True)
        revision = payload["EnvironmentVariables"]["REPO_REFRESH_AGENT_REVISION"]
        assert f"REPO_REFRESH_AGENT_REVISION => {revision}" in loaded.stdout
        (scenario.upstream / "tracked.txt").write_text("periodic update\n")
        git(scenario.upstream, "add", ".")
        git(scenario.upstream, "commit", "-m", "Periodic tick")
        git(scenario.upstream, "push", "origin", "HEAD")
        target = git(scenario.upstream, "rev-parse", "HEAD")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            outcomes = json.loads(status.read_text())["repositories"]
            if outcomes and outcomes[0].get("commit") == target:
                break
            time.sleep(0.2)
        assert (scenario.repo / "tracked.txt").read_text() == "periodic update\n"
        assert git(scenario.repo, "branch", "--show-current") == "main"
        branch = json.loads(status.read_text())["repositories"][0]["branches"][0]
        assert branch["state"] == "conflicts"
        assert git(Path(branch["worktree"]), "ls-files", "--unmerged")
    finally:
        subprocess.run(["launchctl", "bootout", f"{domain}/{payload['Label']}"], capture_output=True)


def test_private_dependency_install_is_atomic_and_offline_safe(scenario, profile_factory, monkeypatch):
    template = "run_before_23-install-repo-refresh.sh.tmpl"
    rendered = profile_factory.render("personal")
    hook = profile_factory.render_hook(rendered.config, "personal", template, "dependency")
    foreign = profile_factory.chezmoi(
        rendered.config, "--override-data", json.dumps({"githubUsername": "someone-else"}),
        "execute-template", "--file", str(ROOT / "home" / template))
    assert "git@" not in foreign
    # Substitute a disposable repository for the private upstream.
    program = b"print('offline fixture')"
    (scenario.upstream / "repo-refresh").write_bytes(program)
    git(scenario.upstream, "add", "repo-refresh")
    git(scenario.upstream, "commit", "-m", "Fixture")
    revision = git(scenario.upstream, "rev-parse", "HEAD")
    digest = hashlib.sha256(program).hexdigest()
    script = re.sub(r"revision=[a-f0-9]{40}", "revision=" + revision, hook.read_text())
    script = re.sub(r"digest=[a-f0-9]{64}", "digest=" + digest, script)
    script = script.replace("git@github.com:ArthurZakirov/repo-refresh.git", str(scenario.upstream))
    script = script.replace('[ "$(uname -s)" = Darwin ] || exit 0', '')
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    command = ["sh", str(hook)]
    hook.write_text(script)
    subprocess.run(command, check=True)
    target = Path.home() / ".local/lib/repo-refresh" / digest
    assert target.read_bytes() == program
    inode = target.stat().st_ino
    offline = script.replace(str(scenario.upstream), "/missing/private.git")
    hook.write_text(offline)
    subprocess.run(command, check=True)
    assert target.stat().st_ino == inode
    for invalid in (offline, script):
        hook.write_text(invalid.replace(digest, "0" * 64))
        assert subprocess.run(command).returncode != 0
        assert target.read_bytes() == program
        assert list(target.parent.iterdir()) == [target]
