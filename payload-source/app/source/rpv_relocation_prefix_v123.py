"""Conditional pre-relocation XY reconstruction. Do not constrain a prefix to
its teleport destination. Remote jump and wall-gap clues are optional hypotheses;
neither is an authoritative departure coordinate. No playback changes.
"""
import argparse,bisect,collections,hashlib,json
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_movement_reconstruction_v71 import write
from rpv_movement_reconstruction_v78 import life

def xyz(m):return tuple(m[k] for k in 'xyz')
def distance(a,b):return max(abs(a[i]-b[i]) for i in (0,1))

def extract(boot,feed,*,max_age=250,min_jump=5):
    """Last seen remote 0x77 -> 0x78, without intervening removal/body change.
    Last observed tile may precede the actual teleport trigger; not proof of teleport.
    Single-map original normalized feed only (not a presentation overlay).
    """
    player=boot['world']['player_serial'];last={};out=[];prev=-1;pt=-1
    for e in feed['events']:
        k,t,op=e['index'],e['time_ms'],e['packet_id']
        if k<=prev or t<pt:raise ValueError('unordered feed')
        prev,pt=k,t
        if e.get('recorded_packet_id',op)!=op:raise ValueError('presentation overlay')
        for s in e['mobiles_remove']:last.pop(s,None)
        if op not in (0x20,0x77,0x78):continue
        for m in e['mobiles_upsert']:
            s=m['serial'];q=xyz(m);body=m['body']
            if s==player:continue
            old=last.get(s);last[s]=(q,t,k,op,body)
            if old and op==0x78 and old[3]==0x77 and old[4]==body and life(body)!='unknown' and 0<=t-old[1]<=max_age and distance(q,old[0])>=min_jump:
                out.append(dict(serial=s,source=old[0],destination=q,life=life(body),source_index=old[2],arrival_index=k,age_ms=t-old[1]))
    return out

def witnesses(jumps,destination,mode,*,exclude=None,min_serials=3):
    rows=[r for r in jumps if tuple(r['destination'])==tuple(destination) and r['life']==mode and r['serial']!=exclude]
    if len({r['serial'] for r in rows})<min_serials:return []
    return rows

def region(rows,radius):
    if radius<0:raise ValueError('negative radius')
    return {(r['source'][0]+dx,r['source'][1]+dy) for r in rows for dx in range(-radius,radius+1) for dy in range(-radius,radius+1)}

def solve(start,facing,commands,allowed=None,*,max_cost=None,max_states=100000,max_total=1000000):
    """Open-end DP, alternative exact XY regions by command count. Every move
    is precisely a recorded heading step or hold. Preserve all tied minimum-cost
    paths. At each layer retain minimum cost per XY (future depends only on XY
    and recorded facing). Also count reachable distinct XYs within cost bound.
    No inference across a teleport or other authoritative anchor.
    """
    n=len(commands);allowed={int(k):{tuple(q[:2]) for q in v} for k,v in (allowed or {}).items()};start=tuple(start[:2]);f=facing&7
    if any(not 0<=k<=n for k in allowed):raise ValueError('invalid layer')
    if max_cost is None:max_cost=n
    if max_cost<0 or max_states<1 or max_total<1:raise ValueError('invalid budget')
    if 0 in allowed and start not in allowed[0]:return dict(status='no_path',at=0)
    layers=[{start:(0,1)}];back=[];total=1
    for k,c in enumerate(commands,1):
        d=c['direction']&7;dx,dy=DIRECTIONS[d];expected=d==f;f=d;states={};parents=collections.defaultdict(set)
        for p,(cost,count) in layers[-1].items():
            for move in (False,True):
                q=(p[0]+dx*move,p[1]+dy*move);v=cost+(move!=expected)
                if v>max_cost or (k in allowed and q not in allowed[k]):continue
                old=states.get(q)
                if old is None or v<old[0]:states[q]=(v,count);parents[q]={(p,move)}
                elif v==old[0]:states[q]=(v,old[1]+count);parents[q].add((p,move))
                if len(states)>max_states or total+len(states)>max_total:return dict(status='budget_exceeded',at=k)
        if not states:return dict(status='no_path',at=k)
        total+=len(states);layers.append(states);back.append(parents)
    finals=layers[-1];best=min(v[0] for v in finals.values());viable={q for q,v in finals.items() if v[0]==best};count=sum(finals[q][1] for q in viable);positions=[];actions=[]
    for k in range(n,0,-1):
        positions.append(sorted(viable));trans={v for q in viable for v in back[k-1][q]};actions.append(sorted({m for _,m in trans}));viable={p for p,_ in trans}
    assert viable=={start}
    return dict(status='conditional',min_exceptions=best,path_count=count,positions=positions[::-1],move_options=actions[::-1],reachable_final_xy=len(finals),reachable_final_positions=sorted(finals),total_layer_xy=total)

KINDS={'ctf_respawn_return','ctf_arena_entry_candidate','living_supply_return_candidate'}
def audit(timeline,mismatches,jumps,gaps):
    cases=[]
    for r in mismatches:
        if r['kind'] not in KINDS:continue
        s,e=r['start'],r['end'];cmd=[q for q in timeline if s['index']<q['index']<e['index'] and q['source']=='ack_prediction'];assert len(cmd)==r['commands'];mode=life(s['body']);base=solve(s['xyz'],s['direction'],cmd)
        rows=witnesses(jumps,e['xyz'],mode) if r['kind']=='ctf_arena_entry_candidate' else []
        # Never turn a respawn timer or a living return into a fixed departure pad.
        variants={str(radius):solve(s['xyz'],s['direction'],cmd,{len(cmd):region(rows,radius)}) for radius in (0,1) if rows}
        clues=[];ids=[c['index'] for c in cmd]
        if mode=='ghost' and r['kind']=='ctf_respawn_return':
            for g in gaps:
                k=max(t['index'] for t in g['received_tiles'])
                if not s['index']<k<e['index']:continue
                slot=bisect.bisect_left(ids,k);points={tuple(q[:2]) for q in g['possible_missing_xyz']};pred=tuple(cmd[slot-1]['xyz'] if slot else s['xyz']);result=solve(s['xyz'],s['direction'],cmd,{slot:points})
                clues.append(dict(time_ms=g['time_ms'],index=k,command_count=slot,gap_candidates=g['possible_missing_xyz'],fresh_living_matches=g['fresh_living_matches'],fresh_ghost_matches=g['fresh_ghost_matches'],baseline_xyz=pred,baseline_xyz_matches=pred in {tuple(q) for q in g['possible_missing_xyz']},hypothesis=result))
        cases.append(dict(kind=r['kind'],start=s,end=e,command_indices=ids,baseline=base,baseline_prior_xyz=r['predicted_end'],remote_witnesses=rows,remote_variants=variants,wall_gap_clues=clues))
    return cases

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for a in ('bootstrap','original_feed','v85','v78','out'):p.add_argument(a,type=Path)
    a=p.parse_args();load=lambda p:json.loads(p.read_bytes());boot=load(a.bootstrap);feed=load(a.original_feed)
    if hashlib.sha256(a.bootstrap.read_bytes()).hexdigest()!=feed['bootstrap_sha256']:raise ValueError('bootstrap mismatch')
    for folder in (a.v85,a.v78):
        if load(folder/'report.json')['recording_sha256']!=boot['recording_sha256']:raise ValueError('recording mismatch')
    jumps=extract(boot,feed);cases=audit(load(a.v85/'position_timeline.json'),load(a.v85/'mismatches.json'),jumps,load(a.v78/'wall_gap_candidates.json'))
    summary=[]
    for c in cases:
        brief=lambda r:{k:v for k,v in r.items() if k not in ('positions','move_options','reachable_final_positions')}
        summary.append(dict(kind=c['kind'],start_ms=c['start']['time_ms'],end_ms=c['end']['time_ms'],commands=len(c['command_indices']),baseline=brief(c['baseline']),baseline_prior_xyz=c['baseline_prior_xyz'],remote_serials=len({r['serial'] for r in c['remote_witnesses']}),remote_sources=sorted({tuple(r['source']) for r in c['remote_witnesses']}),remote_variants={k:brief(v) for k,v in c['remote_variants'].items()},wall_gap_clues=[{k:v for k,v in g.items() if k!='hypothesis'}|dict(hypothesis=brief(g['hypothesis'])) for g in c['wall_gap_clues']]))
    report=dict(recording_sha256=boot['recording_sha256'],original_feed_sha256=hashlib.sha256(a.original_feed.read_bytes()).hexdigest(),remote_jump_candidates=len(jumps),cases=summary,limitations=['Single-facet original normalized feed; remote last seen tile is not a teleport trigger coordinate. Offline witness pool may use later observations.','Radius 0 and 1 are alternative evidence hypotheses, not complete lists of valid departure tiles.','Wall gaps are optional occupancy clues, never evidence that a missing tile proves occupancy. XY solver does not establish elevation or collision.','All recorded timestamps and absolute positions remain unchanged; no native integration.'])
    a.out.mkdir(parents=True,exist_ok=True);write(a.out/'report.json',report);write(a.out/'remote_jump_candidates.json',jumps);write(a.out/'conditional_prefixes.json',cases)
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
