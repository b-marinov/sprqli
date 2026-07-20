import { useCallback, useEffect, useState } from "react";
import { getStatus, triggerScrape } from "./api.js";

// Collapsible parser status + manual refresh + run log. Polls only while open
// so a collapsed panel costs nothing.

const POLL_MS = 5000;
// Which /scrape/{key} a provider id maps to.
const TRIGGER_KEY = { evn: "evn", vik_plovdiv: "vik" };

function ago(iso) {
  if (!iso) return "никога";
  const mins = Math.floor((Date.now() - new Date(iso)) / 60000);
  if (mins < 1) return "току-що";
  if (mins < 60) return `преди ${mins} мин`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `преди ${h} ч`;
  return `преди ${Math.floor(h / 24)} дни`;
}

function fmtTime(iso) {
  return new Date(iso).toLocaleString("bg-BG", {
    day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

function StatusBadge({ status, running }) {
  if (running) {
    return (
      <span className="rounded bg-sky-100 px-1.5 py-0.5 text-xs font-semibold text-sky-700 dark:bg-sky-900/50 dark:text-sky-300">
        ⏳ върви…
      </span>
    );
  }
  if (status === "ok") {
    return (
      <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-xs font-semibold text-emerald-700 dark:bg-emerald-900/50 dark:text-emerald-300">
        ✓ ok
      </span>
    );
  }
  if (status === "failed") {
    return (
      <span className="rounded bg-red-100 px-1.5 py-0.5 text-xs font-semibold text-red-700 dark:bg-red-900/50 dark:text-red-300">
        ✗ грешка
      </span>
    );
  }
  return (
    <span className="rounded bg-slate-200 px-1.5 py-0.5 text-xs font-semibold text-slate-600 dark:bg-slate-700 dark:text-slate-300">
      не е пускан
    </span>
  );
}

export default function StatusPanel() {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);

  const refresh = useCallback(async () => {
    try {
      setData(await getStatus());
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    refresh();
    const t = setInterval(refresh, POLL_MS);
    return () => clearInterval(t);
  }, [open, refresh]);

  async function handleRefresh(providerId) {
    setBusy(providerId);
    setError(null);
    try {
      await triggerScrape(TRIGGER_KEY[providerId] ?? providerId);
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="mt-6 rounded-2xl border border-slate-300 bg-white shadow dark:border-slate-700 dark:bg-slate-900">
      <button
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-center justify-between px-4 py-3 text-sm font-bold text-slate-700 dark:text-slate-200"
      >
        <span>🔧 Статус на парсерите</span>
        <span aria-hidden className="text-slate-400">{open ? "▾" : "▸"}</span>
      </button>

      {open && (
        <div className="border-t border-slate-200 px-4 py-3 dark:border-slate-700">
          {error && (
            <p className="mb-3 rounded-lg bg-red-100 p-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-300">
              {error}
            </p>
          )}

          {data && (
            <>
              {/* Ollama is the dependency whose silent death empties the app. */}
              <p
                className={`mb-3 rounded-lg p-2 text-sm ${
                  data.ollama_ok
                    ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300"
                    : "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300"
                }`}
              >
                {data.ollama_ok
                  ? "● Ollama е достъпна — извличането работи."
                  : "● Ollama е недостъпна — извличането няма да върне нищо, докато не се пусне."}
              </p>

              <div className="space-y-2">
                {data.parsers.map((p) => (
                  <div
                    key={p.provider}
                    className="rounded-xl border border-slate-200 p-3 dark:border-slate-700"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-slate-800 dark:text-slate-100">
                        {p.name}
                      </span>
                      <StatusBadge status={p.last_status} running={p.running} />
                      <button
                        onClick={() => handleRefresh(p.provider)}
                        disabled={p.running || busy === p.provider}
                        className="ml-auto rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-700 disabled:opacity-50 dark:bg-slate-200 dark:text-slate-900 dark:hover:bg-white"
                      >
                        {p.running || busy === p.provider ? "Обновява…" : "Обнови"}
                      </button>
                    </div>
                    <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      Последно: {ago(p.last_finished ?? p.last_started)}
                      {p.last_status && (
                        <> · извлечени {p.last_parsed}, нови {p.last_added}</>
                      )}
                      {" · "}текущи обявления: <b>{p.current_outages}</b>
                    </div>
                    {p.last_error && (
                      <p className="mt-1 break-words rounded bg-red-50 p-1.5 text-xs text-red-700 dark:bg-red-950/50 dark:text-red-300">
                        {p.last_error}
                      </p>
                    )}
                  </div>
                ))}
              </div>

              <h3 className="mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                Лог на изпълненията
              </h3>
              {data.recent_runs.length === 0 ? (
                <p className="mt-1 text-xs text-slate-400">Още няма изпълнения.</p>
              ) : (
                <ul className="mt-1 max-h-56 space-y-1 overflow-y-auto font-mono text-xs">
                  {data.recent_runs.map((r, i) => (
                    <li
                      key={i}
                      className="flex flex-wrap gap-x-2 border-b border-slate-100 py-1 dark:border-slate-800"
                    >
                      <span className="text-slate-400">{fmtTime(r.started_at)}</span>
                      <span className="text-slate-600 dark:text-slate-300">
                        {r.provider}
                      </span>
                      <span
                        className={
                          r.status === "failed"
                            ? "text-red-600 dark:text-red-400"
                            : r.status === "running"
                            ? "text-sky-600 dark:text-sky-400"
                            : "text-emerald-600 dark:text-emerald-400"
                        }
                      >
                        {r.status}
                      </span>
                      <span className="text-slate-500">
                        {r.parsed}/{r.added}
                      </span>
                      {r.error && (
                        <span className="w-full break-words text-red-600 dark:text-red-400">
                          {r.error}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
          {!data && !error && (
            <p className="text-sm text-slate-400">Зареждам…</p>
          )}
        </div>
      )}
    </section>
  );
}
