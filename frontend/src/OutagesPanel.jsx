import { useMemo, useState } from "react";

// Chronological list of planned outages whose zone centre is inside the
// currently visible map area. Hover/focus on a row pulses the matching zone.

function fmtTime(iso) {
  return new Date(iso).toLocaleTimeString("bg-BG", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function dayKey(iso) {
  return new Date(iso).toDateString();
}

function dotColor(o) {
  if (o.utility === "water") return o.status === "active" ? "#0891b2" : "#22d3ee";
  return o.status === "active" ? "#f97316" : "#f59e0b";
}

function dayLabel(iso) {
  const d = new Date(iso);
  const today = new Date();
  const tomorrow = new Date(today);
  tomorrow.setDate(today.getDate() + 1);
  if (d.toDateString() === today.toDateString()) return "Днес";
  if (d.toDateString() === tomorrow.toDateString()) return "Утре";
  return d.toLocaleDateString("bg-BG", {
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
  });
}

export default function OutagesPanel({
  data,
  bounds,
  hoveredId,
  onHover,
  utilityFilter = "all",
}) {
  const [expandedId, setExpandedId] = useState(null);
  const groups = useMemo(() => {
    const all = (data?.outages ?? []).filter(
      (o) => utilityFilter === "all" || o.utility === utilityFilter
    );
    const visible = bounds
      ? all.filter((o) => bounds.contains([o.lat, o.lng]))
      : all;
    const sorted = [...visible].sort(
      (a, b) => new Date(a.start) - new Date(b.start)
    );
    const byDay = [];
    for (const o of sorted) {
      const key = dayKey(o.start);
      const last = byDay[byDay.length - 1];
      if (last && last.key === key) last.items.push(o);
      else byDay.push({ key, label: dayLabel(o.start), items: [o] });
    }
    return byDay;
  }, [data, bounds, utilityFilter]);

  const total = groups.reduce((n, g) => n + g.items.length, 0);

  return (
    <aside
      aria-label="Предстоящи спирания във видимия район"
      className="rounded-2xl border border-slate-300 bg-white shadow dark:border-slate-700 dark:bg-slate-900"
    >
      <h2 className="border-b border-slate-200 px-4 py-3 text-sm font-bold text-slate-700 dark:border-slate-700 dark:text-slate-200">
        📅 Предстоящи спирания{" "}
        <span className="font-normal text-slate-400 dark:text-slate-500">
          · {total} във видимия район
        </span>
      </h2>

      {total === 0 ? (
        <p className="px-4 py-6 text-center text-sm text-slate-400 dark:text-slate-500">
          Няма планови спирания във видимия район. Премести или отдалечи
          картата, за да видиш повече.
        </p>
      ) : (
        <div className="max-h-[60vh] min-h-0 overflow-y-auto lg:max-h-[calc(60vh+2rem)]">
          {groups.map((g) => (
            <section key={g.key}>
              <h3 className="sticky top-0 bg-slate-100 px-4 py-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:bg-slate-800 dark:text-slate-400">
                {g.label}
              </h3>
              <ul>
                {g.items.map((o) => {
                  const expanded = expandedId === o.id;
                  return (
                    <li
                      key={o.id}
                      tabIndex={0}
                      aria-expanded={expanded}
                      onClick={() => setExpandedId(expanded ? null : o.id)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setExpandedId(expanded ? null : o.id);
                        }
                      }}
                      onMouseEnter={() => onHover(o.id)}
                      onMouseLeave={() => onHover(null)}
                      onFocus={() => onHover(o.id)}
                      onBlur={() => onHover(null)}
                      className={`cursor-pointer border-b border-slate-100 px-4 py-2.5 text-sm outline-none transition-colors dark:border-slate-800 ${
                        hoveredId === o.id
                          ? "bg-amber-50 dark:bg-slate-800"
                          : "hover:bg-slate-50 dark:hover:bg-slate-800/60"
                      }`}
                    >
                      <div className="flex items-center gap-2">
                        <span aria-hidden className="shrink-0">
                          {o.utility === "water" ? "💧" : "⚡"}
                        </span>
                        <span
                          aria-hidden
                          className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
                          style={{ backgroundColor: dotColor(o) }}
                        />
                        <span className="font-semibold text-slate-800 dark:text-slate-100">
                          {fmtTime(o.start)}–{fmtTime(o.end)}
                        </span>
                        {o.status === "active" && (
                          <span className="rounded bg-orange-100 px-1.5 py-0.5 text-xs font-semibold text-orange-700 dark:bg-orange-900/50 dark:text-orange-300">
                            в момента
                          </span>
                        )}
                        <span
                          aria-hidden
                          className="ml-auto text-xs text-slate-400 dark:text-slate-500"
                        >
                          {expanded ? "▾" : "▸"}
                        </span>
                      </div>
                      <div className="mt-0.5 font-medium text-slate-700 dark:text-slate-300">
                        {o.city}
                      </div>
                      <div
                        className={`text-xs text-slate-500 dark:text-slate-400 ${
                          expanded ? "" : "line-clamp-2"
                        }`}
                      >
                        {o.area_text}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>
      )}
    </aside>
  );
}
