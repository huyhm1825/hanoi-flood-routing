import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Circle, CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from 'react-leaflet';
import { apiFetch } from '../api/client';
import { TILE_URL, TILE_ATTRIBUTION } from '../config';
import { useFloodZones } from '../hooks/useFloodZones';
import { useNow } from '../hooks/useNow';
import './RoadsidePage.css';

type Scenario = '' | 'normal' | 'warning' | 'danger' | 'predicted_danger' | 'stale';
type Position = { latitude: number; longitude: number };
interface Sign {
  status: string; headline: string; message: string; depth_cm: number | null;
  station_name: string; station_position: Position; distance_m: number; inside_warning_radius: boolean;
  data_origin: string; scenario_override: boolean; generated_at: string; expires_at: string; lcd_lines: string[];
}
function PickSign({ onPick }: { onPick: (p: Position) => void }) {
  useMapEvents({ click: e => onPick({ latitude: e.latlng.lat, longitude: e.latlng.lng }) }); return null;
}
function Focus({ lat, lng }: { lat?: number; lng?: number }) {
  const map = useMap(); useEffect(() => { if (lat !== undefined && lng !== undefined) map.setView([lat, lng], 15); }, [lat, lng, map]); return null;
}
const options: [Scenario,string][] = [['','Theo dữ liệu hệ thống'],['normal','Chưa ngập · 0 cm'],['warning','Nước dâng · 15 cm'],['danger','Ngập · 35 cm'],['predicted_danger','Dự báo nguy cơ'],['stale','Dữ liệu cũ / mất tín hiệu']];
export default function RoadsidePage() {
  const [source,setSource]=useState<'demo'|'real'>('demo');
  const flood=useFloodZones({source,include_real:false});
  const [id,setId]=useState(''); const [scenario,setScenario]=useState<Scenario>('');
  const stations=flood.data?.stations??[];
  const station=stations.find(s=>s.id===id)??stations[0];
  const [position,setPosition]=useState<Position>({latitude:20.9856,longitude:105.7704});
  const [sign,setSign]=useState<Sign|null>(null); const [error,setError]=useState('');
  const [paused,setPaused]=useState(false); const now=useNow(500);
  useEffect(()=>{
    if(station) setPosition({latitude:station.latitude+.003,longitude:station.longitude});
  },[station?.id,source]);
  useEffect(()=>{
    setSign(null);setError(''); if(!station || paused)return;
    let stopped=false;let timer:number|undefined;const controller=new AbortController();
    const tick=async()=>{
      try{
        const data=await apiFetch<Sign>('/api/roadside/preview',{method:'POST',signal:controller.signal,timeoutMs:5000,
          body:{source,station_id:station.id,...position,scenario:scenario||null}});
        if(!stopped){setSign(data);setError('');}
      }catch(e){if(!stopped){setSign(null);setError(e instanceof Error?e.message:'Không lấy được cảnh báo');}}
      finally{if(!stopped)timer=window.setTimeout(tick,3000);}
    };tick();return()=>{stopped=true;controller.abort();window.clearTimeout(timer);};
  },[station?.id,source,position.latitude,position.longitude,scenario,paused]);
  const active=!!sign && Date.parse(sign.expires_at)>now && !paused && !error;
  const state=active?sign.status:'unknown';
  const rows=active?sign.lcd_lines:['DU LIEU CU/LOI','KIEM TRA WEB'];
  const origin=active?sign.data_origin:'';
  const originLabel=origin==='simulation'?'Mô phỏng':origin==='replay'?'Phát lại dữ liệu cảm biến':origin==='sensor_usb'?'Cảm biến qua USB':'Chưa xác minh nguồn';
  const routeHref=`/?src=${source}&from=${position.latitude},${position.longitude}`;
  return <main className="roadside-app">
    <header className="rs-header"><div><span className="rs-eyebrow">HÀ NỘI · DEMO HỆ THỐNG IOT</span><h1>Biển cảnh báo trước điểm ngập</h1><p>Đặt biển tại lối tiếp cận ngã ba, giúp người đi đường kiểm tra tuyến sớm.</p></div>
      <nav><Link to="/">Bản đồ & tìm đường</Link><Link to="/demo">Kịch bản ngập</Link><Link to="/forecast">Nghiên cứu AI</Link></nav></header>
    <section className="rs-layout"><aside className="rs-controls">
      <h2>1. Chọn điểm cần cảnh báo</h2>
      <label>Nguồn dữ liệu<select value={source} onChange={e=>{setSource(e.target.value as 'demo'|'real');setId('');setScenario('');}}><option value="demo">Điểm kịch bản trên bản đồ</option><option value="real">Luồng trạm: cảm biến / mô phỏng / replay</option></select></label>
      <label>Điểm ngập<select value={station?.id??''} onChange={e=>setId(e.target.value)}>{!stations.length&&<option value="">Đang chờ trạm…</option>}{stations.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      <label>Trình diễn trạng thái<select value={scenario} onChange={e=>setScenario(e.target.value as Scenario)}>{options.map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
      {scenario&&<p className="rs-note">Kịch bản thử chỉ tác động biển này. Không sửa số đo hoặc điểm ngập đã lưu.</p>}
      <h2>2. Đặt vị trí biển</h2><p>Bấm bản đồ để đặt biển trước ngã ba theo hướng bạn muốn minh họa.</p>
      <div className="rs-coordinates">{position.latitude.toFixed(5)}, {position.longitude.toFixed(5)}</div>
      <p className="rs-note">Tọa độ nhập tay, chưa xác minh hướng xe chạy. Không cần thiết bị GPS cho demo này.</p>
      <button type="button" onClick={()=>setPaused(p=>!p)}>{paused?'Kết nối lại':'Thử ngắt kết nối biển'}</button>
      {(error||flood.error)&&<p role="alert" className="rs-error">{error||flood.error}</p>}
      <div className="rs-lcd"><span>LCD 1602 · XEM TRƯỚC NỘI DUNG TỪ MÁY CHỦ</span><pre>{rows.join('\n')}</pre><small>Chưa có xác nhận từ màn hình thật. LCD gắn ESP32 còn có trang số đo tại chỗ.</small></div>
    </aside><div className="rs-main">
      <div className={`rs-sign rs-${state}`} role="status" aria-live="polite"><div className="rs-sign-meta"><span>BIỂN ĐIỆN TỬ MÔ PHỎNG</span><span>{active?originLabel:'Chưa có dữ liệu mới'}</span></div>
        <h2>{active?sign.headline:'CHƯA CÓ DỮ LIỆU TIN CẬY'}</h2><p>{active?sign.message:'Biển đang mất dữ liệu. Kiểm tra thông tin trên hệ thống trước khi tiếp tục.'}</p>
        <div className="rs-reading"><strong>{active&&sign.depth_cm!==null?`${sign.depth_cm.toFixed(1)} cm`:'— cm'}</strong><span>{station?.name??'Chưa chọn điểm'}<br/>{active?`Cách vị trí biển khoảng ${Math.round(sign.distance_m)} m (đường chim bay)`:'Đang chờ cập nhật'}</span></div>
        <Link className="rs-route-link" to={routeHref}>Mở bản đồ để chọn đích và tìm đường →</Link>
        <small>{active?`Cập nhật ${new Date(sign.generated_at).toLocaleTimeString('vi-VN')} · hiệu lực còn ${Math.max(0,Math.ceil((Date.parse(sign.expires_at)-now)/1000))} giây`:'Trạng thái cảnh báo cũ không được giữ như thông tin hiện tại.'}</small>
      </div>
      <div className="rs-map"><MapContainer center={[20.9826,105.7704]} zoom={15} style={{height:'100%',width:'100%'}}>
        <TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION}/><PickSign onPick={setPosition}/><Focus lat={station?.latitude} lng={station?.longitude}/>
        <CircleMarker center={[position.latitude,position.longitude]} radius={10} pathOptions={{color:'#184de2',fillOpacity:1}}><Tooltip permanent>Biển cảnh báo · đặt tay</Tooltip></CircleMarker>
        {station&&<><Circle center={[station.latitude,station.longitude]} radius={station.exclusion_radius_m??80} pathOptions={{color:state==='normal'?'#15803d':state==='unknown'?'#64748b':'#dc2626'}}/>
          <CircleMarker center={[station.latitude,station.longitude]} radius={7} pathOptions={{color:'#b91c1c'}}><Tooltip permanent>{station.name}</Tooltip></CircleMarker>
          <Polyline positions={[[position.latitude,position.longitude],[station.latitude,station.longitude]]} pathOptions={{color:'#64748b',dashArray:'5 8'}}/></>}
      </MapContainer></div><p className="rs-note">Nét đứt biểu diễn liên kết biển–điểm ngập, không phải tuyến đường. Biển không tự chỉ rẽ trái/phải khi chưa có tuyến đã kiểm tra.</p>
    </div></section>
    <section className="rs-flow"><h2>Thông tin đi đến màn hình như thế nào?</h2><p>Cảm biến → ESP32 → USB hoặc Wi-Fi/MQTT → Máy chủ + lưu số đo → Tính cảnh báo → Biển trên web.</p><p>Với LCD demo: máy chủ → chương trình cầu nối trên máy tính → USB → ESP32 → I2C → LCD. ESP32 vẫn hiển thị số đo tại chỗ khi máy chủ mất kết nối.</p></section>
  </main>;
}
