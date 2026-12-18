import {
  FRAMING_LABELS,
  PRESET_LABELS,
  ROLE_LABELS,
  cameraChip,
  horizontalFovDeg,
  kelvinCss,
  progressText,
  type AssistantClient,
  type Brief,
  type FramingKind,
  type LightPreset,
  type ShootPlan,
} from "@day35/shared";

const PRESETS: LightPreset[] = ["original", "golden_hour", "cool_daylight", "dramatic_studio"];

export interface DirectorState {
  briefs: Brief[];
  briefId: string | null;
  plan: ShootPlan | null;
  selectedId: string | null;
  busy: boolean;
  notice: string;
}

export function renderDirector(root: HTMLElement, state: DirectorState): void {
  const brief = state.briefs.find((item) => item.id === state.briefId) ?? null;
  ensureChrome(root);
  text(root, "title", brief ? brief.title : "Режиссёрский план");
  text(root, "notice", state.notice);
  const chip = root.querySelector<HTMLElement>("[data-field=camera]");
  if (chip) {
    chip.textContent = state.plan ? cameraChip(state.plan.camera) : "";
    chip.hidden = !state.plan;
  }
  const badge = root.querySelector<HTMLElement>("[data-field=mode]");
  if (badge) {
    badge.hidden = !state.plan?.degraded;
    badge.textContent = "Резервный режим";
  }
  syncPresets(root, state);
  syncPicker(root, state, brief);
  syncStage(root, state);
  syncInspector(root, state);
  syncStory(root, state);
  syncCall(root, brief, state);
  root.querySelectorAll<HTMLButtonElement>("button").forEach((button) => {
    if (button.dataset.action === "shot" || button.dataset.preset || button.dataset.openBrief) {
      button.disabled = state.busy;
    }
  });
}

export function mountDirector(root: HTMLElement, client: AssistantClient): { open: (id: string) => void; refresh: () => Promise<void> } {
  const state: DirectorState = { briefs: [], briefId: null, plan: null, selectedId: null, busy: false, notice: "Выберите бриф: кнопка «План и свет» на карточке." };
  const draw = () => renderDirector(root, state);

  const loadBriefs = async (): Promise<void> => {
    const list = await client.listBriefs();
    if (list.ok) state.briefs = list.briefs;
  };

  root.addEventListener("pointerover", (event) => {
    const lamp = (event.target as HTMLElement | null)?.closest<HTMLElement>("[data-lamp]");
    const id = lamp?.dataset.lamp;
    if (!id || id === state.selectedId || !state.plan) return;
    state.selectedId = id;
    draw();
  });

  root.addEventListener("click", (event) => {
    const target = event.target as HTMLElement | null;
    if (!target) return;
    const presetButton = target.closest<HTMLButtonElement>("[data-preset]");
    const shotButton = target.closest<HTMLButtonElement>("[data-shot]");
    const lamp = target.closest<HTMLElement>("[data-lamp]");
    const open = target.closest<HTMLButtonElement>("[data-open-brief]");
    const action = target.closest<HTMLButtonElement>("[data-action]");
    if (presetButton?.dataset.preset && state.briefId) {
      void applyPreset(presetButton.dataset.preset as LightPreset);
      return;
    }
    if (shotButton?.dataset.shot && state.plan && state.briefId) {
      const shot = state.plan.storyboard.find((item) => item.id === shotButton.dataset.shot);
      if (shot) void toggleShot(shot.id, !shot.done);
      return;
    }
    if (lamp?.dataset.lamp) {
      state.selectedId = lamp.dataset.lamp;
      draw();
      return;
    }
    if (open?.dataset.openBrief) {
      void openBrief(open.dataset.openBrief);
      return;
    }
    if (action?.dataset.action === "copy") void copyCaption();
    if (action?.dataset.action === "print") printSheet();
  });

  async function openBrief(id: string): Promise<void> {
    state.briefId = id;
    state.busy = true;
    state.notice = "Собираю свет...";
    draw();
    await loadBriefs();
    const existing = await client.getShootPlan(id);
    if (!existing.ok) {
      state.plan = null;
      state.busy = false;
      state.notice = existing.error;
      draw();
      return;
    }
    if (existing.plan) {
      state.plan = existing.plan;
    } else {
      const created = await client.createShootPlan(id, "original");
      if (!created.ok || !created.plan) {
        state.plan = null;
        state.busy = false;
        state.notice = created.ok ? "План не собрался" : created.error;
        draw();
        return;
      }
      state.plan = created.plan;
    }
    state.selectedId = state.plan.lightingSetup.sources[0]?.id ?? null;
    state.busy = false;
    state.notice = state.plan.degraded ? "Резервный режим: план собран по полям брифа, без модели." : "План собрала модель.";
    draw();
  }

  async function applyPreset(preset: LightPreset): Promise<void> {
    if (!state.briefId) return;
    state.busy = true;
    state.notice = `Перестраиваю свет: ${PRESET_LABELS[preset]}...`;
    draw();
    const created = await client.createShootPlan(state.briefId, preset);
    state.busy = false;
    if (!created.ok) {
      state.notice = created.error;
      draw();
      return;
    }
    state.plan = created.plan;
    if (!state.plan.lightingSetup.sources.some((source) => source.id === state.selectedId)) {
      state.selectedId = state.plan.lightingSetup.sources[0]?.id ?? null;
    }
    state.notice = created.cached ? "Этот пресет уже был собран, показываю сохранённый." : state.plan.degraded ? "Резервный режим: свет пересчитан по полям брифа." : "Модель пересобрала план под новый свет.";
    draw();
  }

  async function toggleShot(shotId: string, done: boolean): Promise<void> {
    if (!state.briefId) return;
    const updated = await client.markShot(state.briefId, shotId, done);
    if (!updated.ok) {
      state.notice = updated.error;
      draw();
      return;
    }
    state.plan = updated.plan;
    state.notice = done ? "Кадр отмечен: снято." : "Отметка «Снято» снята.";
    draw();
  }

  async function copyCaption(): Promise<void> {
    const caption = state.plan?.callSheet.vkPromoCaption;
    if (!caption) return;
    try {
      await navigator.clipboard.writeText(caption);
      state.notice = "Анонс скопирован.";
    } catch {
      state.notice = caption;
    }
    draw();
  }

  function printSheet(): void {
    const brief = state.briefs.find((item) => item.id === state.briefId);
    if (!brief || !state.plan) return;
    openCallSheet(brief, state.plan);
    state.notice = "Вызывной лист открыт для печати. Если окно не появилось, файл HTML скачается.";
    draw();
  }

  return {
    open: (id: string) => void openBrief(id),
    refresh: async () => {
      await loadBriefs();
      draw();
    },
  };
}

export function callSheetHtml(brief: Brief, plan: ShootPlan): string {
  const rows = plan.timeline.map((block) => `<tr><td>${esc(String(block.startMin))}-${esc(String(block.endMin))} мин</td><td>${esc(block.label)}</td><td>${esc(kindLabel(block.kind))}</td></tr>`).join("");
  const checks = plan.callSheet.checklist.map((item) => `<li>${esc(item)}</li>`).join("");
  const shots = plan.storyboard.map((shot) => `<li>${esc(shot.title)} · ${esc(FRAMING_LABELS[shot.framing])} · ${shot.lensMm} мм · ${shot.durationMin} мин${shot.done ? " · снято" : ""}</li>`).join("");
  return `<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <title>Вызывной лист: ${esc(brief.title)}</title>
  <style>
    body { font-family: Georgia, serif; color: #1c1612; margin: 32px; }
    h1 { font-weight: 500; margin-bottom: 0; }
    h2 { font-size: 1rem; letter-spacing: 0.08em; text-transform: uppercase; margin-top: 28px; }
    table { border-collapse: collapse; width: 100%; }
    td { border-top: 1px solid #e4d3bc; padding: 6px 8px; vertical-align: top; }
    ul { padding-left: 18px; }
    .meta { color: #6d5c4c; }
    @media print { body { margin: 12mm; } }
  </style>
</head>
<body>
  <p class="meta">Вызывной лист · ${esc(PRESET_LABELS[plan.preset])} · ${esc(cameraChip(plan.camera))}</p>
  <h1>${esc(brief.title)}</h1>
  <p>${esc(brief.idea)}</p>
  <p>${esc(brief.location || "локация не указана")} · ${esc(brief.mood || "настроение не указано")} · ${brief.people} чел.</p>
  <h2>Тайминг</h2>
  <table>${rows}</table>
  <h2>Кадры</h2>
  <ul>${shots}</ul>
  <h2>С собой</h2>
  <ul>${checks}</ul>
  <h2>План Б</h2>
  <p>${esc(plan.callSheet.backupPlan)}</p>
  <h2>Анонс для ВК</h2>
  <p>${esc(plan.callSheet.vkPromoCaption)}</p>
</body>
</html>`;
}

export function openCallSheet(brief: Brief, plan: ShootPlan): void {
  const html = callSheetHtml(brief, plan);
  const blob = new Blob([html], { type: "text/html;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const win = window.open(url, "_blank", "noopener");
  if (win) {
    win.addEventListener("load", () => {
      win.focus();
      win.print();
    });
  }
  const link = document.createElement("a");
  link.href = url;
  link.download = `vyzov-${brief.id}.html`;
  link.click();
}

function ensureChrome(root: HTMLElement): void {
  if (root.dataset.ready === "1") return;
  root.className = "director";
  root.innerHTML = `
    <div class="director-bar">
      <div>
        <p class="sheet">Режиссёрский план</p>
        <h2 data-field="title"></h2>
      </div>
      <div class="preset-row" data-field="presets"></div>
      <p class="camera-chip" data-field="camera"></p>
      <p class="mode-badge" data-field="mode" hidden></p>
      <p class="director-note" data-field="notice"></p>
    </div>
    <div class="picker" data-field="picker"></div>
    <div class="director-grid">
      <div class="stage-wrap">
        <div class="stage" data-field="stage">
          <svg viewBox="0 0 100 100" class="stage-floor" aria-hidden="true">
            <rect width="100" height="100"></rect>
            <path class="grid" d="M33 4 V96 M67 4 V96 M4 33 H96 M4 67 H96"></path>
            <polygon class="fov" data-field="fov" points=""></polygon>
            <circle class="subject-mark" data-field="subject-mark" cx="50" cy="50" r="3.2"></circle>
          </svg>
          <div class="beams" data-field="beams"></div>
          <div class="actors" data-field="actors"></div>
          <div class="lamps" data-field="lamps"></div>
        </div>
      </div>
      <aside class="inspector" data-field="inspector"></aside>
      <div class="story-wrap">
        <p class="progress" data-field="progress"></p>
        <div class="story-grid" data-field="story"></div>
      </div>
      <div class="call-grid" data-field="call"></div>
    </div>
  `;
  root.dataset.ready = "1";
}

function syncPresets(root: HTMLElement, state: DirectorState): void {
  const row = root.querySelector<HTMLElement>("[data-field=presets]");
  if (!row) return;
  row.replaceChildren();
  for (const preset of PRESETS) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.preset = preset;
    button.className = state.plan?.preset === preset ? "preset active" : "preset";
    button.textContent = PRESET_LABELS[preset];
    button.setAttribute("aria-pressed", state.plan?.preset === preset ? "true" : "false");
    row.append(button);
  }
}

function syncPicker(root: HTMLElement, state: DirectorState, brief: Brief | null): void {
  const picker = root.querySelector<HTMLElement>("[data-field=picker]");
  if (!picker) return;
  picker.replaceChildren();
  picker.hidden = Boolean(brief);
  if (brief) return;
  const note = document.createElement("p");
  note.textContent = state.briefs.length ? "Откройте бриф:" : "Сохранённых брифов пока нет.";
  picker.append(note);
  for (const item of state.briefs) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ghost";
    button.dataset.openBrief = item.id;
    button.textContent = item.title;
    picker.append(button);
  }
}

function syncStage(root: HTMLElement, state: DirectorState): void {
  const stage = root.querySelector<HTMLElement>("[data-field=stage]");
  const grid = root.querySelector<HTMLElement>(".director-grid");
  if (!stage || !grid) return;
  grid.hidden = !state.plan;
  if (!state.plan) return;
  const plan = state.plan;
  const fov = root.querySelector<SVGPolygonElement>("[data-field=fov]");
  const mark = root.querySelector<SVGCircleElement>("[data-field=subject-mark]");
  if (fov) fov.setAttribute("points", fovPoints(plan));
  if (mark) {
    mark.setAttribute("cx", String(plan.lightingSetup.subject.x));
    mark.setAttribute("cy", String(plan.lightingSetup.subject.y));
  }
  const beams = root.querySelector<HTMLElement>("[data-field=beams]");
  const actors = root.querySelector<HTMLElement>("[data-field=actors]");
  const lamps = root.querySelector<HTMLElement>("[data-field=lamps]");
  if (!beams || !actors || !lamps) return;
  const ids = new Set(plan.lightingSetup.sources.map((source) => source.id));
  for (const source of plan.lightingSetup.sources) {
    let beam = beams.querySelector<HTMLElement>(`[data-beam="${source.id}"]`);
    if (!beam) {
      beam = document.createElement("div");
      beam.dataset.beam = source.id;
      beam.append(document.createElement("i"));
      beams.append(beam);
    }
    beam.className = source.id === state.selectedId ? "beam selected" : "beam";
    place(beam, source.x, source.y);
    beam.style.setProperty("--angle", `${source.angleDeg}deg`);
    beam.style.setProperty("--color", kelvinCss(source.kelvin));
  }
  for (const node of Array.from(beams.querySelectorAll<HTMLElement>("[data-beam]"))) {
    if (!ids.has(node.dataset.beam || "")) node.remove();
  }
  moveActor(actors, "subject", "Объект", plan.lightingSetup.subject.x, plan.lightingSetup.subject.y);
  moveActor(actors, "camera", "Камера", plan.lightingSetup.cameraPos.x, plan.lightingSetup.cameraPos.y);
  for (const source of plan.lightingSetup.sources) {
    let button = lamps.querySelector<HTMLButtonElement>(`[data-lamp="${source.id}"]`);
    if (!button) {
      button = document.createElement("button");
      button.type = "button";
      button.dataset.lamp = source.id;
      const name = document.createElement("b");
      const meta = document.createElement("small");
      button.append(name, meta);
      lamps.append(button);
    }
    button.className = source.id === state.selectedId ? "lamp selected" : "lamp";
    place(button, source.x, source.y);
    button.style.setProperty("--color", kelvinCss(source.kelvin));
    const name = button.querySelector("b");
    const meta = button.querySelector("small");
    if (name) name.textContent = source.label;
    if (meta) meta.textContent = `${source.kelvin}K · ${source.modifier}`;
  }
  for (const node of Array.from(lamps.querySelectorAll<HTMLElement>("[data-lamp]"))) {
    if (!ids.has(node.dataset.lamp || "")) node.remove();
  }
}

function place(node: HTMLElement, x: number, y: number): void {
  node.style.left = `${x}%`;
  node.style.top = `${y}%`;
}

function moveActor(parent: HTMLElement, kind: string, label: string, x: number, y: number): void {
  let node = parent.querySelector<HTMLElement>(`[data-actor="${kind}"]`);
  if (!node) {
    node = actor(kind, label, x, y);
    parent.append(node);
    return;
  }
  place(node, x, y);
}

function syncInspector(root: HTMLElement, state: DirectorState): void {
  const box = root.querySelector<HTMLElement>("[data-field=inspector]");
  if (!box) return;
  box.replaceChildren();
  const source = state.plan?.lightingSetup.sources.find((item) => item.id === state.selectedId) ?? state.plan?.lightingSetup.sources[0];
  if (!state.plan || !source) return;
  box.append(sheet("Источник"), heading(source.label), paragraph(`${ROLE_LABELS[source.role]} · ${source.kelvin}K · ${source.angleDeg}°`));
  box.append(paragraph(`${source.modifier}. Мощность ${source.power}. До объекта ${source.distanceM} м.`));
  const tip = paragraph(source.tip);
  tip.dataset.field = "tip";
  box.append(tip);
  if (state.plan.camera.note) box.append(sheet("Камера"), paragraph(state.plan.camera.note));
}

function syncStory(root: HTMLElement, state: DirectorState): void {
  const progress = root.querySelector<HTMLElement>("[data-field=progress]");
  const grid = root.querySelector<HTMLElement>("[data-field=story]");
  if (!progress || !grid) return;
  progress.textContent = state.plan ? progressText(state.plan) : "";
  grid.replaceChildren();
  if (!state.plan) return;
  for (const shot of state.plan.storyboard) {
    const card = document.createElement("article");
    card.className = shot.done ? "frame done" : "frame";
    card.append(framePreview(shot.framing, shot.title));
    const badge = document.createElement("span");
    badge.className = "lens-badge";
    badge.textContent = `${shot.lensMm}mm`;
    const title = document.createElement("h3");
    title.textContent = shot.title;
    const pose = document.createElement("p");
    pose.textContent = shot.poseCue;
    const time = document.createElement("p");
    time.className = "frame-time";
    time.textContent = `${FRAMING_LABELS[shot.framing]} · ${shot.durationMin} мин`;
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.shot = shot.id;
    button.className = shot.done ? "shot-done" : "ghost shot-done";
    button.textContent = shot.done ? "Снято" : "Снято?";
    button.setAttribute("aria-pressed", shot.done ? "true" : "false");
    card.append(badge, title, pose, time, button);
    grid.append(card);
  }
}

function syncCall(root: HTMLElement, brief: Brief | null, state: DirectorState): void {
  const grid = root.querySelector<HTMLElement>("[data-field=call]");
  if (!grid) return;
  grid.replaceChildren();
  if (!state.plan || !brief) return;
  grid.append(column("Тайминг", state.plan.timeline.map((block) => `${block.startMin}-${block.endMin} мин · ${block.label}`)));
  grid.append(column("С собой", state.plan.callSheet.checklist));
  const extra = document.createElement("section");
  extra.append(sheet("План Б и анонс"));
  extra.append(paragraph(state.plan.callSheet.backupPlan));
  const vk = paragraph(state.plan.callSheet.vkPromoCaption);
  vk.dataset.field = "vk";
  extra.append(vk);
  const copy = document.createElement("button");
  copy.type = "button";
  copy.dataset.action = "copy";
  copy.textContent = "Скопировать анонс для ВК";
  const print = document.createElement("button");
  print.type = "button";
  print.className = "ghost";
  print.dataset.action = "print";
  print.textContent = "Печать / Сохранить вызывной лист";
  extra.append(copy, print);
  grid.append(extra);
}

function framePreview(framing: FramingKind, title: string): SVGSVGElement {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 160 96");
  svg.setAttribute("class", `preview preview-${framing}`);
  svg.setAttribute("aria-hidden", "true");
  const grid = document.createElementNS("http://www.w3.org/2000/svg", "path");
  grid.setAttribute("d", "M53 4 V92 M107 4 V92 M4 32 H156 M4 64 H156");
  grid.setAttribute("class", "thirds");
  svg.append(grid);
  if (framing === "wide") {
    svg.append(shape("rect", { x: "18", y: "28", width: "124", height: "52", rx: "4" }));
    svg.append(shape("circle", { cx: "78", cy: "42", r: "7" }));
    svg.append(shape("path", { d: "M78 49 L78 68 M70 78 L86 78 L82 68 L74 68 Z" }));
  } else if (framing === "medium") {
    svg.append(shape("circle", { cx: "80", cy: "34", r: "12" }));
    svg.append(shape("path", { d: "M58 90 L66 52 H94 L102 90 Z" }));
  } else if (framing === "detail" || /рук|глин|край|чаш/.test(title.toLowerCase())) {
    svg.append(shape("ellipse", { cx: "58", cy: "58", rx: "22", ry: "12" }));
    svg.append(shape("ellipse", { cx: "104", cy: "54", rx: "18", ry: "10" }));
    svg.append(shape("circle", { cx: "82", cy: "46", r: "10" }));
  } else {
    svg.append(shape("circle", { cx: "80", cy: "42", r: "18" }));
    svg.append(shape("path", { d: "M48 96 L62 62 H98 L112 96 Z" }));
  }
  return svg;
}

function fovPoints(plan: ShootPlan): string {
  const origin = plan.lightingSetup.cameraPos;
  const subject = plan.lightingSetup.subject;
  const dx = subject.x - origin.x;
  const dy = subject.y - origin.y;
  const angle = Math.atan2(dy, dx);
  const spread = ((horizontalFovDeg(plan.camera.focalLengthMm) / 2) * Math.PI) / 180;
  const length = Math.min(46, Math.hypot(dx, dy));
  const left = point(origin, angle - spread, length);
  const right = point(origin, angle + spread, length);
  return `${origin.x},${origin.y} ${left.x},${left.y} ${right.x},${right.y}`;
}

function point(origin: { x: number; y: number }, angle: number, length: number): { x: number; y: number } {
  return {
    x: Math.round((origin.x + Math.cos(angle) * length) * 10) / 10,
    y: Math.round((origin.y + Math.sin(angle) * length) * 10) / 10,
  };
}

function actor(kind: string, label: string, x: number, y: number): HTMLElement {
  const node = document.createElement("div");
  node.className = `actor ${kind}`;
  node.dataset.actor = kind;
  node.style.left = `${x}%`;
  node.style.top = `${y}%`;
  node.textContent = label;
  return node;
}

function column(title: string, lines: string[]): HTMLElement {
  const section = document.createElement("section");
  section.append(sheet(title));
  const list = document.createElement("ul");
  for (const line of lines) {
    const item = document.createElement("li");
    item.textContent = line;
    list.append(item);
  }
  section.append(list);
  return section;
}

function sheet(value: string): HTMLElement {
  const node = document.createElement("p");
  node.className = "sheet";
  node.textContent = value;
  return node;
}

function heading(value: string): HTMLElement {
  const node = document.createElement("h3");
  node.textContent = value;
  return node;
}

function paragraph(value: string): HTMLElement {
  const node = document.createElement("p");
  node.textContent = value;
  return node;
}

function text(root: HTMLElement, field: string, value: string): void {
  const node = root.querySelector<HTMLElement>(`[data-field=${field}]`);
  if (node) node.textContent = value;
}

function shape(tag: string, attrs: Record<string, string>): SVGElement {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

function kindLabel(kind: "prep" | "shot" | "relight"): string {
  if (kind === "prep") return "подготовка";
  if (kind === "relight") return "смена света";
  return "кадр";
}

function esc(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
