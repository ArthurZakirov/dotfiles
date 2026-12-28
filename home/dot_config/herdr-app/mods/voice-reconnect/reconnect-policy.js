export function reconnectAction(staleLogin, state) {
  if (!staleLogin) return "forward";
  return state === "idle" ? "prepare" : "wait";
}

export function verifiedResumeThread(shell, screen, threads) {
  if (!["zsh", "bash", "fish"].includes(shell)) return null;
  const match = [...screen.matchAll(/To continue this session, run:\s+codex resume ([a-f0-9-]{36})\b/g)].pop();
  return match && threads.has(match[1]) ? match[1] : null;
}
