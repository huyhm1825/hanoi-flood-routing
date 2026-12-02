import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import RoutePanel from '../../src/components/RoutePanel';
import { I18nProvider } from '../../src/i18n';
import { formatExposure } from '../../src/utils/format';

vi.mock('../../src/api/routeApi', () => ({ reverseGeocode: vi.fn(), geocodeAddress: vi.fn() }));

function show(exposure: number, intersects: boolean) {
  const assessment = { warning_zone_count: intersects ? 1 : 0, warning_exposure_m: exposure,
    warning_intersects: intersects, nearest_warning_zone_distance_m: intersects ? 0 : 11 };
  const route = { id: 'r1', distance_m: 1000, duration_s: 300, assessment,
    route: { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [[105.8,21],[105.81,21]] } } };
  const result = { ...route, calculated_at: '2026-12-02T00:00:00Z', warnings: [], routes: [route],
    ranking_policy: 'budget', ranking_version: 'budget_depth_clearance_v2', ranking_parameters: { detour_budget_seconds: 120 } };
  const noop = vi.fn();
  render(<I18nProvider><RoutePanel {...({ origin: null, destination: null, vehicle: 'car', selection: { source: 'demo', include_real: false },
    zones: null, pickMode: null, history: [], state: { status: 'ok', result }, routes: [route], online: true, outdatedReason: null,
    onVehicleChange: noop, onSetOrigin: noop, onUseCurrentLocation: noop, onUpdateOriginLabel: noop,
    onSetDestination: noop, onPickMode: noop, onSwap: noop, onCompute: noop, onClear: noop,
    onSelectHistory: noop, onClearHistory: noop } as any)} /></I18nProvider>);
}

describe('route risk precision on screen', () => {
  it('does not display a positive sub-metre intersection as zero', () => {
    show(0.0197, true);
    expect(screen.getByText(/< 1 m trong vùng vàng/)).toBeTruthy();
    expect(formatExposure(0)).toBe('0 m');
  });
  it('identifies zero-length boundary contact separately from a dry route', () => {
    show(0, true);
    expect(screen.getByText(/chạm ranh giới vùng cảnh báo/)).toBeTruthy();
    expect(screen.getByText(/sau khi loại vùng đỏ/)).toBeTruthy();
  });
});
