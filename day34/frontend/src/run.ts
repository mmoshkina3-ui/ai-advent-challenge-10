import {
  CONFIRM_BUTTON,
  REJECT_BUTTON,
  type AskSuccess,
  type AssistantClient,
  type ChatTurn,
  type ConfirmSuccess,
  type Decision,
  type ErrorBody,
} from "@day34/shared";

export { CONFIRM_BUTTON, REJECT_BUTTON };

export async function runWebAsk(
  client: AssistantClient,
  message: string,
  history: ChatTurn[],
  userId?: string,
  profile?: "baseline" | "optimized",
): Promise<AskSuccess | ErrorBody> {
  return client.ask({
    message: message.trim(),
    history,
    channel: "web",
    userId: userId?.trim() || undefined,
    profile,
  });
}

export async function runWebDecision(
  client: AssistantClient,
  actionId: string,
  decision: Decision,
): Promise<ConfirmSuccess | ErrorBody> {
  return client.confirm({ actionId, decision });
}

export function bindDecision(
  button: HTMLButtonElement,
  getActionId: () => string | null,
  run: (actionId: string) => Promise<void>,
): void {
  button.addEventListener("click", () => {
    const actionId = getActionId();
    if (!actionId || button.disabled) return;
    button.disabled = true;
    void run(actionId).finally(() => {
      button.disabled = false;
    });
  });
}
