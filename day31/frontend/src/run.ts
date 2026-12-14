import { submitBrief, type BriefClient, type BriefFormInput } from "@day31/shared";
import { clearPlan, renderPlan } from "./view.js";

export async function runSubmit(options: {
  client: BriefClient;
  form: BriefFormInput;
  view: HTMLElement;
  setStatus: (text: string) => void;
}): Promise<void> {
  options.setStatus("Собираю бриф...");
  const response = await submitBrief(options.client, options.form);
  if (!response.ok) {
    clearPlan(options.view);
    options.setStatus(response.error);
    return;
  }
  options.setStatus("");
  renderPlan(options.view, response);
}
