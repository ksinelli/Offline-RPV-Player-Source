"""Arch Enemy v68: deterministic cache cleanup and OBS-constrained movement experiment.
The original v66/v67 event streams remain unchanged. The native renderer's dispatch
selector is changed only for a narrow, explicitly annotated presentation segment.
No raw RPV packets are synthesized, no new event timestamps or interpolation.
"""
import argparse, bisect, collections, copy, csv, hashlib, json, math
from pathlib import Path

DIRS=[(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1)]
START=(5993,405,-22); TARGET=(5987,419,-22)
BEGIN=7911; END=13302; RADIUS=24

def xyz(m):return (m['x'],m['y'],m['z'])
def write_json(path,data):path.write_text(json.dumps(data,sort_keys=True,separators=(',',':'))+'\n',encoding='utf-8')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def clean_cache(boot,clip):
    result=copy.deepcopy(clip);player=boot['world']['player_serial']
    active={m['serial']:m for m in boot['world']['mobiles'] if m['serial']!=player}
    evicted={}; retirements=[]; restorations=[]
    for e in result['events']:
        pid=e['packet_id'];t=e['time_ms'];fresh={m['serial'] for m in e['mobiles_upsert'] if pid in (0x20,0x77,0x78)}
        for s in e['mobiles_remove']:active.pop(s,None);evicted.pop(s,None)
        for m in e['mobiles_upsert']:
            s=m['serial']
            if s==player:continue
            if s in evicted:
                # Fail closed: this specific recording restores every evicted mobile
                # via full 0x78 snapshot, including worn equipment. Do not generalize
                # to other recordings without handling partial reintroduction.
                if pid!=0x78:raise ValueError(f'Unexpected reintroduction 0x{pid:02x} for {s:x}')
                equipment=set(m['equipment'].values());upserts={i['serial'] for i in e['items_upsert']}
                if not equipment<=upserts:raise ValueError('Incomplete returning equipment snapshot')
                restorations.append({'serial':s,'time_ms':t,'packet_id':pid,'equipment_count':len(equipment)})
                evicted.pop(s)
            if pid in (0x77,0x78):active[s]=m
        if any(i['parent'] in evicted for i in e['items_upsert']):raise ValueError('Update of evicted mobile equipment')
        if pid==0x20:
            for m in e['mobiles_upsert']:
                if m['serial']!=player:continue
                for s,other in list(active.items()):
                    if s not in fresh and max(abs(m['x']-other['x']),abs(m['y']-other['y']))>RADIUS:
                        e['mobiles_remove'].append(s);evicted[s]=active.pop(s)
                        retirements.append({'time_ms':t,'index':e['index'],'serial':s,'mobile_xyz':xyz(other),'player_xyz':xyz(m),'radius':RADIUS})
    return result,retirements,restorations

def graph(boot,clip):
    player=boot['world']['player_serial'];prev={m['serial']:m for m in boot['world']['mobiles']};edges=collections.defaultdict(set)
    for e in clip['events']:
        pid=e['packet_id']
        for s in e['mobiles_remove']:prev.pop(s,None)
        if pid not in (0x20,0x77,0x78):continue
        for m in e['mobiles_upsert']:
            s=m['serial'];old=prev.get(s);prev[s]=m;q=xyz(m)
            if not old:continue
            a=xyz(old)
            if pid==0x77 and s!=player and (q[0]-a[0],q[1]-a[1]) in DIRS and all(5983<=r[0]<=5995 and 405<=r[1]<=420 for r in (a,q)) and abs(q[2]-a[2])<=2:edges[a].add(q)
    return edges

def screen(q):
    x,y,z=[q[i]-START[i] for i in range(3)]
    return (22*(y-x),-22*(x+y)+4*z)

def solve(boot,clip,trace):
    edges=graph(boot,clip);steps=[(e['index'],e['time_ms'],e['forced_direction']&7) for e in clip['events'] if BEGIN<e['time_ms']<END and e['packet_id']==0x97]
    assert len(steps)==24
    ts=[r[0] for r in trace];shifts=[r[3:5] for r in trace];v0=8200;v1=13700
    def at(t):
        i=bisect.bisect_left(ts,t)
        if i==0:return shifts[0]
        if i==len(ts):return shifts[-1]
        f=(t-ts[i-1])/(ts[i]-ts[i-1]);return tuple(shifts[i-1][k]+f*(shifts[i][k]-shifts[i-1][k]) for k in range(2))
    start=at(v0);end=at(v1);end_mismatch=tuple(screen(TARGET)[k]-(end[k]-start[k]) for k in range(2))
    trials=[]
    for delay in [-100,0,100,200,300]:
        for lam in [0,1,2]:
            states={START:(0.,1,[])}
            for idx,t,d in steps:
                f=(t-BEGIN)/(END-BEGIN);vt=max(v0,min(v1,v0+f*(v1-v0)+delay));s=at(vt)
                # endpoint calibration is used ONLY to score paths, never for render interpolation.
                measured=tuple(s[k]-start[k]+f*end_mismatch[k] for k in range(2));new={}
                for a,(cost,count,path) in sorted(states.items()):
                    for q in sorted(edges[a]|{a}):
                        if q==a:pen=1
                        else:
                            k=DIRS.index((q[0]-a[0],q[1]-a[1]));pen=min((k-d)%8,(d-k)%8)
                            if pen>1:continue
                        n=cost+sum((screen(q)[k]-measured[k])**2 for k in range(2))/22**2+lam*pen
                        if q not in new or n<new[q][0]-1e-8:new[q]=(n,count,path+[{'index':idx,'time_ms':t,'recorded_direction':d,'xyz':q,'from_xyz':a}])
                        elif abs(n-new[q][0])<1e-8:new[q]=(new[q][0],new[q][1]+count,new[q][2])
                states=new
            score,count,path=states[TARGET]
            trials.append({'lag_ms':delay,'heading_penalty':lam,'score':score,'equal_best_paths':count,'path':path})
    # Compare like-for-like: fixed heading penalty=1, choose alignment of minimum cost.
    best=min((r for r in trials if r['heading_penalty']==1),key=lambda r:r['score'])
    if best['equal_best_paths']!=1:raise ValueError('No single best candidate at selected alignment')
    return best,trials,{'reference_video_start_ms':v0,'reference_video_end_ms':v1,'endpoint_pixel_mismatch':end_mismatch,'method':'OBS static-feature optical-flow displacement, endpoint-calibrated for ranking only; 0x77 observed adjacency graph; one-tile move/hold per recorded 0x97, heading deviation at most 1; uncertain alignment and acceptance; no reconstructed timing offsets'}

def apply_route(boot,clip,path):
    result=copy.deepcopy(clip);player=boot['world']['player_serial'];byidx={r['index']:r for r in path}
    for e in result['events']:
        if e['index'] not in byidx:continue
        r=byidx[e['index']];assert e['packet_id']==0x97 and e['time_ms']==r['time_ms'] and len(e['mobiles_upsert'])==1
        m=e['mobiles_upsert'][0];assert m['serial']==player
        # Existing native v65 reader dispatches absolute positions on 0x20 only.
        # This is a PRESENTATION opcode, NOT a recorded/server packet. Retain full
        # source event in the immutable v67 file and explicit provenance here.
        e['recorded_packet_id']=e['packet_id'];e['presentation_provenance']='v68_obs_ranked_experimental_step_not_recorded_absolute_xyz'
        e['packet_id']=0x20
        a=r['from_xyz'];q=r['xyz'];m['x'],m['y'],m['z']=q
        if q!=a:m['direction']=DIRS.index((q[0]-a[0],q[1]-a[1]))
        else:m['direction']=r['recorded_direction']
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('original',type=Path);p.add_argument('v67',type=Path);p.add_argument('trace',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    bpath=a.v67/'bootstrap.json';boot=json.loads(bpath.read_bytes());old=json.loads((a.v67/'clip.json').read_bytes());raw=json.loads((a.original/'clip.json').read_bytes());assert sha(bpath)==old['bootstrap_sha256']==raw['bootstrap_sha256']
    cached,ret,rest=clean_cache(boot,old)
    with a.trace.open() as f:trace=[list(map(float,r)) for r in csv.reader(f)]
    best,trials,method=solve(boot,raw,trace)
    guided=apply_route(boot,cached,best['path'])
    assert len(raw['events'])==len(cached['events'])==len(guided['events'])==46109
    assert all((a['index'],a['time_ms'],a['packet_id'])==(b['index'],b['time_ms'],b.get('recorded_packet_id',b['packet_id'])) for a,b in zip(raw['events'],guided['events']))
    assert len(best['path'])==24 and best['path'][-1]['xyz']==TARGET
    assert all(all(a[k]==b[k] for k in a if k!='mobiles_remove') and b['mobiles_remove'][:len(a['mobiles_remove'])]==a['mobiles_remove'] for a,b in zip(old['events'],cached['events']))
    assert all(a==b for a,b in zip(cached['events'],guided['events']) if a['index'] not in {r['index'] for r in best['path']})
    a.output.mkdir(parents=True,exist_ok=True);(a.output/'bootstrap.json').write_bytes(bpath.read_bytes());write_json(a.output/'clip_cache_only.json',cached);write_json(a.output/'clip.json',guided)
    report={'packet_count':46109,'duration_ms':raw['end_ms'],'clip_sha256':sha(a.output/'clip.json'),'cache_only_sha256':sha(a.output/'clip_cache_only.json'),'bootstrap_sha256':sha(a.output/'bootstrap.json'),'v67_sha256':sha(a.v67/'clip.json'),'original_v66_sha256':sha(a.original/'clip.json'),'cache_retirements':len(ret),'full_snapshot_restorations':len(rest),'retirements':ret,'restorations':rest,'watched_mobile':'0x3dcac','watched_retirement_after_last_update':[r for r in ret if r['serial']==0x3dcac and 322770<r['time_ms']<383646],'original_recorded_player_anchor_unchanged':True,'movement_candidate':best,'alignment_trials':trials,'method':method,'limitations':['cache radius is experimental, not historical range proof','movement candidate uses OBS to rank routes; sensitivity shows some command endpoints change with alignment','only 7.911–13.302s experiment, not general coordinate solution','no native Windows visual verification']}
    write_json(a.output/'report.json',report);print({k:report[k] for k in ['packet_count','cache_retirements','full_snapshot_restorations','watched_retirement_after_last_update','clip_sha256','cache_only_sha256']});print('best lag/score',best['lag_ms'],best['score'],'endpoint',best['path'][-1])
if __name__=='__main__':main()
