// In dev the Vite proxy forwards /api/* to FastAPI on :8000; in production
// set VITE_API_URL or serve the frontend from the same origin under /api.
const BASE = import.meta.env.VITE_API_URL ?? "/api";

// Anonymous, browser-scoped id so a user can delete their own reports without
// an account. Stored locally; the server only ever sees its salted hash.
export function clientId() {
  const KEY = "spira-li:client-id";
  let id = localStorage.getItem(KEY);
  if (!id) {
    id =
      globalThis.crypto?.randomUUID?.() ??
      `${Date.now()}-${Math.random().toString(16).slice(2)}`;
    localStorage.setItem(KEY, id);
  }
  return id;
}

export async function checkOutage(city, area) {
  const params = new URLSearchParams({ city });
  if (area) params.set("area", area);
  const res = await fetch(`${BASE}/check?${params}`);
  if (!res.ok) throw new Error(`Грешка при проверката (${res.status})`);
  return res.json();
}

export async function sendReport({ city = null, area = null, lat = null, lng = null }) {
  const res = await fetch(`${BASE}/report`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ city, area: area || null, lat, lng, client_id: clientId() }),
  });
  if (res.status === 429) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail ?? "Твърде много сигнали — опитай по-късно.");
  }
  if (!res.ok) throw new Error(`Грешка при изпращане (${res.status})`);
  return res.json();
}

export async function deleteReport(id) {
  const res = await fetch(
    `${BASE}/report/${id}?client_id=${encodeURIComponent(clientId())}`,
    { method: "DELETE" }
  );
  if (!res.ok) throw new Error(`Грешка при изтриване (${res.status})`);
  return res.json();
}

export async function getMap() {
  const res = await fetch(`${BASE}/map?client_id=${encodeURIComponent(clientId())}`);
  if (!res.ok) throw new Error(`Грешка при зареждане на картата (${res.status})`);
  return res.json();
}

export function getGpsPosition() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) {
      reject(new Error("Браузърът не поддържа геолокация."));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
      (err) =>
        reject(
          new Error(
            err.code === 1
              ? "Достъпът до локацията е отказан — разреши го или съобщи по адрес."
              : "Локацията не можа да бъде определена."
          )
        ),
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
    );
  });
}

export async function getStatus() {
  const res = await fetch(`${BASE}/status`);
  if (!res.ok) throw new Error(`Грешка при зареждане на статуса (${res.status})`);
  return res.json();
}

export async function triggerScrape(provider) {
  const res = await fetch(`${BASE}/scrape/${provider}`, { method: "POST" });
  if (res.status === 409) throw new Error("Парсерът вече се изпълнява.");
  if (!res.ok) throw new Error(`Грешка при стартиране (${res.status})`);
  return res.json();
}
