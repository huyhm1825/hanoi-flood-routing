import { useEffect, useRef, useState } from 'react';
import { MapContainer, TileLayer, GeoJSON } from 'react-leaflet';
import type { GeoJsonObject } from 'geojson';
import type { RouteResponse } from '../types';
import { apiFetch } from '../api/client';
import { TILE_ATTRIBUTION, TILE_URL } from '../config';
import './RainResearchPage.css';

type Example = { id: string; label: string; deployment: string; input: {
  data_source: string; decision_at: string; history_cm: number[]; history_at: string[];
  last_raw_cm: number; last_raw_at: string }; expected_scores: number[]; reference_risk: number[] };
type Inference = { status: string; risk: { horizon_minutes: number; score: number; threshold: number; alert: boolean }[];
  last_raw_age_seconds: number; fresh_within_60s: boolean; bundle_sha256: string };
type RouteResult = Pick<RouteResponse, 'ranking_policy' | 'ranking_parameters'> & { status: string; code?: string; message?: string; route?: GeoJsonObject;
  distance_m?: number; duration_s?: number; engine?: string; intersects_observed_flood?: boolean; intersects_predicted_risk?: boolean };
type Experiment = { routes: { baseline: RouteResult; safe: RouteResult }; predicted_risk_active: boolean;
  timings: { inference_ms: number; baseline_ms: number; safe_ms: number; server_total_ms: number };
  zones: { flood_zones: GeoJsonObject; warning_zones: GeoJsonObject } };
const statusLabel: Record<string, string> = { observed_flood: 'Mẫu mới nhất đã ngập; không gọi đây là báo trước.',
  insufficient_history: 'Thiếu lịch sử liên tục; chưa dự báo.', outside_training_scope: 'Trung vị hiện tại ngoài phạm vi huấn luyện.' };

export default function RainResearchPage() {
  const [examples, setExamples] = useState<Example[]>([]);
  const [checksum, setChecksum] = useState('');
  const [selected, setSelected] = useState('');
  const [result, setResult] = useState<Inference | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [routeBusy, setRouteBusy] = useState(false);
  const [experiment, setExperiment] = useState<Experiment | null>(null);
  const [caseId, setCaseId] = useState('OD01');
  const [horizon, setHorizon] = useState(10);
  const [observed, setObserved] = useState(true);
  const [tileError, setTileError] = useState(false);
  const requestId = useRef(0);
  const routeId = useRef(0);
  const example = examples.find(e => e.id === selected);
  useEffect(() => {
    let disposed = false;
    apiFetch<{ examples: Example[]; bundle_sha256: string }>('/api/research/rain/examples', { timeoutMs: 30000 }).then(data => {
      if (!disposed) { setExamples(data.examples); setChecksum(data.bundle_sha256); setSelected(data.examples[0]?.id ?? ''); }
    }).catch(e => { if (!disposed) setError(String(e)); });
    return () => { disposed = true; ++requestId.current; ++routeId.current; };
  }, []);
  useEffect(() => {
    const id = ++requestId.current; ++routeId.current;
    setResult(null); setExperiment(null); setRouteBusy(false); setError('');
    if (!example) return;
    setBusy(true);
    apiFetch<Inference>('/api/research/rain/predict', { method: 'POST', body: { ...example.input, bundle_sha256: checksum } })
      .then(r => { if (id === requestId.current) setResult(r); })
      .catch(e => { if (id === requestId.current) setError(String(e)); })
      .finally(() => { if (id === requestId.current) setBusy(false); });
  }, [example, checksum]);
  const clearRoute = () => { ++routeId.current; setExperiment(null); setRouteBusy(false); setError(''); };
  const route = async () => {
    const id = ++routeId.current; setRouteBusy(true); setExperiment(null); setError(''); setTileError(false);
    try {
      const r = await apiFetch<Experiment>('/api/research/rain/route', { method: 'POST', timeoutMs: 120000, body: {
        example_id: selected, bundle_sha256: checksum, case_id: caseId, horizon_minutes: horizon, include_observed_flood: observed } });
      if (id === routeId.current) setExperiment(r);
    } catch (e) { if (id === routeId.current) setError(String(e)); }
    finally { if (id === routeId.current) setRouteBusy(false); }
  };
  const parity = result?.status === 'ready' && result.bundle_sha256 === checksum && result.risk.length === 3 && example && result.risk.every((r, i) => Math.abs(r.score - example.expected_scores[i]) <= 1e-6);
  return <main className="rain-page">
    <nav><a href="/">← Bản đồ Hà Nội</a><a href="/forecast">Dự báo độ sâu cũ</a><a href="/signs">Biển giao lộ</a></nav>
    <header><span className="rain-eyebrow">PHÒNG THỬ NGHIỆM · NYC FLOODNET</span><h1>Cảnh báo ngập do mưa</h1>
      <p>10 phút chính · 15 phút so sánh · 30 phút nghiên cứu</p></header>
    <div className="rain-notice">Dữ liệu lịch sử NYC để kiểm tra mô hình. Đề tài ứng dụng tại Hà Nội; chưa xác nhận độ chính xác dự báo tại Hà Nội. Kết quả ở đây không thay cảnh báo ESP32 đang chạy.</div>
    {error && <p className="msg err" role="alert">{error}</p>}
    <section className="rain-panel">
      <h2>1. Từ lịch sử đo đến điểm cảnh báo</h2>
      <label>Ví dụ validation <select aria-label="Ví dụ validation" value={selected} onChange={e => setSelected(e.target.value)}>
        {examples.map(e => <option key={e.id} value={e.id}>{e.label}</option>)}</select></label>
      <p className="sub">Lấy mốc sớm nhất của mỗi nhóm đúng / sai / bỏ sót / không ngập. Bốn ví dụ minh họa không đại diện tỷ lệ toàn bộ dữ liệu.</p>
      {example && <><p>Trạm <strong>{example.deployment}</strong> · {new Date(example.input.decision_at).toLocaleString('vi-VN', { timeZone: 'UTC' })} UTC</p>
        <div className="rain-history">{[...example.input.history_cm].reverse().map((v, i) => <div key={i}><small>{(i - 5) * 5} phút</small><strong>{v.toFixed(2)} cm</strong></div>)}</div>
        <p>Mỗi ô là trung vị raw trong 5 phút. Mẫu raw cuối: <strong>{example.input.last_raw_cm.toFixed(2)} cm</strong> · tuổi mẫu {result?.last_raw_age_seconds.toFixed(1) ?? '…'} giây{result && !result.fresh_within_60s ? ' · trên 60 giây' : ''}.</p>
        <p className="sub">Mô hình dùng 17 đặc trưng lịch sử. Mẫu cuối và tuổi mẫu kiểm tra điều kiện đầu vào; thử đưa thêm vào mô hình chưa giảm bỏ sót.</p></>}
      {busy && <p role="status">Đang chạy ba mô hình trên máy…</p>}
      {result && result.status !== 'ready' && <p role="status">{statusLabel[result.status] ?? 'Chưa có kết quả hợp lệ.'}</p>}
      <div className="rain-cards">{result?.risk.map((r, i) => <article className={`rain-card ${r.alert ? 'rain-alert' : ''}`} key={r.horizon_minutes}>
        <small>{['CHÍNH', 'SO SÁNH', 'NGHIÊN CỨU'][i]}</small><h2>+{r.horizon_minutes} phút</h2>
        <strong>{r.alert ? 'Có tín hiệu cảnh báo' : 'Chưa có tín hiệu cảnh báo'}</strong>
        <p>Điểm {r.score.toFixed(4)} / ngưỡng {r.threshold.toFixed(2)}</p>
        <p className="sub">Đối chiếu tương lai: {example?.reference_risk[i] ? 'có vượt 10 cm' : 'không vượt 10 cm'}</p>
      </article>)}</div>
      {result?.status === 'ready' && <p className={parity ? 'rain-parity' : 'msg err'} role="status">{parity ? '✓ API khớp kết quả mô hình đã lưu.' : 'Kết quả khác bản đã lưu; cần kiểm tra phiên bản.'}</p>}
      <p>Điểm chưa hiệu chuẩn thành xác suất. Mục tiêu là có ít nhất một nhãn cuối ô 5 phút đạt 10 cm trong khoảng tới; không phải độ sâu tại đúng phút thứ 10 hay đỉnh nước liên tục.</p>
    </section>
    <section className="rain-panel"><h2>2. Điều mô hình làm được và chưa làm được</h2>
      <p>Trên cùng <strong>133 lần bắt đầu ngập</strong> của tập NYC đã xem: mô hình giữ lại phát hiện trước <strong>31</strong>, bỏ sót <strong>102</strong>. Precision theo ô là <strong>12,5%</strong> (38 đúng, 266 báo sai).</p>
      <p>Thêm mẫu raw / tuổi mẫu / tốc độ trong ô chỉ phát hiện 23–25/133 lần. Vì vậy giữ bộ 17 đặc trưng. Đây là kết quả thăm dò; cần dữ liệu mưa đồng bộ và sự kiện độc lập để đánh giá thêm.</p>
    </section>
    <section className="rain-panel"><h2>3. Thử AI → API → định tuyến Hà Nội</h2>
      <p className="rain-notice">MÔ PHỎNG VỊ TRÍ: điểm AI từ ví dụ NYC được gán vào một vùng vàng Hà Nội để thử luồng phần mềm. Vùng đỏ là một điểm ngập mô phỏng riêng. Đây không phải sự kiện mưa thực ở Hà Nội.</p>
      <div className="rain-controls"><label>Cặp điểm <select value={caseId} onChange={e => { clearRoute(); setCaseId(e.target.value); }}>{['OD01','OD02','OD03'].map(x => <option key={x}>{x}</option>)}</select></label>
        <label>Mốc AI <select value={horizon} onChange={e => { clearRoute(); setHorizon(Number(e.target.value)); }}>{[10,15,30].map(h => <option key={h} value={h}>{h} phút</option>)}</select></label>
        <label><input type="checkbox" checked={observed} onChange={e => { clearRoute(); setObserved(e.target.checked); }} /> Có điểm đang ngập mô phỏng (đỏ)</label>
        <button className="btn primary" disabled={busy || routeBusy || !parity} onClick={() => void route()}>{routeBusy ? 'Đang lấy và kiểm tra tuyến…' : 'Chạy thử định tuyến'}</button></div>
      {experiment && <><p>Vùng vàng từ AI: <strong>{experiment.predicted_risk_active ? 'bật' : 'tắt'}</strong>. Vùng vàng dùng xếp hạng, vùng đỏ dùng loại tuyến giao cắt.</p>
        <div className="rain-cards">{(['baseline','safe'] as const).map(key => { const r = experiment.routes[key]; return <article className="rain-card" key={key}>
          <h3>{key === 'baseline' ? 'Tuyến cơ sở' : 'Tuyến theo cảnh báo'}</h3>
          {r.status === 'ok' ? <><p>{((r.distance_m ?? 0) / 1000).toFixed(2)} km · {((r.duration_s ?? 0) / 60).toFixed(1)} phút</p><p>Giao vùng đỏ: {r.intersects_observed_flood ? 'Có' : 'Không'} · vùng vàng: {r.intersects_predicted_risk ? 'Có' : 'Không'}</p></> : <p>Không trả tuyến: {r.message ?? r.code}</p>}
        </article>; })}</div>
        {experiment.routes.safe.status === 'ok' && experiment.routes.safe.ranking_policy === 'budget' &&
          typeof experiment.routes.safe.ranking_parameters?.detour_budget_seconds === 'number' &&
          <p>Ưu tiên ít tiếp xúc vùng vàng, tăng tối đa {experiment.routes.safe.ranking_parameters.detour_budget_seconds} giây so với tuyến hợp lệ nhanh nhất tìm được sau khi loại vùng đỏ. Tuyến cơ sở có thể đi qua vùng đỏ nên không dùng làm mốc cho giới hạn này.</p>}
        <p>AI: {experiment.timings.inference_ms.toFixed(1)} ms · tuyến cơ sở: {experiment.timings.baseline_ms.toFixed(1)} ms · tuyến cảnh báo: {experiment.timings.safe_ms.toFixed(1)} ms · tổng máy chủ: {experiment.timings.server_total_ms.toFixed(1)} ms.</p>
        <div className="rain-map"><MapContainer key={`${selected}-${caseId}-${horizon}-${observed}`} center={[20.98,105.77]} zoom={13} className="map">
          <TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION} eventHandlers={{ tileerror: () => setTileError(true) }} />
          {experiment.routes.baseline.route && <GeoJSON data={experiment.routes.baseline.route} style={{ color:'#64748b',weight:5,dashArray:'6 5' }} />}
          {experiment.routes.safe.route && <GeoJSON data={experiment.routes.safe.route} style={{ color:'#0284c7',weight:5 }} />}
          <GeoJSON data={experiment.zones.flood_zones} style={{ color:'#dc2626',fillOpacity:.35 }} />
          <GeoJSON data={experiment.zones.warning_zones} style={{ color:'#d97706',fillOpacity:.3 }} />
        </MapContainer></div>{tileError && <p role="status">Không tải đủ bản đồ nền. Tuyến và vùng cảnh báo vẫn hiển thị; kiểm tra kết nối mạng.</p>}<p className="sub">Xám: cơ sở · xanh: theo cảnh báo · đỏ: ngập mô phỏng · vàng: tín hiệu AI. Dịch vụ bản đồ/định tuyến cần Internet; từ chối tuyến được ghi nhận, không tự coi là né thành công.</p></>}
      <p className="sub">Không ghi cơ sở dữ liệu, không sửa điểm demo hoặc điều khiển biển. Người tham gia giao thông tự quyết định; mô hình nghiên cứu chưa đủ cơ sở chỉ đường thực tế.</p>
    </section>
  </main>;
}
