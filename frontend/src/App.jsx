import MapView from "./MapView.jsx";

export default function App() {
  return (
    <div className="min-h-screen bg-slate-100 text-slate-900">
      <main className="mx-auto max-w-xl px-4 py-10">
        <header className="text-center">
          <h1 className="text-4xl font-extrabold tracking-tight">⚡ Спря ли?</h1>
          <p className="mt-2 text-slate-600">
            Виж на картата има ли планово прекъсване на тока за твоя район — или
            дали съседите ти вече съобщават, че токът е спрял.
          </p>
        </header>

        <section className="mt-6">
          <MapView />
        </section>

        <footer className="mt-10 text-center text-xs text-slate-400">
          MVP: само електрозахранване, регион ЕР Юг (EVN). Данните за планови
          прекъсвания идват от официалния график на ЕРП; сигналите са анонимни.
          <span className="mt-2 block text-slate-300">
            v{__APP_VERSION__} · build {__BUILD_TIME__}
          </span>
        </footer>
      </main>
    </div>
  );
}
