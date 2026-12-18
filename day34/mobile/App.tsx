import { useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import {
  CONFIRM_BUTTON,
  REJECT_BUTTON,
  createAssistantClient,
  describePending,
  formatBrief,
  type Brief,
  type ChatTurn,
  type PendingChange,
} from "@day34/shared";
import { runMobileAsk, runMobileDecision } from "./src/run";

export default function App() {
  const [baseUrl, setBaseUrl] = useState("http://127.0.0.1:8784");
  const [message, setMessage] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [reply, setReply] = useState("");
  const [tools, setTools] = useState("");
  const [pending, setPending] = useState<PendingChange | null>(null);
  const [briefs, setBriefs] = useState<Brief[]>([]);
  const [history, setHistory] = useState<ChatTurn[]>([]);

  async function loadBriefs(url: string) {
    const client = createAssistantClient({ baseUrl: url.trim() });
    const list = await client.listBriefs();
    if (!list.ok) {
      setStatus(list.error);
      return;
    }
    setBriefs(list.briefs);
  }

  async function onAsk() {
    setBusy(true);
    setStatus("Думаю...");
    try {
      const client = createAssistantClient({ baseUrl: baseUrl.trim() });
      const result = await runMobileAsk(client, { baseUrl, message, history });
      if (!result.ok) {
        setStatus(result.error);
        return;
      }
      const sent = message.trim();
      setHistory((prev) => [...prev, { role: "user", content: sent }, { role: "assistant", content: result.reply }]);
      setReply(result.reply);
      setTools(result.tools.map((tool) => `${tool.name}: ${tool.summary}`).join("\n"));
      setPending(result.pending);
      setMessage("");
      setStatus("");
      await loadBriefs(baseUrl);
    } catch {
      setStatus("Не удалось отправить запрос");
    } finally {
      setBusy(false);
    }
  }

  async function onDecision(decision: "confirm" | "reject") {
    if (!pending) return;
    setBusy(true);
    try {
      const client = createAssistantClient({ baseUrl: baseUrl.trim() });
      const result = await runMobileDecision(client, { baseUrl, actionId: pending.actionId, decision });
      if (!result.ok) {
        setStatus(result.error);
        return;
      }
      setPending(null);
      setReply(result.message);
      setHistory((prev) => [...prev, { role: "assistant", content: result.message }]);
      setStatus("");
      await loadBriefs(baseUrl);
    } catch {
      setStatus("Не удалось отправить подтверждение");
    } finally {
      setBusy(false);
    }
  }

  return (
    <ScrollView contentContainerStyle={styles.page} keyboardShouldPersistTaps="handled">
      <Text style={styles.kicker}>День 33 · помощник</Text>
      <Text style={styles.title}>Помощник по брифу</Text>
      <Text style={styles.lede}>Тот же сервер, что у сайта. Создать и изменить бриф можно только кнопкой подтверждения.</Text>

      <Text style={styles.label}>Адрес сервера</Text>
      <TextInput style={styles.input} value={baseUrl} onChangeText={setBaseUrl} autoCapitalize="none" autoCorrect={false} />

      <Text style={styles.label}>Сообщение</Text>
      <TextInput
        style={[styles.input, styles.area]}
        value={message}
        onChangeText={setMessage}
        multiline
        placeholder="Сколько готовых брифов и как они называются?"
        placeholderTextColor="#8a7768"
      />

      <Pressable style={styles.button} onPress={() => void onAsk()} disabled={busy}>
        {busy ? <ActivityIndicator color="#fff8ee" /> : <Text style={styles.buttonText}>Спросить</Text>}
      </Pressable>
      {status ? <Text style={styles.status}>{status}</Text> : null}
      {reply ? <Text style={styles.reply}>{reply}</Text> : null}
      {tools ? <Text style={styles.tools}>{tools}</Text> : null}

      {pending ? (
        <View style={styles.card}>
          <Text style={styles.sheet}>Ждёт подтверждения</Text>
          <Text style={styles.body}>{describePending(pending)}</Text>
          <Pressable style={styles.button} onPress={() => void onDecision("confirm")} disabled={busy}>
            <Text style={styles.buttonText}>{CONFIRM_BUTTON}</Text>
          </Pressable>
          <Pressable style={styles.ghost} onPress={() => void onDecision("reject")} disabled={busy}>
            <Text style={styles.ghostText}>{REJECT_BUTTON}</Text>
          </Pressable>
        </View>
      ) : null}

      <Text style={styles.heading}>Сохранённые брифы</Text>
      {briefs.map((brief) => (
        <View key={brief.id} style={styles.brief}>
          <Text style={styles.briefTitle}>{formatBrief(brief)}</Text>
          <Text style={styles.body}>{brief.idea}</Text>
        </View>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  page: { padding: 24, paddingTop: 56, backgroundColor: "#211b16", gap: 6 },
  kicker: { color: "#e7b197", letterSpacing: 2, textTransform: "uppercase", fontSize: 12 },
  title: { color: "#f3eadc", fontSize: 36, marginTop: 8 },
  lede: { color: "#f3eadc", fontSize: 16, lineHeight: 22, marginBottom: 12 },
  label: { color: "#f3eadc", marginTop: 12, marginBottom: 6 },
  input: { backgroundColor: "#fff8ee", color: "#1c1612", borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, fontSize: 16 },
  area: { minHeight: 110, textAlignVertical: "top" },
  button: { marginTop: 18, backgroundColor: "#9d3b16", borderRadius: 999, minHeight: 48, alignItems: "center", justifyContent: "center" },
  buttonText: { color: "#fff8ee", fontSize: 16 },
  ghost: { marginTop: 10, borderRadius: 999, minHeight: 48, alignItems: "center", justifyContent: "center", borderWidth: 1, borderColor: "#9d3b16" },
  ghostText: { color: "#e7b197", fontSize: 16 },
  status: { color: "#e7b197", marginTop: 12 },
  reply: { color: "#f3eadc", fontSize: 16, lineHeight: 22, marginTop: 12 },
  tools: { color: "#e7b197", marginTop: 8 },
  card: { marginTop: 18, backgroundColor: "#f3eadc", borderRadius: 18, padding: 18 },
  sheet: { color: "#2f4a3d", letterSpacing: 2, textTransform: "uppercase", fontSize: 12 },
  body: { color: "#1c1612", fontSize: 16, lineHeight: 22, marginTop: 8 },
  heading: { color: "#f3eadc", fontSize: 18, marginTop: 22 },
  brief: { borderTopWidth: 1, borderTopColor: "#3a312a", marginTop: 10, paddingTop: 10 },
  briefTitle: { color: "#f3eadc", fontSize: 16 },
});
