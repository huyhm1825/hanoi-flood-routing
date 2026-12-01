interface Freshness {
  routeReady: boolean;
  online: boolean;
  noRecentPoll: boolean;
  expired: boolean;
  dataSufficient: boolean;
  floodVersion: string | null;
  routeFloodVersion: string | null;
}

// Retain the displayed route, but never hide invalidation for a grace period.
export function routeOutdatedReason(s: Freshness): string | null {
  if (!s.routeReady) return null;
  if (!s.online || s.noRecentPoll || s.expired || !s.dataSufficient || !s.floodVersion) {
    return 'dữ liệu vùng ngập hiện không còn đủ mới và hợp lệ.';
  }
  if (s.floodVersion !== s.routeFloodVersion) {
    return 'dữ liệu vùng ngập đã thay đổi kể từ lúc tính.';
  }
  return null;
}
