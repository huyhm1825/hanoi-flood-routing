"""Export analytical figures from measured result tables, plus system flowcharts."""
import json

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
import pandas as pd

from research.common import ROOT, digest, save_json, utc_now

DEST = ROOT / 'research_revision/output/analysis/figures'


def save(fig, name):
    fig.savefig(DEST/f'{name}.png',dpi=220,bbox_inches='tight',facecolor='white')
    fig.savefig(DEST/f'{name}.pdf',bbox_inches='tight',facecolor='white')
    fig.savefig(DEST/f'{name}.svg',bbox_inches='tight',facecolor='white')
    plt.close(fig)


def box(ax,x,y,w,h,label,kind='blue',fontsize=10):
    colors = {'blue':('#e8f2fb','#215c88'),'green':('#eaf4ee','#357350'),
              'orange':('#fff3e1','#a36a16'),'gray':('#f0f2f4','#56616b')}
    fill,edge = colors[kind]
    patch=FancyBboxPatch((x,y),w,h,boxstyle='round,pad=0.01,rounding_size=0.012',
                        linewidth=1.3,edgecolor=edge,facecolor=fill)
    ax.add_patch(patch)
    ax.text(x+w/2,y+h/2,label,ha='center',va='center',fontsize=fontsize,color='#163144',linespacing=1.45)


def arrow(ax,start,end,label=None,dashed=False):
    ax.annotate('',xy=end,xytext=start,arrowprops={'arrowstyle':'-|>','lw':1.25,'color':'#526474',
                                               'linestyle':'--' if dashed else '-'})
    if label:
        ax.text((start[0]+end[0])/2,(start[1]+end[1])/2+.013,label,fontsize=8,ha='center',color='#526474')


def connector(ax, points, label=None):
    ax.plot([p[0] for p in points[:-1]],[p[1] for p in points[:-1]],color='#526474',lw=1.25)
    arrow(ax,points[-2],points[-1])
    if label:
        ax.text(*label[:2],label[2],fontsize=8,ha='center',color='#526474')


def architecture():
    fig,ax=plt.subplots(figsize=(13,7.2))
    ax.set(xlim=(0,1),ylim=(0,1)); ax.axis('off')
    ax.text(.02,.96,'SYSTEM ARCHITECTURE AND EVIDENCE BOUNDARIES',fontsize=16,weight='bold',color='#163144')
    ax.text(.02,.91,'Current software path: tested with simulated telemetry. Hardware attachment remains to be verified.',fontsize=10,color='#526474')
    box(ax,.02,.71,.20,.15,'ESP32 / USB bridge*\n439-record telemetry replay\nMulti-station simulator','gray')
    box(ax,.29,.71,.17,.15,'Mosquitto MQTT\nflood/+/telemetry\nlocal broker','blue')
    box(ax,.53,.71,.20,.15,'FastAPI ingestion\nschema + sensor quality\nduplicate message key','blue')
    box(ax,.80,.71,.17,.15,'PostgreSQL\nstations\nmeasurements','green')
    arrow(ax,(.22,.785),(.29,.785)); arrow(ax,(.46,.785),(.53,.785)); arrow(ax,(.73,.785),(.80,.785))
    box(ax,.52,.45,.21,.16,'Live forecast\n7 timestamp-based features\nlegacy synthetic models\n+15 / +30 minutes','orange')
    box(ax,.80,.45,.17,.16,'Snapshot + quality\nred / amber zones\nstation thresholds','blue')
    arrow(ax,(.885,.71),(.885,.61))
    arrow(ax,(.80,.49),(.73,.49)); arrow(ax,(.73,.56),(.80,.56))
    box(ax,.02,.45,.20,.16,'React + Leaflet\nwater-level history\nsource / freshness labels\nroute alternatives','green')
    box(ax,.29,.45,.17,.16,'SSE updates\nHTTP fallback\nuser route request','blue')
    connector(ax,[(.94,.61),(.94,.65),(.38,.65),(.38,.61)],(.58,.67,'snapshot stream'))
    arrow(ax,(.29,.53),(.22,.53))
    box(ax,.29,.21,.24,.15,'Valhalla / OSRM / ORS\nroad graph from OpenStreetMap\nexternal candidate generation','gray')
    box(ax,.66,.21,.31,.15,'Geometry validation + ranking\nred exclusion including snap connectors\namber union length / V3 priority\nrecheck latest snapshot','orange')
    arrow(ax,(.38,.45),(.38,.36)); arrow(ax,(.885,.45),(.885,.36)); arrow(ax,(.53,.285),(.66,.285))
    connector(ax,[(.80,.36),(.80,.40),(.12,.40),(.12,.45)],(.44,.415,'selected route + alternatives'))
    ax.text(.02,.09,'* USB/MQTT firmware compatibility must be checked against the actual flashed firmware; no new chip test is claimed.',fontsize=9,color='#526474')
    ax.text(.02,.045,'The 439-record log covers 8 min 15 s: telemetry evidence only. NYC model research is a separate offline pipeline.',fontsize=9,color='#526474')
    save(fig,'system_architecture')


def research_flow():
    fig,ax=plt.subplots(figsize=(12,6.5));ax.set(xlim=(0,1),ylim=(0,1));ax.axis('off')
    ax.text(.02,.95,'FORECAST EXPERIMENT: LOCK BEFORE EVALUATION',fontsize=16,weight='bold',color='#163144')
    labels=[('FloodNet archive\n36 files, checksum manifest\nraw input / processed target','gray'),
            ('Causal preprocessing\n5-minute right-closed bins\n6 past bins → 17 features','blue'),
            ('Time split + 24 h embargo\ntrain before Jan 2023\nvalidation Jan–Jun 2023','blue')]
    for i,(label,kind) in enumerate(labels):
        box(ax,.02+i*.33,.66,.29,.19,label,kind)
        if i<2:arrow(ax,(.31+i*.33,.755),(.35+i*.33,.755))
    box(ax,.68,.34,.29,.20,'Common-input comparison\npersistence / extrapolation / RF\nXGBoost squared / absolute loss\nclassifier + regression OR','orange')
    box(ax,.35,.34,.29,.20,'Validation-only selection\nmodel by balanced MAE\nalert thresholds by CSI\nfreeze parameters + hashes','orange')
    box(ax,.02,.34,.29,.20,'Locked temporal test\nJul–Oct 2023; Sep unavailable\nV3 stations shown separately\nno test-based retuning','green')
    arrow(ax,(.825,.66),(.825,.54));arrow(ax,(.68,.44),(.64,.44));arrow(ax,(.35,.44),(.31,.44))
    box(ax,.02,.08,.95,.15,'Auditable outputs: per-window predictions, wet/dry errors, PR/CSI/FAR, event lead time, missing coverage,\none-factor ablations and paired deployment-day bootstrap. Bundle/replay integration is a subsequent task.','gray')
    arrow(ax,(.165,.34),(.165,.23))
    ax.text(.02,.015,'Target = final processed observation in (t+5, t+10] min; offline silver labels, not a guarantee of causal ground truth.',fontsize=9,color='#526474')
    save(fig,'forecast_method')


def routing_flow():
    fig,ax=plt.subplots(figsize=(12,6.7));ax.set(xlim=(0,1),ylim=(0,1));ax.axis('off')
    ax.text(.02,.95,'ROUTING: COMMON CANDIDATES, EXPLICIT DETOUR BUDGET',fontsize=15,weight='bold',color='#163144')
    box(ax,.02,.69,.28,.18,'Origin / destination + snapshot\nreject missing hazard data\nreject endpoints in red zones','blue')
    box(ax,.36,.69,.28,.18,'Generate and cache candidates\nbase / red avoid / red+amber avoid\nstore response, ETA and latency','gray')
    box(ax,.70,.69,.28,.18,'Validate each candidate\ncheck route + snap connectors\nred intersection → reject\nexcessive snap → reject','orange')
    arrow(ax,(.30,.78),(.36,.78));arrow(ax,(.64,.78),(.70,.78))
    box(ax,.70,.37,.28,.20,'Find fastest hard-safe candidate\nTmin = minimum candidate ETA\nkeep ETA ≤ Tmin + B\nB ∈ {60, 120} seconds','orange')
    box(ax,.36,.37,.28,.20,'Rank within allowed candidates\n1. amber union length (metres)\n2. ETA\n3. distance / stable identifier','blue')
    box(ax,.02,.37,.28,.20,'Recheck current snapshot\nchanged hazards may invalidate\nreturn a valid route or\nan explicit failure','green')
    arrow(ax,(.84,.69),(.84,.57));arrow(ax,(.70,.47),(.64,.47));arrow(ax,(.36,.47),(.30,.47))
    ax.text(.02,.25,'V3 comparison: minimize exposure first; within the same exposure group, use clearance only in an ETA window.',fontsize=10,color='#526474')
    ax.text(.02,.19,'Its 60-second ETA window is not a total detour cap. Budget variants impose the cap before exposure ranking.',fontsize=10,color='#526474')
    ax.text(.02,.10,'Research status: evaluated on frozen synthetic hazard scenarios. Deployment of a budget policy is opt-in and separate.',fontsize=9,color='#526474')
    ax.text(.02,.045,'No globally optimal path claim: results are limited to the common candidates returned by the external routing engine.',fontsize=9,color='#526474')
    save(fig,'routing_method')


def route_results():
    path = ROOT/'research_revision/output/routing_v1/ranking_denominator_audit.csv'
    frame=pd.read_csv(path);frame=frame[frame.cohort=='evaluation'].set_index('policy')
    order=['first_safe','fastest','budget60','budget120','v3','min_exposure']
    names=['First safe','Fastest','Budget +60 s','Budget +120 s','V3 rule','Min exposure']
    colors=['#a8b4bd','#8496a5','#549dc7','#206b9f','#dd9f48','#a9b771']
    fig,axes=plt.subplots(1,2,figsize=(12,5.3),gridspec_kw={'wspace':.45})
    for ax,column,title,unit in zip(axes,['mean_exposure_m_amber_affected','mean_extra_s_amber_affected'],
                                   ['Amber-zone exposure','Additional estimated travel time'],['metres','seconds vs fastest hard-safe']):
        values=frame.loc[order,column]
        ax.barh(names,values,color=colors,height=.65);ax.invert_yaxis();ax.set_xlabel(unit,fontsize=10)
        ax.set_title(title,fontsize=13,pad=12);ax.spines[['top','right']].set_visible(False)
        ax.set_xlim(0,max(values)*1.22);ax.grid(axis='x',alpha=.17);ax.set_axisbelow(True)
        for i,value in enumerate(values):ax.text(value+max(values)*.018,i,f'{value:.1f}',va='center',fontsize=10)
    fig.suptitle('Same candidate pool: exposure–travel-time trade-off',fontsize=16,weight='bold',y=1.02)
    fig.text(.02,-.05,'29 valid amber-affected evaluation scenarios, 10 origin–destination pairs. Synthetic hazard circles; router-estimated ETA.\n48 planned cases: 8 baseline snap exclusions, 1 blocked endpoint, 39 valid candidate sets. Budget chosen on development cases.',fontsize=9,color='#526474')
    save(fig,'routing_tradeoff')
    return {str(path):digest(path)}


def main():
    DEST.mkdir(parents=True,exist_ok=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','pdf.fonttype':42,'svg.fonttype':'none'})
    architecture();research_flow();routing_flow();sources=route_results()
    save_json(DEST/'figure_manifest.json',{'at_utc':utc_now(),'code_sha256':digest(__file__),'sources':sources,
              'files':{p.name:digest(p) for p in DEST.glob('*') if p.suffix in ('.png','.svg','.pdf')},
              'status':'Architecture/method and routing results only; AI result figures await the full run.'})
    print('Exported 4 figures in PNG/PDF/SVG:',DEST)


if __name__=='__main__':
    main()
