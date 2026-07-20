import { useCallback, useState } from "react";
import MapView from "./MapView.jsx";
import OutagesPanel from "./OutagesPanel.jsx";
import StatusPanel from "./StatusPanel.jsx";
import { useMapData, useTheme } from "./hooks.js";

const UTILITY_FILTERS = [
  { id: "all", label: "Всички" },
  { id: "power", label: "⚡ Ток" },
  { id: "water", label: "💧 Вода" },
];

export default function App() {
  const { dark, toggle } = useTheme();
  const { data, error, refresh } = useMapData();
  const [bounds, setBounds] = useState(null);
  const [hoveredId, setHoveredId] = useState(null);
  const [utilityFilter, setUtilityFilter] = useState("all");

  const onBoundsChange = useCallback((b) => setBounds(b), []);

  return (
    <div className="min-h-screen bg-slate-100 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <main className="relative mx-auto max-w-xl px-4 py-10 lg:max-w-6xl">
        <button
          onClick={toggle}
          aria-label={dark ? "Светъл режим" : "Тъмен режим"}
          title={dark ? "Светъл режим" : "Тъмен режим"}
          className="absolute right-4 top-4 z-10 rounded-xl bg-white/90 px-3 py-2 text-lg shadow hover:bg-white dark:bg-slate-800/90 dark:hover:bg-slate-700"
        >
          {dark ? "☀️" : "🌙"}
        </button>

        <header className="text-center">
          <h1 className="text-4xl font-extrabold tracking-tight">⚡ Спря ли?</h1>
          <p className="mt-2 text-slate-600 dark:text-slate-400">
            Виж на картата има ли планово прекъсване на тока за твоя район — или
            дали съседите ти вече съобщават, че токът е спрял.
          </p>
        </header>

        <div className="mt-6 flex justify-center">
          <div
            role="group"
            aria-label="Филтър по услуга"
            className="inline-flex rounded-xl border border-slate-300 bg-white p-1 text-sm shadow-sm dark:border-slate-700 dark:bg-slate-900"
          >
            {UTILITY_FILTERS.map((f) => (
              <button
                key={f.id}
                onClick={() => setUtilityFilter(f.id)}
                aria-pressed={utilityFilter === f.id}
                className={`rounded-lg px-3 py-1.5 font-medium transition-colors ${
                  utilityFilter === f.id
                    ? "bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900"
                    : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>

        <section className="mt-4 lg:grid lg:grid-cols-[minmax(0,1fr)_320px] lg:items-start lg:gap-4">
          <MapView
            data={data}
            error={error}
            refresh={refresh}
            dark={dark}
            hoveredId={hoveredId}
            onBoundsChange={onBoundsChange}
            utilityFilter={utilityFilter}
          />
          <div className="mt-4 lg:mt-0">
            <OutagesPanel
              data={data}
              bounds={bounds}
              hoveredId={hoveredId}
              onHover={setHoveredId}
              utilityFilter={utilityFilter}
            />
          </div>
        </section>

        <StatusPanel />

        <footer className="mt-10 text-center text-xs text-slate-400 dark:text-slate-600">
          MVP: само електрозахранване, регион ЕР Юг (EVN). Данните за планови
          прекъсвания идват от официалния график на ЕРП; сигналите са анонимни.
          <span className="mt-2 block text-slate-300 dark:text-slate-700">
            v{__APP_VERSION__} · build {__BUILD_TIME__}
          </span>
        </footer>
      </main>
    </div>
  );
}
