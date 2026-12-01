import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import AddressSearch from '../../src/components/AddressSearch';
import { I18nProvider } from '../../src/i18n';
import { geocodeAddress } from '../../src/api/routeApi';

vi.mock('../../src/api/routeApi', () => ({ geocodeAddress: vi.fn() }));
beforeEach(() => vi.useFakeTimers());
const item = { label: 'Hà Nội', latitude: 21, longitude: 105.8, city: 'Hà Nội', district: '' };
function mount() {
  const onSelect = vi.fn();
  render(<I18nProvider><AddressSearch onSelect={onSelect} /></I18nProvider>);
  return onSelect;
}
async function type(value: string) {
  fireEvent.change(screen.getByRole('searchbox'), { target: { value } });
  await act(async () => { await vi.advanceTimersByTimeAsync(350); });
}
it('shows an upstream error on the first search instead of silently hiding it', async () => {
  vi.mocked(geocodeAddress).mockRejectedValueOnce(new Error('Dịch vụ địa chỉ tạm gián đoạn'));
  mount(); await type('Hanoi');
  expect(screen.getByText('Dịch vụ địa chỉ tạm gián đoạn')).toBeTruthy();
});
it('selecting an address does not immediately search again and reopen the dropdown', async () => {
  vi.mocked(geocodeAddress).mockResolvedValue([item]);
  const selected = mount(); await type('Hanoi');
  fireEvent.click(screen.getByRole('button', { name: /Hà Nội/ }));
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  expect(selected).toHaveBeenCalledWith({ lat: 21, lng: 105.8 }, 'Hà Nội');
  expect(geocodeAddress).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('listbox')).toBeNull();
  await type('Hanoi new');
  expect(geocodeAddress).toHaveBeenCalledTimes(2);
});
it('out-of-order search results never replace a newer query', async () => {
  let old!: (value: any) => void;
  vi.mocked(geocodeAddress).mockReturnValueOnce(new Promise(r => { old = r; })).mockResolvedValueOnce([item]);
  mount(); await type('old'); await type('new');
  await act(async () => { old([{ ...item, label: 'Outdated' }]); });
  expect(screen.getByRole('button', { name: /Hà Nội/ })).toBeTruthy();
  expect(screen.queryByText('Outdated')).toBeNull();
});
it('old options disappear immediately while a different query is debouncing', async () => {
  vi.mocked(geocodeAddress).mockResolvedValue([item]);
  mount(); await type('Hanoi');
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'New street' } });
  expect(screen.queryByRole('button', { name: /Hà Nội/ })).toBeNull();
});
it.each(['Escape', 'outside'])('a pending response does not reopen suggestions after %s', async (dismiss) => {
  let finish!: (value: any) => void;
  vi.mocked(geocodeAddress).mockReturnValueOnce(new Promise(r => { finish = r; }));
  mount(); await type('Hanoi');
  if (dismiss === 'Escape') fireEvent.keyDown(screen.getByRole('searchbox'), { key: 'Escape' });
  else fireEvent.mouseDown(document.body);
  await act(async () => { finish([item]); });
  expect(screen.queryByRole('listbox')).toBeNull();
});
