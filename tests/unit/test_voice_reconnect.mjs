import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const policy = readFileSync(new URL("../../home/dot_config/herdr-app/mods/voice-reconnect/reconnect-policy.js", import.meta.url), "utf8").replaceAll("export function", "function");
const code = policy + "\n" + readFileSync(new URL("../../home/dot_config/herdr-app/mods/voice-reconnect/main.js", import.meta.url), "utf8")
  .replace(/^import .*$/gm, "").replace("export default class", "class");
const thread = "11223344-1234-1234-1234-123456789abc";

function fixture() {
  const calls = [];
  const state = {
    terminal: "t5", login: 2, status: { state: "idle" },
    foreground: { pid: 7, argv: ["/home/.local/share/codex-voice/bin/codex"], cwd: "/work" },
    text: "To continue this session, run:\n  codex resume " + thread,
  };
  const mod = runInNewContext(code + "\nnew VoiceReconnect()", {
    View: class {}, focused: () => state, home: () => "/home",
    run: (...args) => calls.push(args), notify: n => calls.push(["warning", n.body]),
    hc: async ([operation]) => {
      await state.onRead?.(operation);
      return { stdout: JSON.stringify(state) };
    },
    exec: async path => ({ code: path.endsWith("lsof") ? state.fileCode ?? 0 : 0, stdout: path.endsWith("lsof") ? "/rollout-date-" + thread + ".jsonl" :
      "  asid = " + (path.endsWith("sh") ? state.login : 1) }),
  });
  return { calls, state, mod };
}

test("current login and ordinary terminals get one F8", async () => {
  const { calls, state, mod } = fixture();
  state.login = 1;
  await mod.start("t5");
  state.foreground = { name: "zsh" };
  await mod.start("t5");
  assert.deepEqual(calls.map(([cmd, args]) => [cmd, args.keys]), Array(2).fill(["terminal.send_key", "f8"]));
});

test("only resume after a normal exit with a matching rollout", async () => {
  const { calls, state, mod } = fixture();
  await mod.start("t5");
  await mod.checkExit(mod.pending);
  assert.deepEqual(calls.map(c => c[0]), ["warning"]);
  state.foreground = { pid: 8, name: "zsh" };
  await mod.checkExit(mod.pending);
  assert.equal(calls[1][0], "tab.new");
  assert.deepEqual(Array.from(calls[1][1].argv), ["/home/.local/bin/codex-voice", "resume", thread]);
  assert.equal(mod.pending, null);
});

for (const reason of ["busy", "switch", "mismatch", "timeout"]) {
  test("no handoff on " + reason, async () => {
    const { calls, state, mod } = fixture();
    if (reason === "busy") state.status.state = "working";
    await mod.start("t5");
    if (reason === "switch") state.terminal = "t6";
    if (reason === "mismatch") state.text = state.text.replace("11223344", "11223345");
    if (reason === "timeout") mod.pending.until = 0;
    state.foreground = { name: "zsh", pid: 8 };
    if (mod.pending) await mod.checkExit(mod.pending);
    if (reason === "mismatch" || reason === "timeout") {
      assert.match(calls.at(-1)[1], /codex-voice resume and select this chat by title/);
      assert.ok(!calls.at(-1)[1].includes(thread));
    }
    assert.ok(!mod.pending);
    assert.ok(calls.every(c => c[0] === "warning"));
  });
}

for (const stage of ["get", "read"]) {
  test("timeout during " + stage + " warns without reopening", async () => {
    const { state, mod, calls } = fixture();
    await mod.start("t5");
    state.foreground = { pid: 8, name: "zsh" };
    state.onRead = op => { if (op === stage) mod.pending.until = 0; };
    await mod.pollExit(mod.pending);
    assert.equal(mod.pending, null);
    assert.match(calls.at(-1)[1], /timed out/);
    assert.ok(calls.every(([name]) => name === "warning"));
  });
}

test("a late failure cannot clear the new request", async () => {
  const { state, mod, calls } = fixture();
  await mod.start("t5");
  const next = { ...mod.pending };
  state.onRead = () => {
    mod.pending = next;
    throw new Error("old check failed");
  };
  await mod.pollExit(mod.pending);
  assert.equal(mod.pending, next);
  assert.equal(calls.length, 1);
});

test("unverified chat and failed terminal lookup warn without sending F8", async () => {
  const { state, mod, calls } = fixture();
  state.fileCode = 1;
  await mod.start("t5");
  state.onRead = () => { throw new Error("terminal unavailable"); };
  await mod.start("t5");
  assert.equal(mod.pending, null);
  assert.deepEqual(calls.map(([name]) => name), ["warning", "warning"]);
});
