import { act, renderHook } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { useSafeRoute } from '../../src/hooks/useSafeRoute';
import { requestSafeRoute } from '../../src/api/routeApi';

vi.mock('../../src/api/routeApi', () => ({ requestSafeRoute: vi.fn() }));
const origin = { lat: 21, lng: 105.8 };
const destination = { lat: 21.02, lng: 105.82 };
const selection = { source: 'demo' as const, include_real: false };
const response = { distance_m: 500, duration_s: 100, calculated_at: '2026-11-29T00:00:00Z' } as any;

it('clear cancels a request and late success cannot resurrect the route or cache', async () => {
  let finish!: (value: any) => void;
  vi.mocked(requestSafeRoute).mockReturnValueOnce(new Promise(r => { finish = r; }));
  const { result } = renderHook(() => useSafeRoute());
  let pending!: Promise<void>;
  act(() => { pending = result.current.request(origin, destination, 'v1', selection); });
  act(() => result.current.clear());
  await act(async () => { finish(response); await pending; });
  expect(result.current.state.status).toBe('idle');
  expect(result.current.history).toEqual([]);
  expect(sessionStorage.getItem('flood_last_route_cache_v1')).toBeNull();
});
it('an old request failure cannot overwrite a newer successful route', async () => {
  let reject!: (error: Error) => void;
  vi.mocked(requestSafeRoute).mockReturnValueOnce(new Promise((_, r) => { reject = r; })).mockResolvedValueOnce(response);
  const { result } = renderHook(() => useSafeRoute());
  let pending!: Promise<void>;
  act(() => { pending = result.current.request(origin, destination, 'v1', selection); });
  await act(async () => { await result.current.request(destination, origin, 'v2', selection); });
  await act(async () => { reject(new Error('Old timeout')); await pending; });
  expect(result.current.state.status).toBe('ok');
  expect(result.current.state.floodVersion).toBe('v2');
  expect(result.current.history).toHaveLength(1);
});
it('clear and clearHistory still work when browser storage deletion is blocked', () => {
  const { result } = renderHook(() => useSafeRoute());
  vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => { throw new DOMException('Storage blocked', 'SecurityError'); });
  expect(() => act(() => result.current.clear())).not.toThrow();
  expect(() => act(() => result.current.clearHistory())).not.toThrow();
  expect(result.current.state.status).toBe('idle');
  expect(result.current.history).toEqual([]);
});
it('invalid saved history entries cannot crash the route list', () => {
  localStorage.setItem('flood_route_history_v1', JSON.stringify([null, {}, { id: 'bad', origin: { lat: 500, lng: 105 } }]));
  const { result } = renderHook(() => useSafeRoute());
  expect(result.current.history).toEqual([]);
});
it('valid saved history survives filtering and zero distance is valid', () => {
  const item = { id: 'valid', origin, destination, vehicle: 'car', distance_m: 0, duration_s: 0,
    savedAt: '2026-11-29T00:00:00Z' };
  localStorage.setItem('flood_route_history_v1', JSON.stringify([null, item, { ...item, id: 'bad', vehicle: 'plane' }]));
  const { result } = renderHook(() => useSafeRoute());
  expect(result.current.history).toEqual([item]);
});
