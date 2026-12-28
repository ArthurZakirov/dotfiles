import { View, div } from "gpui-kit";
import { checking, exec, focused, hc, home, nextCommand, notify, run } from "herdr";

import { reconnectAction, verifiedResumeThread } from "./reconnect-policy.js";

async function loadTerminal(id) {
  return JSON.parse((await hc(["get", id, "--json"])).stdout);
}

function sendF8IfFocused(id) {
  if (id && focused()?.terminal === id) run("terminal.send_key", { terminal: id, keys: "f8" });
}

function auditId(output) {
  return output.match(/^\s*asid = (\d+)$/m)?.[1];
}

async function hasStaleVoiceLogin(fg) {
  if (fg?.argv?.[0] !== home() + "/.local/share/codex-voice/bin/codex" ||
      !Number.isInteger(fg.pid)) return false;

  const voiceAuditId = auditId((await exec("/bin/launchctl", ["print", "pid/" + fg.pid])).stdout);
  const currentAuditId = auditId((await exec("/bin/sh", ["-c", "/bin/launchctl print pid/$$"])).stdout);
  if (!voiceAuditId || !currentAuditId) throw new Error("Missing login identity");
  return voiceAuditId !== currentAuditId;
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
        await this.start(focused()?.terminal);
      }
    });
    cx.timer.every(1000, cx => {
      if (!this.pending || this.busy) return;
      const request = this.pending;
      this.busy = true;
      cx.spawn(() => this.pollExit(request));
    });
  }

  async pollExit(request) {
    try {
      await this.checkExit(request);
    } catch {
      if (this.pending === request) {
        this.pending = null;
        warning("Couldn’t verify the exit. Use the resume command printed by Codex in a fresh Voice tab.");
      }
    } finally {
      this.busy = false;
    }
  }

  async start(id) {
    this.pending = null;
    try {
      await this.prepare(id);
    } catch {
      if (focused()?.terminal === id) {
        warning("Couldn’t verify this Voice session. Retry ⌘E or resume the chat in a fresh Voice tab.");
      }
    }
  }

  async prepare(id) {
    if (!/^t[a-zA-Z0-9]+$/.test(id ?? "")) return sendF8IfFocused(id);
    const info = await loadTerminal(id);
    const fg = info.foreground;

    const action = reconnectAction(await hasStaleVoiceLogin(fg), info.status?.state);
    if (action === "forward") return sendF8IfFocused(id);
    if (focused()?.terminal !== id) return;

    if (action === "wait") {
      warning("Mac login changed. Wait for this chat to finish, then press ⌘E again.");
      return;
    }
    const files = await exec("/usr/sbin/lsof", ["-nP", "-p", String(fg.pid), "-Fn"]);
    const threads = new Set(files.stdout.split("\n").map(line =>
      line.match(/\/rollout-.*-([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\.jsonl$/)?.[1]).filter(Boolean));
    if (focused()?.terminal !== id) return;
    if (files.code !== 0 || !threads.size) {
      warning("Mac login changed. Couldn’t verify this chat’s ID. Save your draft, exit normally and use the printed resume command in a fresh tab.");
      return;
    }

    this.pending = { id, pid: fg.pid, cwd: fg.cwd, threads, until: Date.now() + 90000 };
    warning("Mac login changed. Save any draft, then press Ctrl+D at the empty prompt within 90 seconds. Voice will reopen this chat in a fresh tab. Switching tabs cancels.");
  }

  isCurrent(request) {
    if (this.pending !== request) return false;
    if (focused()?.terminal !== request.id) {
      this.pending = null;
      return false;
    }
    if (Date.now() >= request.until) {
      this.pending = null;
      warning("Voice reconnect timed out. Press ⌘E in Voice to retry. If you already exited, use the printed resume command in a fresh tab.");
      return false;
    }
    return true;
  }

  async checkExit(request) {
    if (!this.isCurrent(request)) return;
    const { id, pid, cwd, threads } = request;
    const info = await loadTerminal(id);
    if (!this.isCurrent(request) || !info.foreground || info.foreground.pid === pid) return;

    const screen = JSON.parse((await hc(["read", id, "--json"])).stdout).text;
    const thread = verifiedResumeThread(info.foreground.name, screen, threads);
    if (!this.isCurrent(request)) return;
    if (!thread) {
      this.pending = null;
      warning("Couldn’t match this chat. In a new tab run codex voice resume with the session ID printed by Codex.");
      return;
    }
    run("tab.new", { folder: cwd, argv: [home() + "/.local/bin/codex-voice", "resume", thread] });
    this.pending = null;
  }

  render() {
    return div();
  }
}
