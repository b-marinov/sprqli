import { useCallback, useEffect, useRef, useState } from "react";
import { Circle, CircleMarker, MapContainer, TileLayer, Tooltip } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { getGpsPosition, getMap, sendReport } from "./api.js";

const PLOVDIV = [42.1354, 24.7453];
const REFRESH_MS = 30_000;

// Color code: red = crowd reports (вероятна авария), orange = active
// planned outage, amber = upcoming planned outage.
const COLORS = {
  report: "#dc2626",
  active: "#f97316",
  upcoming: "#f59e0b",
};

function fmtDateTime(iso) {
  return new Date(iso).toLocaleString("bg-BG", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function Legend() {
  const item = (color, label, extra = {}) => (
    <div className="flex items-center gap-2">
      <span
        className="inline-block h-3 w-3 rounded-full"
        style={{ backgroundColor: color, ...extra }}
      />
      <span>{label}</span>
    </div>
  );
  return (
    <div className="absolute bottom-3 left-3 z-[1000] space-y-1 rounded-xl bg-white/90 p-3 text-xs shadow">
      {item(COLORS.report, "Сигнал от потребител (последния час)")}
      {item(COLORS.active, "Планово прекъсване — в момента")}
      {item(COLORS.upcoming, "Планово прекъсване — предстоящо")}
    </div>
  );
}

export default function MapView() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [gpsMsg, setGpsMsg] = useState(null);
  const [reporting, setReporting] = useState(false);
  const timerRef = useRef(null);

  const refresh = useCallback(async () => {
    try {
      setData(await getMap());
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    refresh();
    timerRef.current = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(timerRef.current);
  }, [refresh]);

  async function handleGpsReport() {
    setGpsMsg(null);
    setReporting(true);
    try {
      const { lat, lng } = await getGpsPosition();
      const r = await sendReport({ lat, lng });
      setGpsMsg(
        `Сигналът е приет за ${r.area ? `${r.area}, ` : ""}${r.city}. ` +
          `Общо ${r.reports_nearby_last_hour} от района през последния час.`
      );
      await refresh();
    } catch (err) {
      setGpsMsg(err.message);
    } finally {
      setReporting(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="relative overflow-hidden rounded-2xl border border-slate-300 shadow">
        <MapContainer
          center={PLOVDIV}
          zoom={12}
          style={{ height: "60vh", minHeight: 380 }}
          scrollWheelZoom
        >
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          {data?.outages.map((o) => (
            <Circle
              key={`o-${o.id}`}
              center={[o.lat, o.lng]}
              radius={o.radius_m}
              pathOptions={{
                color: COLORS[o.status],
                fillColor: COLORS[o.status],
                fillOpacity: 0.18,
                weight: 2,
                dashArray: o.status === "upcoming" ? "6 6" : undefined,
              }}
            >
              <Tooltip>
                <b>{o.status === "active" ? "В момента: " : "Предстоящо: "}</b>
                планово прекъсване
                <br />
                {fmtDateTime(o.start)} – {fmtDateTime(o.end)}
                <br />
                {o.city}: {o.area_text}
              </Tooltip>
            </Circle>
          ))}
          {data?.reports.map((r, i) => (
            <CircleMarker
              key={`r-${i}`}
              center={[r.lat, r.lng]}
              radius={r.location_source === "gps" ? 8 : 12}
              pathOptions={{
                color: COLORS.report,
                fillColor: COLORS.report,
                // fresher reports show stronger
                fillOpacity: Math.max(0.25, 0.85 - r.minutes_ago / 90),
                weight: 1,
              }}
            >
              <Tooltip>
                Сигнал преди {r.minutes_ago} мин
                {r.location_source === "area" && " (по квартал, без точна локация)"}
              </Tooltip>
            </CircleMarker>
          ))}
          <Legend />
        </MapContainer>
      </div>

      <button
        onClick={handleGpsReport}
        disabled={reporting}
        className="w-full rounded-xl bg-red-600 px-4 py-3 text-lg font-semibold text-white hover:bg-red-700 disabled:opacity-50"
      >
        {reporting ? "Изпращам…" : "📍 Токът спря тук — съобщи от моята локация"}
      </button>

      {gpsMsg && (
        <p className="rounded-xl bg-slate-200 p-3 text-sm text-slate-700">{gpsMsg}</p>
      )}
      {error && (
        <p className="rounded-xl bg-red-100 p-3 text-sm text-red-800">{error}</p>
      )}
      {data && (
        <p className="text-center text-xs text-slate-400">
          {data.outages.length} планови прекъсвания · {data.reports.length} сигнала
          (последния час) · обновява се на всеки 30 сек
        </p>
      )}
    </div>
  );
}
