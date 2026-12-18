import type {
  AskSuccess,
  AssistantClient,
  ChatTurn,
  ConfirmSuccess,
  Decision,
  ErrorBody,
} from "@day35/shared";

export async function runMobileAsk(
  client: AssistantClient,
  input: { baseUrl: string; message: string; history: ChatTurn[] },
): Promise<AskSuccess | ErrorBody> {
  if (!input.baseUrl.trim()) {
    return { ok: false, code: "validation", error: "Укажите адрес сервера" };
  }
  return client.ask({ message: input.message.trim(), history: input.history, channel: "mobile" });
}

export async function runMobileDecision(
  client: AssistantClient,
  input: { baseUrl: string; actionId: string; decision: Decision },
): Promise<ConfirmSuccess | ErrorBody> {
  if (!input.baseUrl.trim()) {
    return { ok: false, code: "validation", error: "Укажите адрес сервера" };
  }
  return client.confirm({ actionId: input.actionId, decision: input.decision });
}
