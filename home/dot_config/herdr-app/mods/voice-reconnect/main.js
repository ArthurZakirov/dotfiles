import { View, div } from "gpui-kit";
import { checking, exec, focused, hc, home, nextCommand, notify, run } from "herdr";

async function terminal(id) {
  return JSON.parse((await hc(["get", id, "--json"])).stdout);
}

function forward(id) {
  if (id && focused()?.terminal === id) run("terminal.send_key", { terminal: id, keys: "f8" });
}

function auditId(output) {
  return output.match(/^\s*asid = (\d+)$/m)?.[1];
}

async function staleVoice(fg) {
  if (fg?.argv?.[0] !== home() + "/.local/share/codex-voice/bin/codex" ||
      !Number.isInteger(fg.pid)) return false;

  const old = auditId((await exec("/bin/launchctl", ["print", "pid/" + fg.pid])).stdout);
  const current = auditId((await exec("/bin/sh", ["-c", "/bin/launchctl print pid/$$"])).stdout);
  return old && current && old !== current;
}

function warning(body) {
  notify({ title: "Voice reconnect", body, level: "warning", timeout: 12000 });
}

export default class VoiceReconnect extends View {
  init(_props, cx) {
    if (checking()) return;
    cx.spawn(async () => {
      for (;;) {
        if (await nextCommand() !== "start") continue;
        const id = focused()?.terminal;
        try {
          await this.start(id);
        } catch {
          forward(id);
        }
      }
    });
    cx.timer.every(1000, cx => {
      if (!this.pending || this.busy) return;
      this.busy = true;
      cx.spawn(async () => {
        try {
          await this.checkExit(this.pending);
        } catch {
          this.pending = null;
          warning("Couldn’t verify the exit. Use the resume command printed by Codex in a fresh Voice tab.");
        } finally {
          this.busy = false;
        }
      });
    });
  }

  async start(id) {
    if (!/^t[a-zA-Z0-9]+$/.test(id ?? "")) return forward(id);
    const info = await terminal(id);
    const fg = info.foreground;
    if (!await staleVoice(fg)) return forward(id);
    if (focused()?.terminal !== id) return;

    if (info.status?.state !== "idle") {
      warning("Mac login changed. Wait for this chat to finish, then press ⌘E again.");
      return;
    }
    const files = await exec("/usr/sbin/lsof", ["-nP", "-p", String(fg.pid), "-Fn"]);
    const threads = new Set(files.stdout.split("\n").map(line =>
      line.match(/\/rollout-.*-([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\.jsonl$/)?.[1]).filter(Boolean));
    if (focused()?.terminal !== id) return;
    if (!threads.size) return forward(id);

    this.pending = { id, pid: fg.pid, cwd: fg.cwd, threads, until: Date.now() + 90000 };
    warning("Mac login changed. Save any draft, then press Ctrl+D at the empty prompt within 90 seconds. Voice will reopen this chat in a fresh tab. Switching tabs cancels.");
  }

  async checkExit(request) {
    const { id, pid, cwd, threads, until } = request;
    if (focused()?.terminal !== id || Date.now() > until) {
      this.pending = null;
      return;
    }
    const info = await terminal(id);
    if (info.foreground?.pid === pid || !info.foreground) return;
    if (this.pending !== request) return;
    this.pending = null;

    const screen = JSON.parse((await hc(["read", id, "--json"])).stdout).text;
    const match = [...screen.matchAll(/To continue this session, run:\s+codex resume ([a-f0-9-]{36})\b/g)].pop();
    if (focused()?.terminal !== id) return;
    if (!match || !threads.has(match[1]) || !["zsh", "bash", "fish"].includes(info.foreground.name)) {
      warning("Couldn’t match this chat. In a new tab run codex voice resume with the session ID printed by Codex.");
      return;
    }
    run("tab.new", { folder: cwd, argv: [home() + "/.local/bin/codex-voice", "resume", match[1]] });
  }

  render() {
    return div();
  }
}
