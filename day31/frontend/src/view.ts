import type { BriefSuccess } from "@day31/shared";

const FIELDS = ["summary", "lighting", "location", "model"] as const;

export function renderPlan(container: HTMLElement, result: BriefSuccess): void {
  for (const field of FIELDS) {
    const text = field === "model" ? result.model : result.plan[field];
    setText(container, field, text);
  }
  const list = container.querySelector('[data-field="shots"]');
  if (list) {
    list.replaceChildren();
    for (const shot of result.plan.shots) {
      const item = document.createElement("li");
      const title = document.createElement("h3");
      title.textContent = shot.title;
      const framing = document.createElement("p");
      framing.className = "framing";
      framing.textContent = shot.framing;
      const note = document.createElement("p");
      note.className = "note";
      note.textContent = shot.note;
      item.append(title, framing, note);
      list.append(item);
    }
  }
  container.hidden = false;
}

export function clearPlan(container: HTMLElement): void {
  container.hidden = true;
  for (const field of FIELDS) setText(container, field, "");
  const list = container.querySelector('[data-field="shots"]');
  if (list) list.replaceChildren();
}

function setText(root: ParentNode, field: string, text: string): void {
  const node = root.querySelector(`[data-field="${field}"]`);
  if (node) node.textContent = text;
}
