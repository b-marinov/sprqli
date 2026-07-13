import { useCallback, useState } from "react";
import MapView from "./MapView.jsx";
import OutagesPanel from "./OutagesPanel.jsx";
import { useMapData, useTheme } from "./hooks.js";

export default function App() {
  const { dark, toggle } = useTheme();
  const { data, error, refresh } = useMapData();
  const [bounds, setBounds] = useState(null);
  const [hoveredId, setHoveredId] = useState(null);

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

        <section className="mt-6 lg:grid lg:grid-cols-[minmax(0,1fr)_320px] lg:items-start lg:gap-4">
          <MapView
            data={data}
            error={error}
            refresh={refresh}
            dark={dark}
            hoveredId={hoveredId}
            onBoundsChange={onBoundsChange}
          />
          <div className="mt-4 lg:mt-0">
            <OutagesPanel
              data={data}
              bounds={bounds}
              hoveredId={hoveredId}
              onHover={setHoveredId}
            />
          </div>
        </section>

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
