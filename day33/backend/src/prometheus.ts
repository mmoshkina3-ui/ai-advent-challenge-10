export interface PrometheusQuery {
  query: string;
  range?: boolean;
  start?: string;
  end?: string;
  step?: string;
}

export async function queryPrometheus(options: {
  baseUrl: string;
  fetchImpl: typeof fetch;
  query: PrometheusQuery;
}): Promise<{ ok: true; data: unknown } | { ok: false; error: string }> {
  const query = options.query.query.trim();
  if (!query) return { ok: false, error: "Пустой запрос PromQL" };
  if (query.length > 500) return { ok: false, error: "Запрос PromQL длиннее 500 символов" };
  let base: URL;
  try {
    base = new URL(options.baseUrl);
  } catch {
    return { ok: false, error: "PROMETHEUS_URL не является адресом" };
  }
  const range = options.query.range === true;
  const url = new URL(range ? "/api/v1/query_range" : "/api/v1/query", base);
  url.searchParams.set("query", query);
  if (range) {
    const now = Math.floor(Date.now() / 1000);
    url.searchParams.set("start", options.query.start || String(now - 3600));
    url.searchParams.set("end", options.query.end || String(now));
    url.searchParams.set("step", options.query.step || "60");
  }
  try {
    const response = await options.fetchImpl(url, { headers: { Accept: "application/json" } });
    const text = await response.text();
    if (!response.ok) return { ok: false, error: `Prometheus HTTP ${response.status}: ${text.slice(0, 300)}` };
    try {
      return { ok: true, data: JSON.parse(text) as unknown };
    } catch {
      return { ok: false, error: "Ответ Prometheus не JSON" };
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return { ok: false, error: `Prometheus недоступен: ${message}` };
  }
}
