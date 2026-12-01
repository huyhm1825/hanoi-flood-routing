import { useEffect, useRef } from 'react';
import { Circle, CircleMarker, GeoJSON, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from 'react-leaflet';
import { divIcon, type LatLngTuple, type Marker as LeafletMarker } from 'leaflet';
import type { FeatureCollection } from 'geojson';
import { MAP_CENTER, MAP_ZOOM, TILE_ATTRIBUTION, TILE_URL } from '../config';
import type { LatLng, Station } from '../types';
import { formatDistance, formatDuration, formatTime } from '../utils/format';
import { LEVEL_INFO, QUALITY_LABEL, displayLevel, originLabel, predictionStatusLabel } from '../utils/status';

export type PickMode = 'origin' | 'destination' | 'demo' | null;

export interface MapRouteItem {
  id: number | string;
  path: LatLngTuple[];
  distance_m: number;
  duration_s: number;
  is_primary?: boolean;
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

interface Props {
  stations: Station[];
  zones: FeatureCollection | null;
  zonesKey: string;
  origin: LatLng | null;
  focusOriginKey?: number;
  destination: LatLng | null;
  routePath: LatLngTuple[] | null;
  allRoutes?: MapRouteItem[];
  selectedRouteIndex?: number;
  onSelectRoute?: (index: number) => void;
  routeOutdated: boolean;
  pickMode: PickMode;
  selectedId: string | null;
  onPick: (p: LatLng) => void;
  onSelectStation: (id: string) => void;
  onMoveDemo?: (id: string, position: LatLng) => void;
  /** Cho phép kéo marker trạm thật (trang cấu hình trạm). */
  onMoveStation?: (id: string, position: LatLng) => void;
}

function ClickPicker({ enabled, onPick }: { enabled: boolean; onPick: (p: LatLng) => void }) {
  useMapEvents({ click: (e) => enabled && onPick({ lat: e.latlng.lat, lng: e.latlng.lng }) });
  return null;
}

function FitRoute({ path }: { path: LatLngTuple[] | null }) {
  const map = useMap();
  useEffect(() => {
    if (path && path.length > 1) map.fitBounds(path, { padding: [40, 40] });
  }, [path, map]);
  return null;
}

function FitStations({ stations }: { stations: Station[] }) {
  const map = useMap();
  const fitted = useRef(false);
  useEffect(() => {
    if (fitted.current || stations.length === 0) return;
    map.fitBounds(stations.map((s): LatLngTuple => [s.latitude, s.longitude]), { padding: [40, 40], maxZoom: 15 });
    fitted.current = true;
  }, [stations, map]);
  return null;
}

function FocusOrigin({ origin, focusKey }: { origin: LatLng | null; focusKey?: number }) {
  const map = useMap();
  useEffect(() => {
    if (!focusKey || !origin) return;
    map.setView([origin.lat, origin.lng], Math.max(map.getZoom(), 15));
  }, [focusKey, map]);
  return null;
}

export default function MapView(p: Props) {
  return (
    <MapContainer center={MAP_CENTER} zoom={MAP_ZOOM} className={`map${p.pickMode ? ' picking' : ''}`}>
      <TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION} maxZoom={19} />
      <ClickPicker enabled={p.pickMode !== null} onPick={p.onPick} />
      <FitRoute path={p.routePath} />
      <FitStations stations={p.stations} />
      <FocusOrigin origin={p.origin} focusKey={p.focusOriginKey} />

      {p.zones && (
        <GeoJSON
          key={p.zonesKey}
          data={p.zones}
          style={(f) => {
            const isPred = f?.properties?.is_predicted;
            return {
              color: isPred ? '#a855f7' : '#8e1b16',
              weight: 2,
              dashArray: isPred ? '4 4' : '6 4',
              fillColor: isPred ? '#a855f7' : '#c8312b',
              fillOpacity: isPred ? 0.22 : 0.28,
            };
          }}
          onEachFeature={(f, layer) => {
            const raw = f?.properties?.warning_message || (f?.properties?.is_predicted ? '🤖 AI Dự báo nguy cơ ngập lụt đỏ' : 'Vùng cấm đi qua');
            layer.bindTooltip(escapeHtml(String(raw)));
          }}
        />
      )}

      {p.allRoutes && p.allRoutes.length > 1 && p.allRoutes.map((rt, idx) => {
        if (idx === (p.selectedRouteIndex ?? 0)) return null;
        return (
          <Polyline
            key={`alt-route-${rt.id}`}
            positions={rt.path}
            pathOptions={{
              color: '#64748b',
              weight: 6,
              opacity: 0.85,
            }}
            eventHandlers={{
              click: () => p.onSelectRoute?.(idx),
              mouseover: (e) => {
                e.target.setStyle({ color: '#334155', weight: 8, opacity: 1.0 });
              },
              mouseout: (e) => {
                e.target.setStyle({ color: '#64748b', weight: 6, opacity: 0.85 });
              },
            }}
          >
            <Tooltip sticky>
              {`Tuyến ${idx + 1}: ${formatDistance(rt.distance_m)} · ${formatDuration(rt.duration_s)} (Bấm để chọn)`}
            </Tooltip>
          </Polyline>
        );
      })}

      {p.routePath && (
        <Polyline
          positions={p.routePath}
          pathOptions={
            p.routeOutdated
              ? { color: '#8a949e', weight: 8, opacity: 0.85, dashArray: '10 8' }
              : { color: '#0284c7', weight: 8, opacity: 1.0 }
          }
        >
          {p.allRoutes && p.allRoutes.length > 1 && (
            <Tooltip sticky>
              {(p.selectedRouteIndex ?? 0) === 0 ? 'Tuyến 1 (Đề xuất - Đang chọn)' : `Tuyến ${(p.selectedRouteIndex ?? 0) + 1} (Đang chọn)`}
            </Tooltip>
          )}
        </Polyline>
      )}

      {p.stations.filter((s) => displayLevel(s) === 'warning' && s.exclusion_radius_m).map((s) => (
        <Circle key={`warning-${s.source}-${s.id}`} center={[s.latitude, s.longitude]}
          radius={s.exclusion_radius_m!} interactive={false}
          pathOptions={{ color: '#d69e00', weight: 2, fillColor: '#facc15', fillOpacity: 0.18, dashArray: '4 4' }} />
      ))}
      {p.stations.map((s) => {
        const lv = displayLevel(s);
        const selected = s.id === p.selectedId;
        if (s.source === 'demo') {
          return (
            <Marker
              key={s.id}
              position={[s.latitude, s.longitude]}
              icon={divIcon({
                className: 'demo-map-marker',
                html: `<span style="background:${LEVEL_INFO[lv].color}">${lv === 'predicted_danger' ? '⚡' : '💧'}</span>`,
                iconSize: [24, 24],
                iconAnchor: [12, 12],
              })}
              draggable={!!p.onMoveDemo}
              eventHandlers={{
                click: () => p.onSelectStation(s.id),
                dragend: (event) => {
                  const location = (event.target as LeafletMarker).getLatLng();
                  p.onMoveDemo?.(s.id, { lat: location.lat, lng: location.lng });
                },
              }}
            >
              <Tooltip>
                <strong>{s.name}</strong><br />
                Kịch bản mô phỏng · {LEVEL_INFO[lv].label} · {s.water_depth_cm} cm
                {s.ai_prediction && (
                  <div>
                    <strong>AI (huấn luyện mô phỏng):</strong> +15p: {s.ai_prediction.predicted_15m} cm · +30p: {s.ai_prediction.predicted_30m} cm
                  </div>
                )}
              </Tooltip>
            </Marker>
          );
        }
        const tooltip = (
          <>
            <strong>{s.name}</strong> · {originLabel(s.data_origin)}
            <br />
            {LEVEL_INFO[lv].label}
            {s.water_depth_cm != null && s.data_quality !== 'missing' ? `, ${s.water_depth_cm} cm` : ''}
            <br />
            {QUALITY_LABEL[s.data_quality]} · {formatTime(s.measured_at ?? s.received_at)}
            <br />
            {s.ai_prediction ? `AI (mô phỏng): +15p ${s.ai_prediction.predicted_15m} cm · +30p ${s.ai_prediction.predicted_30m} cm` : predictionStatusLabel(s.prediction_status)}
          </>
        );
        const style = {
          fillColor: LEVEL_INFO[lv].color,
          fillOpacity: s.data_quality === 'fresh' ? 0.95 : 0.55,
          color: selected ? '#12263a' : '#ffffff',
          weight: selected ? 3 : 2,
          dashArray: s.data_quality === 'fresh' ? undefined : '3 3',
        };
        if (p.onMoveStation) {
          return (
            <Marker
              key={s.id}
              position={[s.latitude, s.longitude]}
              draggable
              icon={divIcon({
                className: 'demo-map-marker',
                html: `<span style="background:${LEVEL_INFO[lv].color}">T</span>`,
                iconSize: [24, 24],
                iconAnchor: [12, 12],
              })}
              eventHandlers={{
                click: () => p.onSelectStation(s.id),
                dragend: (event) => {
                  const location = (event.target as LeafletMarker).getLatLng();
                  p.onMoveStation?.(s.id, { lat: location.lat, lng: location.lng });
                },
              }}
            >
              <Tooltip>{tooltip}</Tooltip>
            </Marker>
          );
        }
        return (
          <CircleMarker
            key={s.id}
            center={[s.latitude, s.longitude]}
            radius={selected ? 12 : 9}
            eventHandlers={{ click: () => p.onSelectStation(s.id) }}
            pathOptions={style}
          >
            <Tooltip>{tooltip}</Tooltip>
          </CircleMarker>
        );
      })}

      {p.origin && (
        <CircleMarker center={[p.origin.lat, p.origin.lng]} radius={8} pathOptions={{ color: '#fff', weight: 3, fillColor: '#0b6b8a', fillOpacity: 1 }}>
          <Tooltip permanent direction="top">Điểm đi</Tooltip>
        </CircleMarker>
      )}
      {p.destination && (
        <CircleMarker center={[p.destination.lat, p.destination.lng]} radius={8} pathOptions={{ color: '#fff', weight: 3, fillColor: '#12263a', fillOpacity: 1 }}>
          <Tooltip permanent direction="top">Điểm đến</Tooltip>
        </CircleMarker>
      )}
    </MapContainer>
  );
}
