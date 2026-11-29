"""Auditable, recording-bound legacy mobile semantics and ghost animation candidates."""
import collections, hashlib, json
from pathlib import Path
from rpv_inspector import inspect,parse_events
from rpv_team_locomotion_v115 import ALLIES,PLAYER,team_audit
from rpv_corner_locomotion_v114 import actor,stable_between
from rpv_inferred_locomotion_v113 import RECORDING
from rpv_presentation_v109 import CLIP_SHA
ROOT=Path(__file__).resolve().parents[1]; A=ROOT/'analysis'; OUT=A/'movement_reconstruction_v116'
DIRS=[(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1)]

def accepted_move(before,after,direction):
    return 0<=direction<8 and (after[0]-before[0],after[1]-before[1])==DIRS[direction]

def audit(clip,boot,manifest,info,parsed):
    assert info['md5_valid'] and parsed['complete'] and not parsed['error']
    teams=team_audit(clip,boot,info,parsed); team={r['serial']:2 if r['serial'] in ALLIES else 5 for r in teams['identities']}; team[PLAYER]=2
    observations=collections.Counter(); transitions=collections.Counter(); last={}; modern=0; raw_flags=collections.Counter(); raw_noto=collections.Counter()
    for event in parsed['events']:
        p=info['raw'][event['raw_offset']:event['raw_offset']+event['packet_size']];op=p[0]
        if op==0x17: modern+=1
        if op==0x77 and len(p)==17:s=int.from_bytes(p[1:5],'big');f=p[15];n=p[16]
        elif op==0x78 and len(p)>=23:s=int.from_bytes(p[3:7],'big');f=p[17];n=p[18]
        else:continue
        raw_flags[s]+=bool(f&4);raw_noto[(s,n)]+=1
        if s in team:
            observations[s]+=1
            if s in last and last[s]!=bool(f&4):transitions[s]+=1
            last[s]=bool(f&4)
    # Audit current normalized flags and notoriety for all actors, including initial snapshot.
    norm=collections.Counter(); flagcounts=collections.Counter()
    for m in boot['world']['mobiles']+[m for e in clip['events'] for m in e['mobiles_upsert']]:
        norm[(m['serial'],m['notoriety'])]+=1;flagcounts[m['serial']]+=bool(m['flags']&4)
    assert all(n==team[s] for s,n in norm if s in team)
    events=clip['events']; actions=manifest['events']; rows=[]; rejected=collections.Counter(); items={m['serial']:m for m in boot['world']['items']}; snapshots={}
    wanted={v['index'] for v in actions if v['action'] in ('step','legacy_unresolved')}
    for e in events:
        for s in e['items_remove']:items.pop(s,None)
        for item in e['items_upsert']:items[item['serial']]=item
        if e['index'] in wanted:
            m=actor(e,PLAYER)
            if m and m['body']==402:snapshots[e['index']]=items.get(m['equipment'].get('22'),{}).get('art')
    for a,b in zip(actions,actions[1:]):
        i,j=a['index'],b['index'];t,u=a['time_ms'],b['time_ms']
        if i not in snapshots:continue
        if snapshots[i]!=8270:rejected['shroud']+=1;continue
        m=actor(events[i],PLAYER)
        if a['action'] not in ('step','legacy_unresolved') or not 0<u-t<=500:rejected['duration']+=1;continue
        if events[i].get('recorded_packet_id',events[i]['packet_id'])!=151:rejected['packet']+=1;continue
        if not stable_between(events,i,j,PLAYER,m):rejected['barrier']+=1;continue
        rows.append(dict(index=i,next_index=j,start_ms=t,end_ms=u,direction=a['direction'],body=402,action=a['action'],endpoint_xyz=a.get('endpoint_xyz')))
    return dict(teams=team,modern_status_packets=modern,raw_poison_flag_observations=dict(raw_flags),raw_poison_transitions=dict(transitions),normalized_poison_flag_observations=dict(flagcounts),normalized_nonteam_notoriety_3=[s for (s,n) in norm if n==3],team_notoriety_conflicts=0,ghost_windows=rows,ghost_rejected=dict(rejected),ghost_total_ms=sum(r['end_ms']-r['start_ms'] for r in rows),ghost_action_counts=dict(collections.Counter(r['action'] for r in rows)),ghost_near_1417=[r for r in rows if 853000<=r['start_ms']<864000],recording_sha256=RECORDING,clip_sha256=CLIP_SHA)

def main():
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('rpv',type=Path);p=ap.parse_args().rpv;assert hashlib.sha256(p.read_bytes()).hexdigest()==RECORDING
    cp=A/'movement_reconstruction_v108/clip_status_text.json';assert hashlib.sha256(cp.read_bytes()).hexdigest()==CLIP_SHA
    clip=json.loads(cp.read_bytes());boot=json.loads((A/'classicuo_full_v66/bootstrap.json').read_bytes());manifest=json.loads((A/'movement_reconstruction_v87/movement_intents.json').read_bytes());info=inspect(p);r=audit(clip,boot,manifest,info,parse_events(info));OUT.mkdir(exist_ok=True);(OUT/'report.json').write_text(json.dumps(r,indent=2)+'\n');print({k:v for k,v in r.items() if k not in ('ghost_windows','ghost_near_1417')});print('near 14:17',len(r['ghost_near_1417']))
if __name__=='__main__':main()
