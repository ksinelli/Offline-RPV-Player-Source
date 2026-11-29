"""Recording-bound, opt-in local running hypothesis. Never assigns recorded modes.
100ms is the selected OBS-clock median, not a recovered replay clock.
"""
import hashlib,json,statistics,collections
from pathlib import Path
from rpv_local_sprite_track_v111 import usable
from rpv_presentation_v109 import CLIP_SHA
ROOT=Path(__file__).resolve().parents[1]; A=ROOT/'analysis';OUT=A/'movement_reconstruction_v113'
RECORDING='11925606761f94d5f3ee80117ac0f00c686e167c42a9c85d3f6ecd205fec7e68'
PROVENANCE='probable_always_run_user_recollection_observed_100ms_hypothesis_not_historical'; PERIOD=100

def phase_intervals(observations):
    result=[]
    for w in observations['windows']:
        last=None
        for a,b in zip(w['rows'],w['rows'][1:]):
            if not(usable(a) and usable(b) and 25<=b['obs_ms']-a['obs_ms']<=40 and a['best']['direction']==b['best']['direction']):last=None;continue
            delta=(b['best']['frame']-a['best']['frame'])%10
            if delta==1:
                t=(a['obs_ms']+b['obs_ms'])/2;r=(a['estimated_rpv_ms']+b['estimated_rpv_ms'])/2
                if last is not None:result.append(dict(window=w['start'],obs_interval_ms=round(t-last[0],3),estimated_rpv_interval_ms=round(r-last[1],3),previous_frame=last[2],frame=b['best']['frame']))
                last=(t,r,b['best']['frame'])
            elif delta: last=None
    return result

def profile(m):return (m['body'],m['direction']&7,m['flags'],tuple(sorted(m['equipment'].items())))
def eligible(m):return m['body']==400 and not m['flags']&0xc0 and not set(m['equipment'])&{'1','2','25'}
def xyz(m):return [m[k] for k in 'xyz']

def compile_rows(clip,manifest,evidence,player):
    if manifest['recording_sha256']!=RECORDING or evidence['recording_sha256']!=RECORDING or evidence['always_run_preference'] is not None:raise ValueError('recording/evidence identity mismatch')
    if player!=523245:raise ValueError('wrong player')
    by={r['index']:r for r in evidence['rows']}; actions=manifest['events'];events=clip['events'];rows=[];origin=None;counts=collections.Counter()
    for a,b in zip(actions,actions[1:]):
        i,j=a['index'],b['index'];t,u=a['time_ms'],b['time_ms'];reason=None
        if a['action']!='step':origin=None;continue
        if b['action']!='step' or a['segment']!=b['segment'] or a['direction']!=b['direction'] or a['endpoint_xyz']!=b['from_xyz'] or not 0<u-t<=500:reason='continuity'
        elif i not in by or j not in by:reason='missing_mode_evidence'
        elif any('walk' in by[k]['visual_mode_observations'] for k in (i,j)):reason='contradictory_observation'
        else:
            e,f=events[i],events[j];ma=[m for m in e['mobiles_upsert'] if m['serial']==player];mb=[m for m in f['mobiles_upsert'] if m['serial']==player]
            if not(e.get('recorded_packet_id')==f.get('recorded_packet_id')==151 and len(ma)==len(mb)==1 and eligible(ma[0]) and eligible(mb[0]) and profile(ma[0])==profile(mb[0]) and xyz(ma[0])==a['endpoint_xyz'] and xyz(mb[0])==b['endpoint_xyz']):reason='profile'
            else:
                for v in events[i+1:j]:
                    if player in v['mobiles_remove'] or (v.get('recorded_animation') or {}).get('serial')==player or any(m['serial']==player and (profile(m)!=profile(ma[0]) or xyz(m)!=xyz(ma[0])) for m in v['mobiles_upsert']):reason='intervening_barrier';break
        if reason:counts[reason]+=1;origin=None;continue
        if origin is None:origin=t
        rows.append(dict(serial=player,start_ms=t,end_ms=u,index=i,next_index=j,origin_ms=origin,xyz=a['endpoint_xyz'],body=400,direction=a['direction'],mode_evidence='observed_run' if by[i]['visual_mode_observations'].get('run') else 'probable_user_recollection_only'))
    return rows,dict(counts)

def sample(row,t,cursor,body,direction,pos,explicit=False):
    if explicit or not row['start_ms']<=t<row['end_ms'] or not row['index']<=cursor<row['next_index'] or body!=row['body'] or direction!=row['direction'] or list(pos)!=row['xyz']:return None
    return 2,(t-row['origin_ms'])//PERIOD%10

def main():
    p=A/'movement_reconstruction_v108/clip_status_text.json';raw=p.read_bytes();assert hashlib.sha256(raw).hexdigest()==CLIP_SHA
    clip=json.loads(raw);manifest=json.loads((A/'movement_reconstruction_v87/movement_intents.json').read_bytes());evidence=json.loads((A/'movement_reconstruction_v112/local_mode_evidence.json').read_bytes());obs=json.loads((A/'movement_reconstruction_v111/robe_dense.json').read_bytes());intervals=phase_intervals(obs);rows,rejected=compile_rows(clip,manifest,evidence,523245)
    track=dict(schema='offline-rpv-local-running-hypothesis/1',provenance=PROVENANCE,clip_sha256=CLIP_SHA,recording_sha256=RECORDING,duration_ms=clip['end_ms'],player_serial=523245,always_run_preference=None,user_recollection='very_likely_not_certain',candidate_period_ms=PERIOD,rows=rows)
    OUT.mkdir(exist_ok=True);f=OUT/'local_running_hypothesis.json';f.write_text(json.dumps(track,separators=(',',':'))+'\n');r=dict(windows=len(rows),duration_ms=sum(x['end_ms']-x['start_ms'] for x in rows),mode_evidence=dict(collections.Counter(x['mode_evidence'] for x in rows)),rejected=rejected,interval_count=len(intervals),median_obs_ms=statistics.median(x['obs_interval_ms'] for x in intervals),median_estimated_rpv_ms=statistics.median(x['estimated_rpv_interval_ms'] for x in intervals),obs_distribution=dict(collections.Counter(x['obs_interval_ms'] for x in intervals)),intervals=intervals,track_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),limitations=['User recollection probable, not confirmed setting or recorded mode','100 ms is a hypothesis from selected OBS frame intervals, not a verified replay period','No interpolation or coordinate change; opt-in only','Unarmed visible nonwar human continuous same-direction steps only','Native runtime unverified']);(OUT/'report.json').write_text(json.dumps(r,indent=2)+'\n');print({k:v for k,v in r.items() if k!='intervals'})
if __name__=='__main__':main()
