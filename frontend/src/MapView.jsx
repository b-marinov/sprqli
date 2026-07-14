import { useEffect, useState } from "react";
import {
  Circle,
  CircleMarker,
  MapContainer,
  Popup,
  TileLayer,
  Tooltip,
  useMap,
  useMapEvents,
} from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { deleteReport, getGpsPosition, sendReport } from "./api.js";

const PLOVDIV = [42.1354, 24.7453];

// Color code: red = crowd reports (вероятна авария), orange = active
// planned outage, amber = upcoming planned outage, blue = you / your report.
const COLORS = {
  report: "#dc2626",
  active: "#f97316",
  upcoming: "#f59e0b",
  water_active: "#0891b2",
  water_upcoming: "#22d3ee",
  me: "#2563eb",
};

// Colour by utility + status (power = orange/amber, water = teal/cyan).
function outageColor(o) {
  if (o.utility === "water") {
    return o.status === "active" ? COLORS.water_active : COLORS.water_upcoming;
  }
  return o.status === "active" ? COLORS.active : COLORS.upcoming;
}

const TILES = {
  light: {
    url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  },
  dark: {
    url: "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>',
  },
};

function fmtDateTime(iso) {
  return new Date(iso).toLocaleString("bg-BG", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

// Recenters the map on the given position whenever `signal` changes.
function Recenter({ pos, signal }) {
  const map = useMap();
  useEffect(() => {
    if (pos) map.setView([pos.lat, pos.lng], Math.max(map.getZoom(), 14));
  }, [signal]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

// Reports the visible map area up so the outages panel can filter to it.
function BoundsTracker({ onBounds }) {
  const map = useMapEvents({
    moveend: () => onBounds(map.getBounds()),
    zoomend: () => onBounds(map.getBounds()),
  });
  useEffect(() => {
    onBounds(map.getBounds());
  }, [map, onBounds]);
  return null;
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
    <div className="absolute bottom-3 left-3 z-[1000] space-y-1 rounded-xl bg-white/90 p-3 text-xs shadow dark:bg-slate-800/90 dark:text-slate-200">
      {item(COLORS.me, "Моята локация")}
      {item(COLORS.report, "Зона — вероятна авария (много сигнали)")}
      {item(COLORS.report, "Сигнал от потребител", { border: "2px solid #fff" })}
      {item(COLORS.active, "⚡ Ток — в момента")}
      {item(COLORS.upcoming, "⚡ Ток — предстоящо")}
      {item(COLORS.water_active, "💧 Вода — в момента")}
      {item(COLORS.water_upcoming, "💧 Вода — предстоящо")}
    </div>
  );
}

export default function MapView({
  data,
  error,
  refresh,
  dark,
  hoveredId,
  onBoundsChange,
  utilityFilter = "all",
}) {
  const [gpsMsg, setGpsMsg] = useState(null);
  const [reporting, setReporting] = useState(false);
  const [myPos, setMyPos] = useState(null);
  const [recenter, setRecenter] = useState(0);

  // Live "you are here" marker; auto-centers on the first fix.
  useEffect(() => {
    if (!navigator.geolocation) return;
    let first = true;
    const id = navigator.geolocation.watchPosition(
      (p) => {
        setMyPos({
          lat: p.coords.latitude,
          lng: p.coords.longitude,
          acc: p.coords.accuracy,
        });
        if (first) {
          first = false;
          setRecenter((n) => n + 1);
        }
      },
      () => {},
      { enableHighAccuracy: true, maximumAge: 15_000, timeout: 20_000 }
    );
    return () => navigator.geolocation.clearWatch(id);
  }, []);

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

  async function handleDelete(id) {
    setGpsMsg(null);
    try {
      await deleteReport(id);
      setGpsMsg("Сигналът беше изтрит.");
      await refresh();
    } catch (err) {
      setGpsMsg(err.message);
    }
  }

  const tiles = dark ? TILES.dark : TILES.light;

  return (
    <div className="space-y-3">
      <div className="relative overflow-hidden rounded-2xl border border-slate-300 shadow dark:border-slate-700">
        <MapContainer
          center={PLOVDIV}
          zoom={12}
          style={{ height: "60vh", minHeight: 380 }}
          scrollWheelZoom
        >
          {/* key remounts the layer when the theme flips */}
          <TileLayer
            key={dark ? "dark" : "light"}
            attribution={tiles.attribution}
            url={tiles.url}
          />
          <Recenter pos={myPos} signal={recenter} />
          <BoundsTracker onBounds={onBoundsChange} />

          {data?.outages
            .filter((o) => utilityFilter === "all" || o.utility === utilityFilter)
            .map((o) => {
            const hovered = hoveredId === o.id;
            const color = outageColor(o);
            const what =
              o.utility === "water" ? "на водата 💧" : "на тока ⚡";
            const tooltip = (
              <Tooltip>
                <b>{o.status === "active" ? "В момента: " : "Предстоящо: "}</b>
                прекъсване {what}
                <br />
                {fmtDateTime(o.start)} – {fmtDateTime(o.end)}
                <br />
                {o.city}: {o.area_text}
              </Tooltip>
            );
            const style = {
              color,
              fillColor: color,
              weight: 2,
            };
            // Geocoded streets -> one small circle per street instead of the
            // settlement-wide zone. className must be a direct prop, not in
            // pathOptions: react-leaflet applies pathOptions via Leaflet's
            // setStyle(), which ignores className. The key remounts the circle
            // when hover flips so the class is applied at creation.
            if (o.points?.length) {
              return o.points.map(([lat, lng], i) => (
                <Circle
                  key={`o-${o.id}-${i}-${hovered ? "pulse" : "still"}`}
                  center={[lat, lng]}
                  radius={o.point_radius_m}
                  className={hovered ? "zone-pulse" : undefined}
                  pathOptions={{ ...style, fillOpacity: 0.3 }}
                >
                  {tooltip}
                </Circle>
              ));
            }
            return (
              <Circle
                key={`o-${o.id}-${hovered ? "pulse" : "still"}`}
                center={[o.lat, o.lng]}
                radius={o.radius_m}
                className={hovered ? "zone-pulse" : undefined}
                pathOptions={{
                  ...style,
                  // Approximate (whole-city) zones stay faint + dashed so they
                  // read as "somewhere here", not a solid outage over the city.
                  fillOpacity: o.approximate ? 0.05 : 0.18,
                  weight: o.approximate ? 1.5 : 2,
                  dashArray:
                    o.approximate || (o.status === "upcoming" && !hovered)
                      ? "4 8"
                      : undefined,
                }}
              >
                {tooltip}
              </Circle>
            );
          })}

          {/* Dense clusters of reports -> a single "probable outage" zone. */}
          {data?.report_zones?.map((z, i) => (
            <Circle
              key={`z-${i}`}
              center={[z.lat, z.lng]}
              radius={z.radius_m}
              pathOptions={{
                color: COLORS.report,
                fillColor: COLORS.report,
                fillOpacity: 0.22,
                weight: 2,
              }}
            >
              <Tooltip>
                <b>{z.count} сигнала наблизо</b> — вероятна авария
                <br />
                най-нов преди {z.minutes_ago} мин
              </Tooltip>
            </Circle>
          ))}

          {data?.reports.map((r) => (
            <CircleMarker
              key={`r-${r.id}`}
              center={[r.lat, r.lng]}
              radius={r.mine ? 9 : r.location_source === "gps" ? 8 : 12}
              pathOptions={{
                color: r.mine ? COLORS.me : COLORS.report,
                fillColor: COLORS.report,
                fillOpacity: r.mine
                  ? 0.9
                  : Math.max(0.25, 0.85 - r.minutes_ago / 90),
                weight: r.mine ? 3 : 1,
              }}
            >
              {r.mine ? (
                <Popup>
                  <div className="space-y-2 text-center">
                    <div className="text-sm">Твоят сигнал (преди {r.minutes_ago} мин)</div>
                    <button
                      onClick={() => handleDelete(r.id)}
                      className="rounded-lg bg-red-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-red-700"
                    >
                      🗑 Изтрий сигнала
                    </button>
                  </div>
                </Popup>
              ) : (
                <Tooltip>
                  Сигнал преди {r.minutes_ago} мин
                  {r.location_source === "area" && " (по квартал, без точна локация)"}
                </Tooltip>
              )}
            </CircleMarker>
          ))}

          {myPos && (
            <>
              <Circle
                center={[myPos.lat, myPos.lng]}
                radius={Math.max(myPos.acc || 0, 30)}
                pathOptions={{
                  color: COLORS.me,
                  fillColor: COLORS.me,
                  fillOpacity: 0.1,
                  weight: 1,
                }}
              />
              <CircleMarker
                center={[myPos.lat, myPos.lng]}
                radius={7}
                pathOptions={{
                  color: "#fff",
                  fillColor: COLORS.me,
                  fillOpacity: 1,
                  weight: 2,
                }}
              >
                <Tooltip>Ти си тук</Tooltip>
              </CircleMarker>
            </>
          )}
          <Legend />
        </MapContainer>

        {myPos && (
          <button
            onClick={() => setRecenter((n) => n + 1)}
            className="absolute right-3 top-3 z-[1000] rounded-xl bg-white/90 px-3 py-2 text-sm font-semibold text-slate-700 shadow hover:bg-white dark:bg-slate-800/90 dark:text-slate-200 dark:hover:bg-slate-700"
          >
            📍 Центрирай върху мен
          </button>
        )}
      </div>

      <button
        onClick={handleGpsReport}
        disabled={reporting}
        className="w-full rounded-xl bg-red-600 px-4 py-3 text-lg font-semibold text-white hover:bg-red-700 disabled:opacity-50"
      >
        {reporting ? "Изпращам…" : "📍 Токът спря тук — съобщи от моята локация"}
      </button>

      {gpsMsg && (
        <p className="rounded-xl bg-slate-200 p-3 text-sm text-slate-700 dark:bg-slate-800 dark:text-slate-300">
          {gpsMsg}
        </p>
      )}
      {error && (
        <p className="rounded-xl bg-red-100 p-3 text-sm text-red-800 dark:bg-red-950 dark:text-red-300">
          {error}
        </p>
      )}
      {data && (
        <p className="text-center text-xs text-slate-400 dark:text-slate-500">
          {data.outages.length} планови прекъсвания ·{" "}
          {data.reports.length + (data.report_zones?.length ?? 0)} сигнала/зони
          (последния час) · обновява се на всеки 30 сек
        </p>
      )}
    </div>
  );
}
