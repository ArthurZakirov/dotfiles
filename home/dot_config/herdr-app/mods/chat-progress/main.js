import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { focused, home, readTextFile, run, settings, theme } from "herdr";

const markers = { done: "✓", active: "▶", blocked: "!", pending: "○", review: "◇" };

async function loadPlan(id) {
  try {
    return await readTextFile(home() + "/.local/share/codex-plans/" + id + ".current") ?? "";
  } catch {
    return null;
  }
}

export default class ChatProgress extends View {
  init(_props, cx) {
    this.refresh(cx);
    cx.timer.every(1000, cx => this.refresh(cx));
  }

  refresh(cx) {
    const id = focused()?.terminal;
    if (!/^t[a-zA-Z0-9]+$/.test(id ?? "")) {
      this.update(undefined, "", cx);
      return;
    }
    if (this.busy) return;
    this.busy = true;
    cx.spawn(async cx => {
      const text = await loadPlan(id);
      this.busy = false;
      if (focused()?.terminal === id) this.update(id, text, cx);
    });
  }

  update(id, text, cx) {
    const size = settings().font_size ?? 14;
    if (id === this.id && text === this.text && size === this.size) return;
    this.size = size;
    this.id = id;
    this.text = text;
    const count = (text ?? "").trim().split("\n").filter(Boolean).length;
    const rowHeight = Math.ceil(size * 1.5) + 3;
    const header = rowHeight + 21;
    const px = text === null ? header : count ? header + Math.min(12, Math.ceil(count / 2)) * rowHeight : 1;
    if (px !== this.height) {
      run("layout.resize", { id: "conversation-progress", px });
      this.height = px;
    }
    cx.notify();
  }

  render() {
    const t = theme();
    const text = focused()?.terminal === this.id ? this.text : "";
    if (text === null) return div().p(8).text_color(t.blocked)
      .child("Couldn’t load this checklist. Check plan file access. Retrying automatically.");
    const rows = (text || "").trim().split("\n").filter(Boolean).map(line => line.split("\t"));
    if (!rows.length) return div();
    const count = state => rows.filter(([s]) => s === state).length;
    const heading = "This chat   " + count("done") + "/" + rows.length +
      (count("blocked") ? "   " + count("blocked") + " blocked" : "");
    const priority = ["active", "blocked", "review", "pending", "done"];
    rows.sort(([a], [b]) => priority.indexOf(a) - priority.indexOf(b));
    const middle = Math.ceil(rows.length / 2);
    const column = items => v_flex().flex_1().min_w(0).gap(3)
      .children(items.map(([state, name]) => div()
        .text_color(state === "blocked" ? t.blocked : state === "active" ? t.accent :
          state === "done" ? t.dim : t.foreground)
        .child(markers[state] + "  " + (state === "review" ? "Review · " : "") + name)));
    return v_flex().size_full().p(8).gap(5).text_size(this.size)
      .child(div().font_semibold().text_color(t.foreground).child(heading))
      .child(h_flex().id("chat-tasks-" + this.id).flex_1().min_h(0).gap(16).overflow_y_scrollbar()
        .children([column(rows.slice(0, middle)), column(rows.slice(middle))]));
  }
}
