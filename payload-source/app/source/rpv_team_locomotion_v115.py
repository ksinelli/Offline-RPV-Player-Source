"""Recording-specific team audit and conservative end-of-run sprite window extension."""
import collections, hashlib, json, re
from pathlib import Path
from rpv_corner_locomotion_v114 import (actor, stable_between, appearance, validate)
from rpv_inferred_locomotion_v113 import eligible, xyz, RECORDING, PERIOD
from rpv_presentation_v109 import CLIP_SHA
from rpv_inspector import inspect, parse_events
ROOT=Path(__file__).resolve().parents[1]; A=ROOT/'analysis'; OUT=A/'movement_reconstruction_v115'
PLAYER=523245
ALLIES=(81433,96540,168178,215390,225282,253100,270026)
SCHEMA='offline-rpv-local-terminal-hypothesis/1'
PROVENANCE='probable_always_run_user_recollection_terminal_preview_100ms_not_historical'

def team_audit(clip,boot,info,parsed):
    if not(info['md5_valid'] and parsed['complete'] and not parsed['error']):raise ValueError('Invalid recording')
    teams=collections.defaultdict(collections.Counter); names=collections.defaultdict(collections.Counter); notoriety=collections.defaultdict(collections.Counter); attacks=[]; removals=collections.Counter(); ghost=collections.Counter()
    for m in boot['world']['mobiles']:
        if m['name']:names[m['serial']][m['name']]+=1
    for e in clip['events']:
        for s in e['mobiles_remove']:removals[s]+=1
        for m in e['mobiles_upsert']:
            if m['body'] in (402,403):ghost[m['serial']]+=1
        d=e.get('recorded_status');
        if d and d['name']:names[d['serial']][d['name']]+=1
        d=e.get('recorded_message')
        if d and d['type']==6:
            label=re.fullmatch(r'\(Team: (mw|CtF)(?: -- Flag: (?:mw|CtF))?\)',d.get('text',''))
            if label:teams[d['serial']][label[1]]+=1
        if d and d['serial']==PLAYER and d.get('text')=='ClOne is attacking you!':attacks.append(e['time_ms'])
    for e in parsed['events']:
        p=info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]
        if p[0]==0x77 and len(p)==17:s=int.from_bytes(p[1:5],'big');n=p[16]
        elif p[0]==0x78 and len(p)>=23:s=int.from_bytes(p[3:7],'big');n=p[18]
        else:continue
        notoriety[s][n]+=1
    assert tuple(sorted(s for s,t in teams.items() if set(t)=={'mw'}))==ALLIES
    assert all(set(notoriety[s])=={2} for s in ALLIES)
    identities=[dict(serial=s, names=dict(names[s]), team_labels=dict(t), raw_notoriety=dict(notoriety[s]), removals=removals[s], ghost_updates=ghost[s]) for s,t in sorted(teams.items())]
    return dict(identities=identities,ally_serials=ALLIES,clOne_attack_messages_ms=attacks,limitations=['Messages do not encode attacker serial','Notoriety is relative to recording player. Do not collapse duplicate names.','Field ownership and effects are not inferred from proximity; preserve recorded statuses and messages.'])

def extend(clip,manifest,evidence,previous):
    if manifest['recording_sha256']!=RECORDING or evidence['recording_sha256']!=RECORDING or previous['clip_sha256']!=CLIP_SHA:raise ValueError('Recording identity mismatch')
    events=clip['events']; actions=manifest['events']; by={x['index']:x for x in evidence['rows']}; old=previous['rows']; covered={r['index'] for r in old}; ending={r['next_index']:r for r in old}; out=[];rejected=collections.Counter()
    for a,b in zip(actions,actions[1:]):
        i,j=a['index'],b['index'];t,u=a['time_ms'],b['time_ms']
        if a['action']!='step' or i in covered or i not in ending:continue
        prior=ending[i]
        if b['action'] not in ('turn','absolute_sync') or not 0<u-t<=500 or prior['end_ms']!=t:rejected['boundary']+=1;continue
        if i not in by or 'walk' in by[i]['visual_mode_observations']:rejected['mode']+=1;continue
        m=actor(events[i],PLAYER)
        if m is None or not eligible(m) or events[i].get('recorded_packet_id')!=151 or xyz(m)!=a['endpoint_xyz'] or m['direction']&7!=a['direction']:rejected['state']+=1;continue
        if not stable_between(events,i,j,PLAYER,m):rejected['barrier']+=1;continue
        # Never animate the boundary itself: a turn or absolute reset ends this candidate.
        if b['action']=='turn' and (a['segment']!=b['segment'] or a['endpoint_xyz']!=b['from_xyz'] or b['from_xyz']!=b['endpoint_xyz']):rejected['turn']+=1;continue
        out.append(dict(serial=PLAYER,start_ms=t,end_ms=u,index=i,next_index=j,origin_ms=prior['origin_ms'],xyz=a['endpoint_xyz'],body=400,direction=a['direction'],mode_evidence='observed_run' if by[i]['visual_mode_observations'].get('run') else 'probable_user_recollection_only',terminal_boundary=b['action']))
    rows=sorted(old+out,key=lambda r:r['start_ms']);validate(rows)
    return rows,out,dict(rejected)

def unresolved_runs(manifest):
    runs=[];current=[]
    for a in manifest['events']:
        if a['action']=='legacy_unresolved':
            if current and a['time_ms']-current[-1]['time_ms']>500:runs.append(current);current=[]
            current.append(a)
        elif current:runs.append(current);current=[]
    if current:runs.append(current)
    return sorted([dict(start_ms=r[0]['time_ms'],end_ms=r[-1]['time_ms'],commands=len(r),interval=r[0]['interval']) for r in runs],key=lambda r:r['end_ms']-r['start_ms'],reverse=True)

def main():
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('rpv',type=Path);args=ap.parse_args();assert hashlib.sha256(args.rpv.read_bytes()).hexdigest()==RECORDING
    p=A/'movement_reconstruction_v108/clip_status_text.json';assert hashlib.sha256(p.read_bytes()).hexdigest()==CLIP_SHA
    clip=json.loads(p.read_bytes());boot=json.loads((A/'classicuo_full_v66/bootstrap.json').read_bytes());manifest=json.loads((A/'movement_reconstruction_v87/movement_intents.json').read_bytes());ev=json.loads((A/'movement_reconstruction_v112/local_mode_evidence.json').read_bytes());prev=json.loads((A/'movement_reconstruction_v114/local_corner_track.json').read_bytes())
    info=inspect(args.rpv);team=team_audit(clip,boot,info,parse_events(info));rows,added,rejected=extend(clip,manifest,ev,prev);OUT.mkdir(exist_ok=True);track=dict(prev,schema=SCHEMA,provenance=PROVENANCE,rows=rows);p=OUT/'local_terminal_track.json';p.write_text(json.dumps(track,separators=(',',':'))+'\n');r=dict(team=team,local=dict(windows=len(rows),added=len(added),duration_ms=sum(r['end_ms']-r['start_ms'] for r in rows),added_ms=sum(r['end_ms']-r['start_ms'] for r in added),boundaries=dict(collections.Counter(r['terminal_boundary'] for r in added)),rejected=rejected,sha256=hashlib.sha256(p.read_bytes()).hexdigest()),unresolved_runs=unresolved_runs(manifest));(OUT/'report.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(dict(local=r['local'],ally_serials=ALLIES,attacks=team['clOne_attack_messages_ms'],longest_unresolved=r['unresolved_runs'][:5]),indent=2))
if __name__=='__main__':main()
