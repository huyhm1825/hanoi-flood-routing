"""Scientific figures from completed immutable experiment tables."""
import json
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from research.common import ROOT,OUTPUT,digest,save_json,utc_now
from research.figures import DEST,save

NAMES={'persistence':'Persistence','linear10':'Linear trend','random_forest':'Random forest','xgb_l2':'XGBoost L2','xgb_l1':'XGBoost L1'}
RULES={'regressor_only':'Persistence','classifier_only':'Classifier','hybrid_or':'Hybrid OR'}


def clean(axes):
    for ax in np.asarray(axes).reshape(-1):
        ax.spines[['top','right']].set_visible(False);ax.grid(axis='y',alpha=.18);ax.set_axisbelow(True)


def main():
    DEST.mkdir(parents=True,exist_ok=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10})
    forecast=pd.read_csv(OUTPUT/'forecast_comparison.csv')
    fig,axes=plt.subplots(1,2,figsize=(11.6,4.3),layout='constrained')
    for ax,cohort in zip(axes,['validation','test']):
        rows=forecast[forecast.cohort==cohort];x=np.arange(len(rows))
        ax.bar(x,rows.bmae_cm,color=['#267b87','#849cae','#bc793d','#4e6a9a','#9066a0'])
        ax.set_xticks(x,[NAMES[f].replace(' ','\n') for f in rows.family]);ax.set_ylabel('Balanced MAE (cm)')
        ax.set_title(f'{cohort.title()}: {int(rows.iloc[0]["n"]):,} windows')
        for i,v in enumerate(rows.bmae_cm):ax.text(i,v+.12,f'{v:.2f}',ha='center',fontsize=9)
        ax.set_ylim(0,max(rows.bmae_cm)*1.16)
    clean(axes);save(fig,'forecast_comparison')
    alerts=pd.read_csv(OUTPUT/'alert_comparison.csv');events=pd.read_csv(OUTPUT/'event_metrics.csv')
    a=alerts[alerts.cohort=='test'];e=events[events.cohort=='test'];x=np.arange(3)
    fig,axes=plt.subplots(1,2,figsize=(11.6,4.3),layout='constrained')
    axes[0].bar(x-.18,a.precision*100,.36,label='Precision',color='#267b87')
    axes[0].bar(x+.18,a.recall*100,.36,label='Recall',color='#bc793d')
    axes[0].set_xticks(x,[RULES[r] for r in a.rule]);axes[0].set(ylabel='Window metric (%)',ylim=(0,105),title='6,397 positive / 1,058,020 test windows');axes[0].legend(frameon=False)
    axes[1].bar(x,e.event_recall_known_onset*100,color='#4e6a9a')
    axes[1].set_xticks(x,[RULES[r] for r in e.rule]);axes[1].set(ylabel='Detected episodes (%)',ylim=(0,100),title='544 known-onset episodes; 164 censored')
    for i,row in enumerate(e.itertuples()):
        axes[1].text(i,row.event_recall_known_onset*100+2,f'{row.detected_known_onset}/544',ha='center')
    clean(axes);save(fig,'alert_tradeoff')
    intervals=pd.read_csv(OUTPUT/'bootstrap_intervals.csv')
    c=intervals[(intervals.study=='ablation')&(intervals.cohort=='test')].reset_index(drop=True)
    fig,ax=plt.subplots(figsize=(10,3.7),layout='constrained');y=np.arange(len(c))
    ax.errorbar(c.bmae_difference_cm,y,xerr=[c.bmae_difference_cm-c.ci_low_cm,c.ci_high_cm-c.bmae_difference_cm],fmt='o',color='#267b87',capsize=5)
    ax.axvline(0,color='#555',ls='--',lw=1)
    ax.set_yticks(y,['L1 loss','Delta target','Wet weight 5','History only (6)'])
    ax.set(xlabel='Test balanced MAE difference from XGBoost L2 depth 3 (cm)',title='Single-factor ablations: 1,000 paired deployment-day bootstrap samples')
    ax.spines[['top','right']].set_visible(False);ax.grid(axis='x',alpha=.2);save(fig,'ablation_intervals')
    table=pd.read_csv(ROOT/'research_revision/output/integration_v1/policy_summary.csv').set_index('policy').loc[['sensor_only','regression_plus_sensor','hybrid_plus_sensor']]
    fig,axes=plt.subplots(1,2,figsize=(11.6,4.2),layout='constrained');names=['Sensor only','Sensor +\npersistence','Sensor +\nhybrid']
    axes[0].bar(names,100*table.avoided_affected/table.baseline_affected_wet,color=['#8b9aa9','#4e6a9a','#267b87'])
    axes[0].set(ylabel='Affected decisions avoided (%)',ylim=(0,100),title='2,320 affected wet scenario decisions')
    axes[1].bar(names,table.needless_detour_dry,color=['#8b9aa9','#4e6a9a','#267b87']);axes[1].set(ylabel='Needless dry detours (count)',title='186,831 scenario decisions per policy')
    for i,value in enumerate(table.needless_detour_dry):axes[1].text(i,value+10,str(value),ha='center')
    clean(axes);save(fig,'integration_tradeoff')
    paths=[OUTPUT/name for name in ['forecast_comparison.csv','alert_comparison.csv','event_metrics.csv','bootstrap_intervals.csv']]
    paths.append(ROOT/'research_revision/output/integration_v1/policy_summary.csv')
    save_json(DEST/'ai_figures_manifest.json',{'at_utc':utc_now(),'code_sha256':digest(__file__),
              'source_tables':{str(p.relative_to(ROOT)):digest(p) for p in paths},
              'figures':['forecast_comparison','alert_tradeoff','ablation_intervals','integration_tradeoff'],
              'integration_caveat':'NYC depth to synthetic Hanoi circles; duplicated trace across OD is not an independent observation.'})
    print('Four AI result figures written as PNG/PDF/SVG.')


if __name__=='__main__':main()
