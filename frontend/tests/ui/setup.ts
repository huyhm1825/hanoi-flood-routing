import { afterEach, beforeEach, vi } from 'vitest';
import { cleanup } from '@testing-library/react';

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  // A test must mock its API boundary; never contact real geolocation/routing services.
  vi.stubGlobal('fetch', vi.fn(() => { throw new Error('Unexpected network request in UI test'); }));
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
