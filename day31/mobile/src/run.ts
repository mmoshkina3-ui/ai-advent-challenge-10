import { submitBrief, type BriefClient, type BriefErrorBody, type BriefFormInput, type BriefSuccess } from "@day31/shared";

export async function runMobileSubmit(
  client: BriefClient,
  form: BriefFormInput & { baseUrl: string },
): Promise<BriefSuccess | BriefErrorBody> {
  if (!form.baseUrl.trim()) {
    return { ok: false, code: "validation", error: "Укажите адрес сервера" };
  }
  return submitBrief(client, form);
}
