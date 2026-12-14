import { useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { createBriefClient, type BriefPlan } from "@day31/shared";
import { runMobileSubmit } from "./src/run";

export default function App() {
  const [baseUrl, setBaseUrl] = useState("http://127.0.0.1:8781");
  const [idea, setIdea] = useState("");
  const [mood, setMood] = useState("");
  const [people, setPeople] = useState("");
  const [status, setStatus] = useState("");
  const [model, setModel] = useState("");
  const [plan, setPlan] = useState<BriefPlan | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit() {
    setBusy(true);
    setStatus("Собираю бриф...");
    setPlan(null);
    setModel("");
    try {
      const response = await runMobileSubmit(createBriefClient({ baseUrl: baseUrl.trim() }), {
        baseUrl,
        idea,
        mood,
        people,
      });
      if (!response.ok) {
        setStatus(response.error);
        return;
      }
      setStatus("");
      setModel(response.model);
      setPlan(response.plan);
    } catch {
      setStatus("Не удалось отправить запрос");
    } finally {
      setBusy(false);
    }
  }

  return (
    <ScrollView contentContainerStyle={styles.page} keyboardShouldPersistTaps="handled">
      <Text style={styles.kicker}>День 31 · фотобриф</Text>
      <Text style={styles.title}>Бриф съёмки</Text>
      <Text style={styles.lede}>Та же идея, что на сайте: свет, локация и список кадров. Ключ модели в приложение не входит.</Text>

      <Text style={styles.label}>Адрес сервера</Text>
      <TextInput style={styles.input} value={baseUrl} onChangeText={setBaseUrl} autoCapitalize="none" autoCorrect={false} />

      <Text style={styles.label}>Идея съёмки</Text>
      <TextInput
        style={[styles.input, styles.area]}
        value={idea}
        onChangeText={setIdea}
        multiline
        placeholder="Портрет керамистки в мастерской на рассвете, руки в глине."
        placeholderTextColor="#8a7768"
      />

      <Text style={styles.label}>Настроение, если важно</Text>
      <TextInput style={styles.input} value={mood} onChangeText={setMood} placeholder="тёплый, тихий" placeholderTextColor="#8a7768" />

      <Text style={styles.label}>Людей в кадре</Text>
      <TextInput style={styles.input} value={people} onChangeText={setPeople} keyboardType="number-pad" placeholder="1" placeholderTextColor="#8a7768" />

      <Pressable style={styles.button} onPress={() => void onSubmit()} disabled={busy}>
        {busy ? <ActivityIndicator color="#fff8ee" /> : <Text style={styles.buttonText}>Составить бриф</Text>}
      </Pressable>
      {status ? <Text style={styles.status}>{status}</Text> : null}

      {plan ? (
        <View style={styles.card}>
          <Text style={styles.sheet}>Лист съёмки</Text>
          <Text style={styles.heading}>О съёмке</Text>
          <Text style={styles.body}>{plan.summary}</Text>
          <Text style={styles.heading}>Свет</Text>
          <Text style={styles.body}>{plan.lighting}</Text>
          <Text style={styles.heading}>Локация</Text>
          <Text style={styles.body}>{plan.location}</Text>
          <Text style={styles.heading}>Кадры</Text>
          {plan.shots.map((shot, index) => (
            <View key={`${shot.title}-${index}`} style={styles.shot}>
              <Text style={styles.shotTitle}>{String(index + 1).padStart(2, "0")}  {shot.title}</Text>
              <Text style={styles.framing}>{shot.framing}</Text>
              <Text style={styles.body}>{shot.note}</Text>
            </View>
          ))}
          <Text style={styles.model}>Модель: {model}</Text>
        </View>
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  page: { padding: 24, paddingTop: 56, backgroundColor: "#211b16", gap: 6 },
  kicker: { color: "#e7b197", letterSpacing: 2, textTransform: "uppercase", fontSize: 12 },
  title: { color: "#f3eadc", fontSize: 40, marginTop: 8 },
  lede: { color: "#f3eadc", fontSize: 16, lineHeight: 22, marginBottom: 12 },
  label: { color: "#f3eadc", marginTop: 12, marginBottom: 6 },
  input: { backgroundColor: "#fff8ee", color: "#1c1612", borderRadius: 10, paddingHorizontal: 12, paddingVertical: 10, fontSize: 16 },
  area: { minHeight: 120, textAlignVertical: "top" },
  button: { marginTop: 18, backgroundColor: "#9d3b16", borderRadius: 999, minHeight: 48, alignItems: "center", justifyContent: "center" },
  buttonText: { color: "#fff8ee", fontSize: 16 },
  status: { color: "#e7b197", marginTop: 12 },
  card: { marginTop: 18, backgroundColor: "#f3eadc", borderRadius: 18, padding: 18 },
  sheet: { color: "#2f4a3d", letterSpacing: 2, textTransform: "uppercase", fontSize: 12 },
  heading: { color: "#1c1612", fontSize: 18, marginTop: 14, fontWeight: "600" },
  body: { color: "#1c1612", fontSize: 16, lineHeight: 22 },
  shot: { borderTopWidth: 1, borderTopColor: "#e4d3bc", marginTop: 10, paddingTop: 10 },
  shotTitle: { color: "#9d3b16", fontSize: 16, fontWeight: "600" },
  framing: { color: "#2f4a3d", fontSize: 15, marginTop: 4 },
  model: { color: "#6d5c4c", marginTop: 16 },
});
