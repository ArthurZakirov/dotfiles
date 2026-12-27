import { View, div } from "gpui-kit";
import { v_flex } from "gpui-base";
import { focused, home, readTextFile, theme } from "herdr";

const markers = { done: "✓", active: "▶", blocked: "!", pending: "○", review: "◇" };

export default class ChatProgress extends View {
  init(_props, cx) {
    this.refresh(cx);
    cx.timer.every(1000, cx => this.refresh(cx));
  }

  refresh(cx) {
    const id = focused()?.terminal;
    if (!/^t[a-zA-Z0-9]+$/.test(id ?? "") || this.busy) return;
    this.busy = true;
    cx.spawn(async cx => {
      let text = "";
      try {
        text = await readTextFile(home() + "/.local/share/codex-plans/" + id + ".current") ?? "";
      } catch {
        text = "";
      } finally {
        this.busy = false;
      }
      if (focused()?.terminal !== id || (id === this.id && text === this.text)) return;
      this.id = id;
      this.text = text;
      cx.notify();
    });
  }

  render() {
    const t = theme();
    const text = focused()?.terminal === this.id ? this.text : "";
    const rows = (text || "").trim().split("\n").filter(Boolean).map(line => line.split("\t"));
    const count = state => rows.filter(([s]) => s === state).length;
    const heading = rows.length ? "This chat   " + count("done") + "/" + rows.length +
      (count("blocked") ? "   " + count("blocked") + " blocked" : "") : "No checklist in this tab";
    const priority = ["active", "blocked", "review", "pending", "done"];
    rows.sort(([a], [b]) => priority.indexOf(a) - priority.indexOf(b));
    return v_flex().size_full().p(10).gap(6).text_size(13)
      .child(div().font_semibold().text_color(t.foreground).child(heading))
      .child(v_flex().id("chat-tasks-" + this.id).flex_1().min_h(0).gap(5).overflow_y_scrollbar()
        .children(rows.map(([state, name]) => div()
          .text_color(state === "blocked" ? t.blocked : state === "active" ? t.accent :
            state === "done" ? t.dim : t.foreground)
          .child(markers[state] + "  " + (state === "review" ? "Review · " : "") + name))));
  }
}
