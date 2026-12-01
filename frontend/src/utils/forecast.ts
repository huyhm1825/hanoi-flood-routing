/** Local historical replay only. No API, routing or live hazard-state integration. */
export interface ForecastFrame {
  decision_at: string;
  current_depth_cm: number | null;
  predicted_depth_cm: number | null;
  baseline_depth_cm: number | null;
  history_cm?: number[] | null;
  probability_10cm?: number | null;
  hybrid_alert?: boolean | null;
  reference_depth_cm?: number | null;
}
export interface ForecastScenario {
  id: string;
  title: string;
  station: { id: string; name: string; latitude: number; longitude: number };
  frames: ForecastFrame[];
}
export interface ForecastBundle {
  schema_version: 1 | 2;
  mode: 'historical_replay';
  model_id: string;
  contract?: { depth_unit: 'cm'; history_bins: 6; bin_minutes: 5; target_interval_minutes: [5, 10];
    threshold_cm: 10; cohort: 'validation'; bundle_sha256: string; dataset_sha256: string; hybrid_threshold: number };
  source: string;
  validation: { windows: number; balanced_mae_cm: number; near_prediction_p90_error_cm: number | null };
  scenarios: ForecastScenario[];
}

function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Đối tượng JSON không hợp lệ.');
  return value as Record<string, unknown>;
}
function text(value: unknown): string {
  if (typeof value !== 'string' || !value.trim() || value.length > 300) throw new Error('Chuỗi dữ liệu không hợp lệ.');
  return value;
}
function finite(value: unknown, min: number, max: number): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < min || value > max) throw new Error('Giá trị số ngoài phạm vi.');
  return value;
}
function depth(value: unknown): number | null { return value === null ? null : finite(value, 0, 10000); }

export function parseForecastBundle(value: unknown): ForecastBundle {
  const root = record(value);
  if (![1, 2].includes(root.schema_version as number) || root.mode !== 'historical_replay' ||
      (root.schema_version === 1 && root.model_id !== 'raw_delta_d3_weight20')) {
    throw new Error('Chỉ hỗ trợ file phát lại lịch sử v1/v2; không phải dữ liệu trực tiếp.');
  }
  let contract: ForecastBundle['contract'];
  if (root.schema_version === 2) {
    const c = record(root.contract);
    if (c.depth_unit !== 'cm' || c.history_bins !== 6 || c.bin_minutes !== 5 || c.threshold_cm !== 10 ||
        c.cohort !== 'validation' || JSON.stringify(c.target_interval_minutes) !== '[5,10]' ||
        !/^[a-f0-9]{64}$/.test(String(c.bundle_sha256)) || !/^[a-f0-9]{64}$/.test(String(c.dataset_sha256))) {
      throw new Error('Hợp đồng model, đơn vị, horizon hoặc nguồn dữ liệu không hợp lệ.');
    }
    contract = { depth_unit: 'cm', history_bins: 6, bin_minutes: 5, target_interval_minutes: [5, 10],
      threshold_cm: 10, cohort: 'validation', bundle_sha256: String(c.bundle_sha256), dataset_sha256: String(c.dataset_sha256),
      hybrid_threshold: finite(c.hybrid_threshold, 0, 1) };
  }
  if (!Array.isArray(root.scenarios) || root.scenarios.length < 1 || root.scenarios.length > 10) throw new Error('Cần 1–10 kịch bản.');
  const ids = new Set<string>();
  const scenarios = root.scenarios.map((item): ForecastScenario => {
    const scenario = record(item);
    const id = text(scenario.id);
    if (ids.has(id)) throw new Error('Trùng mã kịch bản.');
    ids.add(id);
    const st = record(scenario.station);
    if (!Array.isArray(scenario.frames) || !scenario.frames.length || scenario.frames.length > 2000) throw new Error('Kịch bản cần 1–2000 mốc.');
    let previous: number | null = null;
    const frames = scenario.frames.map((item): ForecastFrame => {
      const frame = record(item);
      const at = text(frame.decision_at);
      const ms = Date.parse(at);
      if (!Number.isFinite(ms) || new Date(ms).toISOString() !== at || ms % 300000 !== 0 ||
          (previous !== null && ms - previous !== 300000)) throw new Error('Mốc thời gian phải là UTC liên tục bước 5 phút.');
      previous = ms;
      const current = depth(frame.current_depth_cm);
      const prediction = depth(frame.predicted_depth_cm);
      const baseline = depth(frame.baseline_depth_cm);
      if ((current === null) !== (prediction === null) || (current === null) !== (baseline === null)) throw new Error('Mốc thiếu phải để trống cả số đo và dự báo.');
      if (baseline !== current) throw new Error('Baseline persistence phải bằng độ sâu hiện tại.');
      const result: ForecastFrame = { decision_at: at, current_depth_cm: current, predicted_depth_cm: prediction, baseline_depth_cm: baseline };
      if (contract) {
        const history = frame.history_cm;
        const probability = frame.probability_10cm;
        if (current === null) {
          if (history !== null || probability !== null || frame.hybrid_alert !== null || frame.reference_depth_cm !== null)
            throw new Error('Cửa sổ thiếu phải để trống cả kết quả AI.');
          Object.assign(result, { history_cm: null, probability_10cm: null, hybrid_alert: null, reference_depth_cm: null });
        } else {
          if (!Array.isArray(history) || history.length !== 6 || history[0] !== current)
            throw new Error('Cần đúng 6 bin lịch sử, bắt đầu bằng số đo hiện tại.');
          const p = finite(probability, 0, 1);
          const expected = prediction! >= 10 || p >= contract.hybrid_threshold;
          if (frame.hybrid_alert !== expected) throw new Error('Cảnh báo lai không khớp ngưỡng model.');
          Object.assign(result, { history_cm: history.map((v) => finite(v, 0, 10000)), probability_10cm: p,
            hybrid_alert: expected, reference_depth_cm: depth(frame.reference_depth_cm) });
        }
      }
      return result;
    });
    return { id, title: text(scenario.title), station: { id: text(st.id), name: text(st.name),
      latitude: finite(st.latitude, -90, 90), longitude: finite(st.longitude, -180, 180) }, frames };
  });
  const val = record(root.validation);
  const windows = finite(val.windows, 1, 100000000);
  if (!Number.isInteger(windows)) throw new Error('Số cửa sổ phải là số nguyên.');
  return { schema_version: root.schema_version as 1 | 2, mode: 'historical_replay', model_id: text(root.model_id), contract, source: text(root.source),
    validation: { windows, balanced_mae_cm: finite(val.balanced_mae_cm, 0, 10000),
      near_prediction_p90_error_cm: depth(val.near_prediction_p90_error_cm) }, scenarios };
}

export function depthState(depth: number | null) {
  if (depth === null) return { label: 'Thiếu dữ liệu — không dự báo', color: '#667785' };
  if (depth >= 10) return { label: 'Dự báo đạt/vượt ngưỡng nghiên cứu 10 cm', color: '#be3d28' };
  if (depth >= 8) return { label: 'Gần ngưỡng nghiên cứu 10 cm', color: '#ad6b00' };
  return { label: 'Dưới vùng gần ngưỡng — không khẳng định an toàn', color: '#0b6b8a' };
}

export function trend(current: number | null, predicted: number | null): string {
  if (current === null || predicted === null) return 'Không đủ dữ liệu';
  const delta = predicted - current;
  if (Math.abs(delta) < .5) return 'Ít thay đổi dự kiến (<0,5 cm)';
  return `${delta > 0 ? 'Tăng' : 'Giảm'} dự kiến ${Math.abs(delta).toFixed(1)} cm`;
}

/** Do not round a value from below a color boundary into the next category. */
export function formatDepth(value: number | null): string {
  if (value === null) return '—';
  const rounded = Number(value.toFixed(1));
  if (value < 10 && rounded >= 10) return '<10,0 cm';
  if (value < 8 && rounded >= 8) return '<8,0 cm';
  return `${value.toLocaleString('vi-VN', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} cm`;
}

export function utcTime(value: string): string {
  return `${new Date(value).toLocaleString('vi-VN', { timeZone: 'UTC', hour12: false })} UTC`;
}
