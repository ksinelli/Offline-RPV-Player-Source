"""Audit direction-command coverage and globally consistent anchor cut hypotheses.
Do not reinterpret 0x97 as a sequence-numbered ACK; no playback modification.
"""
import argparse,bisect,collections,json
from functools import lru_cache
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_movement_reconstruction_v71 import write

MOVE={0x20,0x77,0x78,0x97}

def coverage(boot,clip,raw_audit,timeline,report):
    events=clip['events']; first=clip['initial_packet_index']; player=boot['world']['player_serial']
    if boot['recording_sha256']!=raw_audit['source_rpv_sha256'] or boot['recording_sha256']!=report['recording_sha256']:
        raise ValueError('recording identity mismatch')
    if first!=0 or raw_audit['packet_total']!=len(events):raise ValueError('full feed required')
    if any(e['index']!=i for i,e in enumerate(events)) or any(a['time_ms']>b['time_ms'] for a,b in zip(events,events[1:])):raise ValueError('event order')
    if not timeline or timeline[0]['source']!='bootstrap' or timeline[0]['index']!=first-1:raise ValueError('missing bootstrap')
    raw=raw_audit['rows']; mov=[e for e in events if e['packet_id'] in MOVE]
    if len(mov)!=len(raw):raise ValueError('movement census length')
    local=[]; counts=collections.Counter(); missing_snapshots=[]
    for e,r in zip(mov,raw):
        op=e['packet_id']; serial=int(r['serial'],16)
        if (e['time_ms'],op)!=(r['time_ms'],int(r['packet_id'],16)):raise ValueError('movement census order')
        if op==0x97:
            if serial!=player or e.get('forced_direction')!=r['direction_byte']:raise ValueError('forced direction mismatch')
        elif serial==player:
            m=[m for m in e['mobiles_upsert'] if m['serial']==player]
            if not m:missing_snapshots.append(e['index'])
            elif len(m)!=1 or [m[0][k] for k in 'xyz']!=r['xyz'] or m[0]['direction']!=r['direction_byte']:raise ValueError('absolute snapshot mismatch')
        if serial==player:local.append((e,r));counts[f'0x{op:02x}']+=1
    if len(local)!=len(timeline)-1:raise ValueError('local movement count')
    for (e,r),q in zip(local,timeline[1:]):
        op=e['packet_id']; direction=q.get('raw_direction',q['direction'])
        if (q['index'],q['time_ms'],direction)!=(e['index'],e['time_ms'],r['direction_byte']):raise ValueError('local timeline mismatch')
        if op==0x97:
            if q['source']!='ack_prediction' or q['direction']!=direction&7:raise ValueError('command classification')
        elif q['source']!='absolute_packet' or int(q['kind'],16)!=op or q['xyz']!=r['xyz']:raise ValueError('absolute anchor mismatch')
    census=collections.Counter(e['packet_id'] for e in events)
    return dict(events=len(events),movement_events=len(mov),local_counts=dict(counts),local_records_matched=len(local),normalized_missing_local_snapshots=missing_snapshots,request_ack_reject_counts={f'0x{k:02x}':census[k] for k in (0x02,0x21,0x22)},direction_byte_counts=dict(collections.Counter(str(r['direction_byte']) for e,r in local if e['packet_id']==0x97)))

def reachable(start,end,commands):
    """Optimistic one directional step or hold per command; no turn cost."""
    x,y=end[0]-start[0],end[1]-start[1]; n=len(commands)
    if max(abs(x),abs(y))>n:return False
    states={(0,0)}
    for i,c in enumerate(commands):
        dx,dy=DIRECTIONS[c['direction']&7]; rem=n-i-1
        states={q for a,b in states for q in ((a,b),(a+dx,b+dy)) if max(abs(q[0]-x),abs(q[1]-y))<=rem}
        if not states:return False
    return (x,y) in states

def cut_options(anchor,commands,lag):
    ids=[q['index'] for q in commands]; times=[q['time_ms'] for q in commands]
    nominal=bisect.bisect_left(ids,anchor['index'])
    if lag==0:return [nominal]
    return list(range(bisect.bisect_left(times,anchor['time_ms']-lag),bisect.bisect_right(times,anchor['time_ms']+lag)+1))

def solve_cuts(anchors,commands,lag,*,pin_outer=True):
    """Count feasible monotonic cut assignments, not movement trajectories.
    An individual command belongs to at most one interval. Exact XY anchors
    maintained, even duplicate position observations. Outer cuts optionally fixed.
    """
    if not anchors or lag<0:raise ValueError('invalid anchors/lag')
    for rows in (anchors,commands):
        if any(b['index']<=a['index'] or b['time_ms']<a['time_ms'] for a,b in zip(rows,rows[1:])):raise ValueError('unordered rows')
    options=[cut_options(a,commands,lag if not pin_outer or 0<i<len(anchors)-1 else 0) for i,a in enumerate(anchors)]
    layers=[{k:1 for k in options[0]}]; parents=[]
    for i,(a,b) in enumerate(zip(anchors,anchors[1:])):
        new={};back={}
        for k in options[i+1]:
            for j,count in layers[-1].items():
                if j<=k and reachable(a['xyz'],b['xyz'],commands[j:k]):
                    new[k]=new.get(k,0)+count;back.setdefault(k,[]).append(j)
        if not new:return dict(status='no_path',cut_assignments=0,failed_anchor_index=b['index'])
        layers.append(new);parents.append(back)
    viable=set(layers[-1]); n=sum(layers[-1].values()); cuts=[sorted(viable)]
    for back in reversed(parents):
        viable={j for k in viable for j in back[k]};cuts.append(sorted(viable))
    return dict(status='conditional',cut_assignments=n,viable_cuts=list(reversed(cuts)))

def cases(timeline,mismatches):
    anchors=[q for q in timeline if q['source']!='ack_prediction']; commands=[q for q in timeline if q['source']=='ack_prediction']; ids=[q['index'] for q in anchors]; out=[]
    for r in mismatches:
        if r['kind'] not in ('displacement_exceeds_command_count','unexplained_xy_disagreement'):continue
        i=ids.index(r['start']['index']);j=ids.index(r['end']['index'])
        if j!=i+1:raise ValueError('nonconsecutive mismatch anchors')
        # Include duplicate anchors and one distinct neighbor on each side.
        lo=i;hi=j
        while lo>0 and anchors[lo-1]['xyz']==anchors[i]['xyz']:lo-=1
        while hi+1<len(anchors) and anchors[hi+1]['xyz']==anchors[j]['xyz']:hi+=1
        lo=max(0,lo-1);hi=min(len(anchors)-1,hi+1)
        # Slice commands to window, including 1s margins. Cut counts are relative to this slice.
        cc=[q for q in commands if anchors[lo]['time_ms']-1000<=q['time_ms']<=anchors[hi]['time_ms']+1000]
        rows=[]
        for lag in (0,250,500,1000):
            rows.append(dict(lag_ms=lag,isolated=solve_cuts(anchors[i:j+1],cc,lag,pin_outer=False),joint=solve_cuts(anchors[lo:hi+1],cc,lag)))
        out.append(dict(start_ms=anchors[i]['time_ms'],end_ms=anchors[j]['time_ms'],kind=r['kind'],joint_anchor_indices=ids[lo:hi+1],command_indices=[q['index'] for q in cc],models=rows))
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('feed','v30','v85','output'):p.add_argument(name,type=Path)
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    load=lambda p:json.loads(p.read_text())
    timeline=load(a.v85/'position_timeline.json'); audit=coverage(load(a.feed/'bootstrap.json'),load(a.feed/'clip.json'),load(a.v30/'movement_cadence_v30.json'),timeline,load(a.v85/'report.json'))
    result=cases(timeline,load(a.v85/'mismatches.json'));report=dict(coverage=audit,cases=result,limitations=['Prior raw-derived census, not a fresh raw RPV decode.','0x97 does not expose request sequence or rejection status.','Symmetric cut shifts are optimistic timing hypotheses, not historical timestamp corrections.','No auxiliary effects, Z constraints, terrain, turn cost or relocation semantics in cut solver.','A feasible joint cut does not identify historical movement; an infeasible window may contain relocation.','No native playback changes.'])
    write(a.output/'report.json',report)
    print(json.dumps({'coverage':audit,'cases':[{ 'start_ms':r['start_ms'],'end_ms':r['end_ms'],'models':[(m['lag_ms'],m['isolated']['cut_assignments'],m['joint']['cut_assignments']) for m in r['models']]} for r in result]},indent=2))
if __name__=='__main__':main()
