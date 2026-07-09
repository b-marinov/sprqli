import { useEffect, useState } from "react";
import { checkOutage, sendReport } from "./api.js";
import MapView from "./MapView.jsx";

const STORAGE_KEY = "spira-li:last-address";

function loadSaved() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) ?? {};
  } catch {
    return {};
  }
}

function fmtDateTime(iso) {
  const d = new Date(iso);
  return d.toLocaleString("bg-BG", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function ResultCard({ result }) {
  const planned = result.planned_outage;
  const nearby = result.user_reports_nearby;

  if (planned) {
    return (
      <div className="rounded-2xl border-2 border-orange-400 bg-orange-50 p-6">
        <div className="text-4xl">🟠</div>
        <h2 className="mt-2 text-xl font-bold text-orange-900">
          Да, планирано е прекъсване за твоя район
        </h2>
        <p className="mt-2 text-orange-900">
          От <b>{fmtDateTime(planned.start)}</b> до <b>{fmtDateTime(planned.end)}</b>
        </p>
        {planned.reason && (
          <p className="mt-1 text-sm text-orange-800">Причина: {planned.reason}</p>
        )}
        <p className="mt-2 text-xs text-orange-700">
          Засегнат район: {planned.area_text}
        </p>
        {planned.source_url && planned.source_url.startsWith("http") && (
          <a
            className="mt-2 inline-block text-xs text-orange-700 underline"
            href={planned.source_url}
            target="_blank"
            rel="noreferrer"
          >
            Източник: график на ЕРП
          </a>
        )}
      </div>
    );
  }

  if (nearby.count > 0) {
    return (
      <div className="rounded-2xl border-2 border-red-400 bg-red-50 p-6">
        <div className="text-4xl">🔴</div>
        <h2 className="mt-2 text-xl font-bold text-red-900">
          Няма обявено прекъсване, но не си само ти
        </h2>
        <p className="mt-2 text-red-900">
          <b>{nearby.count}</b> {nearby.count === 1 ? "човек наблизо съобщава" : "души наблизо съобщават"} за
          спиране през последния час
          {nearby.last_report_minutes_ago != null && (
            <> (последно преди {nearby.last_report_minutes_ago} мин)</>
          )}
          {" — "}вероятно авария.
        </p>
      </div>
    );
  }

  return (
    <div className="rounded-2xl border-2 border-green-400 bg-green-50 p-6">
      <div className="text-4xl">🟢</div>
      <h2 className="mt-2 text-xl font-bold text-green-900">
        Няма данни за прекъсване в твоя район
      </h2>
      <p className="mt-2 text-green-900">
        Ако токът ти е спрял — провери домашния прекъсвач, или съобщи с бутона
        по-долу, за да видят и съседите ти.
      </p>
    </div>
  );
}

export default function App() {
  const saved = loadSaved();
  const [city, setCity] = useState(saved.city ?? "Пловдив");
  const [area, setArea] = useState(saved.area ?? "");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [reportMsg, setReportMsg] = useState(null);
  const [view, setView] = useState("check");

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ city, area }));
  }, [city, area]);

  async function handleCheck(e) {
    e?.preventDefault();
    if (!city.trim()) return;
    setLoading(true);
    setError(null);
    setReportMsg(null);
    try {
      setResult(await checkOutage(city.trim(), area.trim()));
    } catch (err) {
      setError(err.message);
      setResult(null);
    } finally {
      setLoading(false);
    }
  }

  async function handleReport() {
    setReportMsg(null);
    try {
      const r = await sendReport({ city: city.trim(), area: area.trim() });
      setReportMsg(
        `Сигналът е приет. Общо ${r.reports_nearby_last_hour} ${
          r.reports_nearby_last_hour === 1 ? "сигнал" : "сигнала"
        } от района ти през последния час.`
      );
      setResult(await checkOutage(city.trim(), area.trim()));
    } catch (err) {
      setReportMsg(err.message);
    }
  }

  return (
    <div className="min-h-screen bg-slate-100 text-slate-900">
      <main className="mx-auto max-w-xl px-4 py-10">
        <header className="text-center">
          <h1 className="text-4xl font-extrabold tracking-tight">⚡ Спира ли?</h1>
          <p className="mt-2 text-slate-600">
            Провери дали има планово прекъсване на тока за твоя район — или дали
            съседите ти също са на тъмно.
          </p>
        </header>

        <nav className="mt-6 flex rounded-xl bg-slate-200 p-1">
          {[
            ["check", "🔍 Провери"],
            ["map", "🗺️ Карта на живо"],
          ].map(([key, label]) => (
            <button
              key={key}
              onClick={() => setView(key)}
              className={`flex-1 rounded-lg px-4 py-2 font-semibold transition ${
                view === key ? "bg-white shadow" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              {label}
            </button>
          ))}
        </nav>

        {view === "map" && (
          <section className="mt-6">
            <MapView />
          </section>
        )}

        <form
          onSubmit={handleCheck}
          className={`mt-6 space-y-3 ${view === "map" ? "hidden" : ""}`}
        >
          <div className="flex gap-3">
            <input
              className="w-2/5 rounded-xl border border-slate-300 bg-white px-4 py-3 focus:border-blue-500 focus:outline-none"
              placeholder="Град"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              required
            />
            <input
              className="flex-1 rounded-xl border border-slate-300 bg-white px-4 py-3 focus:border-blue-500 focus:outline-none"
              placeholder="Улица или квартал (напр. Тракия)"
              value={area}
              onChange={(e) => setArea(e.target.value)}
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-xl bg-blue-600 px-4 py-3 text-lg font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {loading ? "Проверявам…" : "Провери"}
          </button>
        </form>

        {view === "check" && error && (
          <p className="mt-4 rounded-xl bg-red-100 p-3 text-sm text-red-800">{error}</p>
        )}

        {view === "check" && result && (
          <section className="mt-6 space-y-4">
            <ResultCard result={result} />
            <button
              onClick={handleReport}
              className="w-full rounded-xl border-2 border-slate-300 bg-white px-4 py-3 font-semibold text-slate-700 hover:bg-slate-50"
            >
              📢 При мен също спря — съобщи и ти
            </button>
            {reportMsg && (
              <p className="rounded-xl bg-slate-200 p-3 text-sm text-slate-700">
                {reportMsg}
              </p>
            )}
          </section>
        )}

        <footer className="mt-10 text-center text-xs text-slate-400">
          MVP: само електрозахранване, регион ЕР Юг (EVN). Данните за планови
          прекъсвания идват от официалния график на ЕРП; сигналите са анонимни.
        </footer>
      </main>
    </div>
  );
}
