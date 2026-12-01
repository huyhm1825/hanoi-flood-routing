import {useEffect,useState} from 'react';
import {Link} from 'react-router-dom';
import {MapContainer,TileLayer,Polyline,CircleMarker,Tooltip,useMap} from 'react-leaflet';
import {apiFetch} from '../api/client';
import {TILE_URL,TILE_ATTRIBUTION} from '../config';
import {useNow} from '../hooks/useNow';
import './JunctionPage.css';

type XY=number[];
type Source='presentation'|'demo'|'real';
type Scenario='mixed'|'normal'|'risk'|'flooded'|'stale';
interface Branch {id:string;road_name:string;toward:string;approach_label:string;proposed_sign_coordinates:XY;outbound:{coordinates:XY[];length_m:number}}
interface Junction {id:string;name:string;center:XY;branches:Branch[]}
interface Catalog {junctions:Junction[];attribution:string;license_url:string}
interface Reading {id:string;name:string;level:number|null;label:string|null;connection:string;depth_cm:number|null;along_road_m:number|null;latitude:number;longitude:number;data_origin:string;risk_horizons_minutes:number[];prediction_available:boolean}
interface Summary {level:number|null;label:string|null;connection:string;points:Reading[]}
interface BranchSummary extends Summary {id:string;road_name:string;toward:string}
interface Snapshot {junction_id:string;junction_name:string;source:Source;approach_id:string|null;branches:BranchSummary[];at_junction:Summary;unmapped_station_ids:string[];generated_at:string;expires_at:string}
const latlng=(xy:XY):[number,number]=>[xy[1],xy[0]];
const color=(level:number|null|undefined)=>level===2?'#f87171':level===1?'#fbbf24':level===0?'#4ade80':'#94a3b8';
const origins:Record<string,string>={simulation:'Mô phỏng',replay:'Phát lại cảm biến',sensor_usb:'Cảm biến USB',sensor:'Cảm biến'};
function Focus({site}:{site:Junction}) {const map=useMap();useEffect(()=>{map.setView(latlng(site.center),15);},[map,site.id]);return null;}
function PointReading({point}:{point:Reading}) {
  return <li><div><strong>{point.label??'Chưa có số đo mới'}</strong><span>{point.along_road_m!==null?`Khoảng ${Math.round(point.along_road_m/10)*10} m dọc nhánh đường`:'Ngay khu vực giao lộ'}</span></div>
    <div className="j-point-detail">{point.depth_cm===null?'Số đo chưa cập nhật':`${point.depth_cm.toFixed(1)} cm`}
      {point.risk_horizons_minutes.length>0&&` · nguy cơ sau ${point.risk_horizons_minutes.join(' / ')} phút`}
      <span>{origins[point.data_origin]??'Nguồn chưa xác minh'}{!point.prediction_available&&point.level!==null?' · chưa đủ dự báo15/30 phút':''}</span></div></li>;
}
export default function JunctionPage() {
  const [catalog,setCatalog]=useState<Catalog|null>(null);const [siteId,setSiteId]=useState('');
  const [approach,setApproach]=useState<string|null>(null);const [source,setSource]=useState<Source>('presentation');
  const [scenario,setScenario]=useState<Scenario>('mixed');const [paused,setPaused]=useState(false);
  const [snapshot,setSnapshot]=useState<Snapshot|null>(null);const [error,setError]=useState('');const now=useNow(500);
  const [tileError,setTileError]=useState(false);
  const site=catalog?.junctions.find(j=>j.id===siteId)??catalog?.junctions[0];
  useEffect(()=>{const controller=new AbortController();let alive=true;
    apiFetch<Catalog>('/api/roadside/v2/catalog',{signal:controller.signal,timeoutMs:6000}).then(data=>{if(alive)setCatalog(data);}).catch(e=>{if(alive)setError(String(e));});
    return()=>{alive=false;controller.abort();};},[]);
  useEffect(()=>{setSnapshot(null);setError('');if(!site||paused)return;
    const controller=new AbortController();let alive=true;let timer:number|undefined;
    const tick=async()=>{try{const data=await apiFetch<Snapshot>('/api/roadside/v2/snapshot',{method:'POST',timeoutMs:5000,signal:controller.signal,
        body:{junction_id:site.id,approach_id:approach,source,scenario}});if(alive){setSnapshot(data);setError('');}}
      catch(e){if(alive){setSnapshot(null);setError(e instanceof Error?e.message:'Không nhận được cập nhật');}}
      finally{if(alive)timer=window.setTimeout(tick,3000);}};
    tick();return()=>{alive=false;controller.abort();window.clearTimeout(timer);};
  },[site?.id,approach,source,scenario,paused]);
  const active=!!snapshot&&snapshot.junction_id===site?.id&&snapshot.source===source&&snapshot.approach_id===approach&&!paused&&!error&&Date.parse(snapshot.expires_at)>now;
  const selectedApproach=site?.branches.find(b=>b.id===approach);
  const position=selectedApproach?.proposed_sign_coordinates??site?.center;
  const allPoints=active?[...snapshot.branches.flatMap(b=>b.points),...snapshot.at_junction.points]:[];
  const routeHref=position?`/?src=${source==='real'?'real':'demo'}&from=${position[1]},${position[0]}`:'/';
  return <main className="junction-app"><header className="j-header"><div><span className="j-kicker">HÀ NỘI · CẢNH BÁO SỚM TẠI GIAO LỘ</span><h1>Biết trước điểm ngập. Chủ động chọn hướng.</h1><p>5 giao lộ lớn · cảnh báo theo hướng tiếp cận · người đi đường tự quyết định</p></div>
    <nav><Link to="/">Bản đồ & tìm đường</Link><Link to="/demo">Điểm ngập</Link><Link to="/signs/lcd">LCD / biển đơn</Link></nav></header>
    <div className="j-layout"><aside className="j-controls"><h2>Chọn nơi đặt biển</h2>
      <label>Giao lộ<select value={site?.id??''} onChange={e=>{setSnapshot(null);setSiteId(e.target.value);setApproach(null);}}>{catalog?.junctions.map(j=><option key={j.id} value={j.id}>{j.name}</option>)}</select></label>
      <label>Hướng xe tiếp cận<select value={approach??''} onChange={e=>{setSnapshot(null);setApproach(e.target.value||null);}}><option value="">Tổng quan các hướng</option>{site?.branches.map(b=><option key={b.id} value={b.id}>{b.approach_label}</option>)}</select></label>
      <p className="j-note">Một hướng xem các nhánh phía giao lộ, không hiển thị lại nhánh vừa đi tới. Cảnh báo ngay trong giao lộ luôn được giữ.</p>
      <label>Nguồn cảnh báo<select value={source} onChange={e=>{setSnapshot(null);setSource(e.target.value as Source);}}><option value="presentation">Mô phỏng riêng cho biển</option><option value="demo">Các điểm ngập đã lưu</option><option value="real">Luồng trạm / cảm biến / replay</option></select></label>
      {source==='presentation'&&<><label>Kịch bản<select value={scenario} onChange={e=>{setSnapshot(null);setScenario(e.target.value as Scenario);}}><option value="mixed">Nhiều điểm, nhiều mức</option><option value="normal">Bình thường</option><option value="risk">Nguy cơ sau15/30 phút</option><option value="flooded">Đang ngập</option><option value="stale">Mất cập nhật cảm biến</option></select></label><p className="j-note">Các điểm mô phỏng này chỉ để trình diễn biển, không thay đổi những điểm đã lưu trên bản đồ tìm đường.</p></>}
      <button type="button" onClick={()=>{setSnapshot(null);setPaused(v=>!v);}}>{paused?'Kết nối lại':'Thử ngắt cập nhật biển'}</button>
      <div className="j-legend"><span><i style={{background:color(0)}}/>Bình thường</span><span><i style={{background:color(1)}}/>Có nguy cơ</span><span><i style={{background:color(2)}}/>Đang ngập</span></div>
      <p className="j-note">Kết nối và chất lượng số đo được báo riêng. Không nhận được dữ liệu sẽ không hiển thị mức Bình thường.</p>
      {error&&<p className="j-error" role="alert">{error}</p>}
    </aside><section className="j-main"><div className="j-board" aria-live="polite"><div className="j-board-top"><span>BIỂN ĐIỆN TỬ · MÔ PHỎNG TRÊN WEB</span><span>{active?'● Đang cập nhật':'○ Chưa nhận cập nhật mới'}</span></div>
      <h2>{site?.name??'Đang tải giao lộ…'}</h2><p className="j-approach">{selectedApproach?.approach_label??'Tổng quan các nhánh — mô phỏng cụm màn hình nhiều hướng'}</p>
      {!active?<div className="j-connection" role="status">{paused?'Đã tạm ngừng cập nhật biển.':'Đang chờ dữ liệu mới.'}<p>Thông tin ngập chỉ hiển thị khi nhận được cập nhật hợp lệ.</p></div>:<>
        {snapshot.at_junction.points.length>0&&<article className="j-card j-center" style={{borderColor:color(snapshot.at_junction.level)}}><h3>NGAY KHU VỰC GIAO LỘ</h3><ul>{snapshot.at_junction.points.map(p=><PointReading key={p.id} point={p}/>)}</ul></article>}
        <div className="j-cards">{snapshot.branches.map(branch=><article className="j-card" key={branch.id} style={{borderColor:color(branch.level)}}><h3>{branch.road_name}</h3><p className="j-toward">HƯỚNG {branch.toward.toLocaleUpperCase('vi-VN')}</p>
          <div className="j-level" style={{color:color(branch.level)}}>{branch.label??'Chờ số đo'}</div>
          {branch.connection!=='fresh'&&<p className="j-quality">{branch.connection==='unmapped'?'Chưa có điểm đo khớp với nhánh này.':branch.connection==='partial'?'Một số điểm chưa cập nhật; đang hiển thị các số đo còn hợp lệ.':'Cảm biến chưa gửi số đo mới.'}</p>}
          <ul>{branch.points.map(p=><PointReading key={p.id} point={p}/>)}</ul>
        </article>)}</div>
        <div className="j-updated">Cập nhật {new Date(snapshot.generated_at).toLocaleTimeString('vi-VN')} · hiệu lực còn {Math.min(15,Math.max(0,Math.ceil((Date.parse(snapshot.expires_at)-now)/1000)))} giây</div>
      </>}
      <div className="j-action"><p>Chủ động cân nhắc hướng đi. Mở hệ thống để chọn đích và xem tuyến phù hợp.</p><Link to={routeHref}>Mở hệ thống tìm đường →</Link></div>
    </div>
    {tileError&&<p className="j-note" role="status">Chưa tải được nền bản đồ. Các nhánh đường và điểm cảnh báo vẫn hiển thị; kiểm tra kết nối Internet để xem đầy đủ.</p>}
    {site&&<div className="j-map"><MapContainer center={latlng(site.center)} zoom={15} style={{height:'100%',width:'100%'}}><TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION} eventHandlers={{tileerror:()=>setTileError(true),tileload:()=>setTileError(false)}}/><Focus site={site}/>
      {site.branches.map(b=><Polyline key={b.id} positions={b.outbound.coordinates.map(latlng)} pathOptions={{color:color(active?snapshot.branches.find(s=>s.id===b.id)?.level:null),weight:b.id===approach?2:5,opacity:b.id===approach?0.3:0.8}}><Tooltip>{b.road_name} · hướng {b.toward}</Tooltip></Polyline>)}
      <CircleMarker center={latlng(site.center)} radius={8} pathOptions={{color:'#fff',fillColor:'#0f172a',fillOpacity:1}}><Tooltip>{site.name}</Tooltip></CircleMarker>
      {(selectedApproach?[selectedApproach]:site.branches).map(b=><CircleMarker key={b.id} center={latlng(b.proposed_sign_coordinates)} radius={7} pathOptions={{color:'#1d4ed8',fillOpacity:1}}><Tooltip>Vị trí biển đề xuất · {b.approach_label}</Tooltip></CircleMarker>)}
      {allPoints.map(p=><CircleMarker key={p.id} center={[p.latitude,p.longitude]} radius={5} pathOptions={{color:color(p.level),fillOpacity:1}}><Tooltip>{p.name} · {p.label??'Chưa cập nhật'}</Tooltip></CircleMarker>)}
    </MapContainer></div>}
    <p className="j-note">Khoảng cách tính xấp xỉ dọc nhánh OSM từ lối ra giao lộ, không phải khoảng cách chim bay. Điểm đo được ghép theo hành lang đường, chưa xác minh từng làn. Vị trí biển là đề xuất demo, chưa khảo sát lắp đặt. Biển không hướng dẫn rẽ bắt buộc.</p>
    {active&&snapshot.unmapped_station_ids.length>0&&<p className="j-note">{snapshot.unmapped_station_ids.length} điểm ngoài phạm vi nhánh đường đang xem hoặc chưa ghép được; không được dùng để suy ra nhánh đường bình thường.</p>}
    </section></div><footer className="j-footer"><p>Cảm biến → ESP32 → USB / MQTT → máy chủ + lưu số đo → tính cảnh báo → ghép điểm với nhánh đường → biển web. LCD trên ESP32 vẫn là kênh demo riêng.</p><a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors · ODbL</a></footer>
  </main>;
}
