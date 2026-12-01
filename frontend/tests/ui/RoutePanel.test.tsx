import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ComponentProps } from 'react';
import RoutePanel from '../../src/components/RoutePanel';
import { I18nProvider } from '../../src/i18n';
import { reverseGeocode } from '../../src/api/routeApi';

vi.mock('../../src/api/routeApi', () => ({ reverseGeocode: vi.fn(), geocodeAddress: vi.fn() }));
type Props = ComponentProps<typeof RoutePanel>;
const point = { lat: 21, lng: 105.8 };
const destination = { lat: 21.02, lng: 105.82 };
const pos = { coords: { latitude: point.lat, longitude: point.lng, accuracy: 20 } } as GeolocationPosition;

function props(changes: Partial<Props> = {}): Props {
  return { origin: null, destination: null, vehicle: 'car', selection: { source: 'demo', include_real: false },
    zones: null, pickMode: null, history: [], state: { status: 'idle' }, online: true, outdatedReason: null,
    onVehicleChange: vi.fn(), onSetOrigin: vi.fn(), onUseCurrentLocation: vi.fn(), onUpdateOriginLabel: vi.fn(),
    onSetDestination: vi.fn(), onPickMode: vi.fn(), onSwap: vi.fn(), onCompute: vi.fn(), onClear: vi.fn(),
    onSelectHistory: vi.fn(), onClearHistory: vi.fn(), ...changes };
}
function mount(p: Props) { return render(<I18nProvider><RoutePanel {...p} /></I18nProvider>); }
function gps() {
  const getCurrentPosition = vi.fn();
  vi.stubGlobal('navigator', { geolocation: { getCurrentPosition } });
  return getCurrentPosition;
}
function start() { fireEvent.click(screen.getByRole('button', { name: '📍 Vị trí hiện tại' })); }

describe('GPS request lifecycle in the real RoutePanel', () => {
  it('explains unsupported location without requesting an address', () => {
    vi.stubGlobal('navigator', {});
    mount(props()); start();
    expect(screen.getByRole('status').textContent).toMatch(/không hỗ trợ/i);
    expect(reverseGeocode).not.toHaveBeenCalled();
  });
  it('permission denied does not retry through the network fallback', () => {
    const get = gps(); const p = props(); mount(p); start();
    act(() => get.mock.calls[0][1]({ code: 1 }));
    expect(get).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('status').textContent).toMatch(/từ chối/);
    expect(p.onUseCurrentLocation).not.toHaveBeenCalled();
  });
  it('times out high accuracy, retries once, and preserves coordinates if reverse lookup fails', async () => {
    const get = gps(); const p = props(); mount(p); start();
    vi.mocked(reverseGeocode).mockRejectedValueOnce(new Error('502'));
    act(() => get.mock.calls[0][1]({ code: 3 }));
    expect(get).toHaveBeenCalledTimes(2);
    expect(get.mock.calls[1][2].enableHighAccuracy).toBe(false);
    await act(async () => { await get.mock.calls[1][0](pos); });
    expect(p.onUseCurrentLocation).toHaveBeenCalledWith(point);
    expect(p.onUpdateOriginLabel).not.toHaveBeenCalled();
  });
  it('shows a final location error after the fallback fails', () => {
    const get = gps(); mount(props()); start();
    act(() => get.mock.calls[0][1]({ code: 2 }));
    act(() => get.mock.calls[1][1]({ code: 3 }));
    expect(get).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('status').textContent).toMatch(/Không lấy được/);
    expect(screen.getByRole('button', { name: '📍 Vị trí hiện tại' }).hasAttribute('disabled')).toBe(false);
  });
  it.each(['Xóa', 'Chọn điểm đi', 'Đổi chiều'])('%s cancels a pending position callback', async (action) => {
    const get = gps(); const p = props(action === 'Đổi chiều' ? { origin: point, destination } : {});
    mount(p); start(); fireEvent.click(screen.getByRole('button', { name: action, exact: true }));
    await act(async () => { await get.mock.calls[0][0](pos); });
    expect(p.onUseCurrentLocation).not.toHaveBeenCalled();
    expect(reverseGeocode).not.toHaveBeenCalled();
  });
  it('selecting history cancels pending GPS', async () => {
    const get = gps(); const item = { id: 'history', origin: point, destination, vehicle: 'car' as const,
      distance_m: 500, duration_s: 100, savedAt: '2026-11-29T00:00:00Z' };
    const p = props({ history: [item] }); mount(p); start();
    fireEvent.click(screen.getByRole('button', { name: /Lịch sử tìm đường/ }));
    fireEvent.click(screen.getByRole('button', { name: /21.00000.*21.02000/ }));
    await act(async () => { await get.mock.calls[0][0](pos); });
    expect(p.onSelectHistory).toHaveBeenCalledWith(item);
    expect(p.onUseCurrentLocation).not.toHaveBeenCalled();
  });
  it('unmount ignores late GPS and does not call the address API', async () => {
    const get = gps(); const p = props(); const view = mount(p); start(); view.unmount();
    await act(async () => { await get.mock.calls[0][0](pos); });
    expect(p.onUseCurrentLocation).not.toHaveBeenCalled();
    expect(reverseGeocode).not.toHaveBeenCalled();
  });
  it('a delayed location uses the latest parent callback', async () => {
    const get = gps(); const p = props(); const view = mount(p); start();
    const latest = vi.fn();
    view.rerender(<I18nProvider><RoutePanel {...p} onUseCurrentLocation={latest} /></I18nProvider>);
    vi.mocked(reverseGeocode).mockResolvedValueOnce({ ...point, latitude: 21, longitude: 105.8, label: null, city: '', district: '' });
    await act(async () => { await get.mock.calls[0][0](pos); });
    expect(latest).toHaveBeenCalledWith(point);
    expect(p.onUseCurrentLocation).not.toHaveBeenCalled();
  });
  it('a delayed address cannot overwrite a manually selected origin', async () => {
    const get = gps(); const p = props(); const view = mount(p); start();
    let resolve!: (value: any) => void;
    vi.mocked(reverseGeocode).mockReturnValueOnce(new Promise(r => { resolve = r; }));
    act(() => { void get.mock.calls[0][0](pos); });
    view.rerender(<I18nProvider><RoutePanel {...p} origin={destination} /></I18nProvider>);
    await act(async () => { resolve({ label: 'Old address' }); });
    expect(p.onUpdateOriginLabel).not.toHaveBeenCalled();
  });
  it('updates the address normally when GPS still owns the current origin', async () => {
    const get = gps(); const p = props(); const view = mount(p); start();
    let finish!: (value: any) => void;
    vi.mocked(reverseGeocode).mockReturnValueOnce(new Promise(r => { finish = r; }));
    act(() => { void get.mock.calls[0][0](pos); });
    expect(p.onUseCurrentLocation).toHaveBeenCalledWith(point);
    view.rerender(<I18nProvider><RoutePanel {...p} origin={point} /></I18nProvider>);
    await act(async () => { finish({ label: 'Đường kiểm thử', latitude: 21, longitude: 105.8, city: '', district: '' }); });
    expect(p.onUpdateOriginLabel).toHaveBeenCalledExactlyOnceWith('Đường kiểm thử');
  });
  it('offline disables computation; a stale route warning is displayed immediately', () => {
    const p = props({ origin: point, destination, online: false, outdatedReason: 'dữ liệu đã đổi',
      state: { status: 'ok', result: { distance_m: 500, duration_s: 60, warnings: [],
        calculated_at: '2026-11-29T00:00:00Z' } as any } });
    mount(p);
    expect(screen.getByRole('button', { name: 'Tính lại tuyến' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByRole('alert').textContent).toContain('dữ liệu đã đổi');
  });
});
