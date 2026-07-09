// In dev the Vite proxy forwards /api/* to FastAPI on :8000; in production
// set VITE_API_URL or serve the frontend from the same origin under /api.
const BASE = import.meta.env.VITE_API_URL ?? "/api";

export async function checkOutage(city, area) {
  const params = new URLSearchParams({ city });
  if (area) params.set("area", area);
  const res = await fetch(`${BASE}/check?${params}`);
  if (!res.ok) throw new Error(`Грешка при проверката (${res.status})`);
  return res.json();
}

export async function sendReport(city, area) {
  const res = await fetch(`${BASE}/report`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ city, area: area || null }),
  });
  if (res.status === 429) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail ?? "Твърде много сигнали — опитай по-късно.");
  }
  if (!res.ok) throw new Error(`Грешка при изпращане (${res.status})`);
  return res.json();
}
