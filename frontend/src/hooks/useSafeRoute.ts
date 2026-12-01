import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../api/client';
import { requestSafeRoute } from '../api/routeApi';
import type { Lang, LatLng, RouteHistoryItem, RouteResponse, SourceSelection, VehicleType } from '../types';

export interface RouteState {
  status: 'idle' | 'loading' | 'ok' | 'no_route' | 'error';
  result?: RouteResponse;
  error?: string;
  message?: string;
  /** Phiên bản dữ liệu ngập tại lúc người dùng bấm tính */
  floodVersion?: string | null;
  /** Tuyến đang được chọn trong danh sách routes (mặc định 0) */
  selectedRouteIndex?: number;
}

const ROUTE_CACHE_KEY = 'flood_last_route_cache_v1';
const HISTORY_STORAGE_KEY = 'flood_route_history_v1';
const MAX_HISTORY = 10;

interface CachedRouteEntry {
  state: RouteState;
  origin: LatLng;
  destination: LatLng;
  vehicle: VehicleType;
  selection: SourceSelection;
}

export function loadCachedRoute(selection: SourceSelection): CachedRouteEntry | null {
  try {
    const raw = sessionStorage.getItem(ROUTE_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as CachedRouteEntry;
    if (
      parsed?.state?.status === 'ok' &&
      parsed.selection?.source === selection.source &&
      Boolean(parsed.selection?.include_real) === Boolean(selection.include_real)
    ) {
      return parsed;
    }
  } catch {
    // Ignore corrupted storage entries.
  }
  return null;
}

function isHistoryItem(value: unknown): value is RouteHistoryItem {
  if (!value || typeof value !== 'object') return false;
  const item = value as Partial<RouteHistoryItem>;
  const validPoint = (p: LatLng | undefined) => !!p &&
    typeof p.lat === 'number' && Number.isFinite(p.lat) && Math.abs(p.lat) <= 90 &&
    typeof p.lng === 'number' && Number.isFinite(p.lng) && Math.abs(p.lng) <= 180;
  return typeof item.id === 'string' && item.id.length > 0 &&
    validPoint(item.origin) && validPoint(item.destination) &&
    ['car', 'motorcycle', 'pedestrian'].includes(item.vehicle ?? '') &&
    typeof item.distance_m === 'number' && Number.isFinite(item.distance_m) && item.distance_m >= 0 &&
    typeof item.duration_s === 'number' && Number.isFinite(item.duration_s) && item.duration_s >= 0 &&
    typeof item.savedAt === 'string' && Number.isFinite(Date.parse(item.savedAt)) &&
    (item.originLabel === undefined || typeof item.originLabel === 'string') &&
    (item.destinationLabel === undefined || typeof item.destinationLabel === 'string');
}

function readHistory(): RouteHistoryItem[] {
  try {
    const raw = localStorage.getItem(HISTORY_STORAGE_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr.filter(isHistoryItem).slice(0, MAX_HISTORY) : [];
  } catch {
    return [];
  }
}

export function useSafeRoute(initialState?: RouteState) {
  const [state, setState] = useState<RouteState>(initialState ?? { status: 'idle' });
  const [history, setHistory] = useState<RouteHistoryItem[]>(readHistory);
  const ctrlRef = useRef<AbortController | null>(null);

  useEffect(() => () => ctrlRef.current?.abort(), []);

  const clearHistory = useCallback(() => {
    setHistory([]);
    try { localStorage.removeItem(HISTORY_STORAGE_KEY); } catch { /* In-memory history still clears. */ }
  }, []);

  const request = useCallback(
    async (
      origin: LatLng,
      destination: LatLng,
      floodVersion: string | null,
      selection: SourceSelection,
      vehicle: VehicleType = 'motorcycle',
      lang: Lang = 'vi',
      labels?: { originLabel?: string; destinationLabel?: string },
    ) => {
      ctrlRef.current?.abort();
      const ctrl = new AbortController();
      ctrlRef.current = ctrl;
      setState({ status: 'loading', floodVersion });
      try {
        const result = await requestSafeRoute(
          {
            ...selection,
            vehicle,
            lang,
            start: { latitude: origin.lat, longitude: origin.lng },
            end: { latitude: destination.lat, longitude: destination.lng },
          },
          ctrl.signal,
        );
        if (ctrl.signal.aborted) return;
        const nextState: RouteState = { status: 'ok', result, floodVersion, selectedRouteIndex: 0 };
        setState(nextState);
        try {
          const cache: CachedRouteEntry = { state: nextState, origin, destination, vehicle, selection };
          sessionStorage.setItem(ROUTE_CACHE_KEY, JSON.stringify(cache));
        } catch {
          // Ignore storage quota issues.
        }
        setHistory((prev) => {
          const id = `${origin.lat.toFixed(4)},${origin.lng.toFixed(4)}->${destination.lat.toFixed(4)},${destination.lng.toFixed(4)}:${vehicle}`;
          const item: RouteHistoryItem = {
            id,
            origin,
            destination,
            originLabel: labels?.originLabel,
            destinationLabel: labels?.destinationLabel,
            vehicle,
            distance_m: result.distance_m,
            duration_s: result.duration_s,
            savedAt: result.calculated_at,
          };
          const deduped = [item, ...prev.filter((x) => x.id !== id)].slice(0, MAX_HISTORY);
          try {
            localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(deduped));
          } catch {
            // Ignore storage quota issues.
          }
          return deduped;
        });
      } catch (e) {
        if (ctrl.signal.aborted || (e instanceof ApiError && e.kind === 'aborted')) return;
        if (e instanceof ApiError && e.code === 'NO_SUITABLE_ROUTE') {
          setState({ status: 'no_route', message: e.message, floodVersion });
        } else {
          setState({ status: 'error', error: e instanceof Error ? e.message : 'Lỗi không xác định', floodVersion });
        }
      }
    },
    [],
  );

  const selectRoute = useCallback((index: number) => {
    setState((prev) => {
      if (prev.status !== 'ok') return prev;
      const next: RouteState = { ...prev, selectedRouteIndex: index };
      try {
        const raw = sessionStorage.getItem(ROUTE_CACHE_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          parsed.state = next;
          sessionStorage.setItem(ROUTE_CACHE_KEY, JSON.stringify(parsed));
        }
      } catch {}
      return next;
    });
  }, []);

  const clear = useCallback(() => {
    ctrlRef.current?.abort();
    setState({ status: 'idle' });
    try { sessionStorage.removeItem(ROUTE_CACHE_KEY); } catch { /* The visible route still clears. */ }
  }, []);

  return { state, history, request, clear, clearHistory, selectRoute };
}
