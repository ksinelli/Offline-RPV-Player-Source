"""Absolute synchronization audit. Relocation evidence never changes packet slots.
Recheck v125 cut assignments under v126 acknowledged turn-first semantics.
"""
import argparse, bisect, collections, json
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_movement_reconstruction_v71 import write, digest
from rpv_native_effects_v102 import decode
from rpv_command_coverage_v125 import cut_options
from rpv_relocation_prefix_v123 import life


def stationary_pairs(effects):
    groups=collections.defaultdict(list)
    for e in effects:
        q=tuple(e['source_'+k] for k in 'xyz')
        if (e['kind']==2 and e['graphic']==0x3728 and e['source_serial']==e['target_serial']==0
            and q==tuple(e['target_'+k] for k in 'xyz')):
            groups[e['time_ms']].append((e['index'],q))
    return [(t,sorted(v)) for t,v in sorted(groups.items()) if len(v)==2 and v[0][1]!=v[1][1]]


def pair_for_gap(start,end,pairs,local_events,*,lag=40):
    """Two distinct stationary effects; exact XYZ at both ends. No intervening
    direction command or contradictory local position before the effects.
    Neither effect has a player serial: corroboration, not proof of ownership.
    """
    if tuple(start['xyz'])==tuple(end['xyz']):return []
    want={tuple(start['xyz']),tuple(end['xyz'])}; found=[]
    for t,p in pairs:
        if not 0<=t-end['time_ms']<=lag or p[0][0]<=end['index'] or {q for _,q in p}!=want:continue
        if any(end['index']<a['index']<=p[-1][0] and (a['source']=='ack_prediction' or tuple(a['xyz'])!=tuple(end['xyz'])) for a in local_events):continue
        found.append(dict(time_ms=t,effect_indices=[i for i,_ in p]))
    return found if len(found)==1 else []


def respawn_witness(row,rows,timeline):
    """Known recurring destination, ghost on both sides, living update at the
    exact destination within 40 ms, no intervening direction command.
    Prior candidate labels are evidence, not ground truth.
    """
    s,e=row['start'],row['end']
    if life(s['body'])!='ghost' or life(e['body'])!='ghost':return None
    if max(abs(a-b) for a,b in zip(s['xyz'][:2],e['xyz'][:2]))<5:return None
    witnesses=[r['end']['index'] for r in rows if r['kind']=='ctf_respawn_return' and r['end']['xyz']==e['xyz']]
    if len(witnesses)<2:return None
    for a in timeline:
        if a['index']<=e['index']:continue
        if a['time_ms']-e['time_ms']>40 or a['source']=='ack_prediction' or a['xyz']!=e['xyz']:break
        if life(a['body'])=='living':return dict(prior_return_indices=witnesses,living_anchor_index=a['index'],living_delay_ms=a['time_ms']-e['time_ms'])
    return None


def strict_endpoint(a,b,commands):
    x,y=a['xyz'][:2];f=a['direction']&7
    for c in commands:
        d=c['direction']&7
        if d==f:
            dx,dy=DIRECTIONS[d];x+=dx;y+=dy
        f=d
    return (x,y)==tuple(b['xyz'][:2])


def strict_cuts(anchors,commands,lag,*,causal=False,pin_outer=True):
    if not anchors or lag<0:raise ValueError('invalid anchor input')
    if any(y['index']<=x['index'] or y['time_ms']<x['time_ms'] for seq in (anchors,commands) for x,y in zip(seq,seq[1:])):raise ValueError('unordered input')
    ids=[c['index'] for c in commands]; options=[]
    for i,a in enumerate(anchors):
        q=cut_options(a,commands,0 if pin_outer and i in (0,len(anchors)-1) else lag)
        if causal:q=[k for k in q if k<=bisect.bisect_left(ids,a['index'])]
        options.append(q)
    state={j:1 for j in options[0]}
    for a,b,opts in zip(anchors,anchors[1:],options[1:]):
        new=collections.Counter()
        for k in opts:
            for j,n in state.items():
                if j<=k and strict_endpoint(a,b,commands[j:k]):new[k]+=n
        state=new
        if not state:break
    return sum(state.values())


def audit(rows,timeline,effects):
    pairs=stationary_pairs(effects); cases=[]; reclassified=set()
    for r in rows:
        if r['commands'] or r['relocation_candidate'] or r['strict_matches_absolute_xy']:continue
        s,e=r['start'],r['end'];p=pair_for_gap(s,e,pairs,timeline);resp=respawn_witness(r,rows,timeline)
        label='paired_stationary_effect_candidate' if p else 'stationary_respawn_candidate' if resp else 'unresolved_absolute_discontinuity'
        if p or resp:reclassified.add(e['index'])
        cases.append(dict(start=s,end=e,classification=label,paired_effects=p,respawn_witness=resp))
    anchors=[q for q in timeline if q['source']!='ack_prediction']; cmds=[q for q in timeline if q['source']=='ack_prediction']; ids=[a['index'] for a in anchors]; tests=[]
    for r in rows:
        if not r['commands'] or r['relocation_candidate'] or r['strict_matches_absolute_xy']:continue
        i=ids.index(r['start']['index']);j=i+1;lo=i;hi=j
        while lo>0 and anchors[lo-1]['xyz']==anchors[i]['xyz']:lo-=1
        while hi+1<len(anchors) and anchors[hi+1]['xyz']==anchors[j]['xyz']:hi+=1
        lo=max(0,lo-1);hi=min(len(anchors)-1,hi+1)
        cc=[q for q in cmds if anchors[lo]['time_ms']-1000<=q['time_ms']<=anchors[hi]['time_ms']+1000]
        results=[]
        for lag in (0,250,500,1000):
            results.append(dict(lag_ms=lag,isolated_symmetric=strict_cuts(anchors[i:j+1],cc,lag,pin_outer=False),joint_symmetric=strict_cuts(anchors[lo:hi+1],cc,lag),joint_causal=strict_cuts(anchors[lo:hi+1],cc,lag,causal=True)))
        tests.append(dict(start=r['start'],end=r['end'],joint_anchor_indices=ids[lo:hi+1],results=results))
    continuous=[r for r in rows if not r['relocation_candidate'] and r['end']['index'] not in reclassified]
    return dict(anchor_intervals=len(rows),stationary_cases=cases,strict_cut_cases=tests,additional_relocation_candidates=len(reclassified),continuous_or_unresolved_intervals=len(continuous),strict_xy_matches=sum(r['strict_matches_absolute_xy'] for r in continuous),unresolved_xy_intervals=sum(not r['strict_matches_absolute_xy'] for r in continuous),stationary_effect_pairs=len(pairs))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('analysis','output'):p.add_argument(n,type=Path)
    a=p.parse_args(); base=a.analysis
    load=lambda n:json.loads((base/n).read_text())
    m=load('movement_reconstruction_v126/report.json');e=load('movement_reconstruction_v102/report.json');boot=load('classicuo_full_v66/bootstrap.json')
    if len({m['recording_sha256'],e['recording_sha256'],boot['recording_sha256']})!=1:raise ValueError('recording mismatch')
    rows=load('movement_reconstruction_v126/intervals.json');t=load('movement_reconstruction_v85/position_timeline.json');fx=load('movement_reconstruction_v102/effect_events.json');feed=load('classicuo_full_v66/clip.json')['events']
    if len(fx)!=e['effects'] or len(feed)!=e['packets']:raise ValueError('incomplete inputs')
    for f in fx:
        raw=bytes.fromhex(f['raw_hex']);q=feed[f['index']]
        if (q['index'],q['time_ms'],q['packet_id'])!=(f['index'],f['time_ms'],raw[0]) or decode(raw)!={k:v for k,v in f.items() if k not in ('index','time_ms')}:raise ValueError('effect binding mismatch')
    report=audit(rows,t,fx);report['recording_sha256']=m['recording_sha256'];report['limitations']=['Raw-derived archived effect manifest, not fresh RPV decode.','Effect pairs are anonymous and can coincide; exact endpoint support is corroboration only.','Prior respawn candidates and living body transitions support a relocation hypothesis, not a known teleport trigger.','Cut counts are conditional timing hypotheses; no native scheduling or timestamp changes. Joint failure may include independent relocation gaps.','All recorded positions unchanged; no native playback changes.']
    a.output.mkdir(parents=True,exist_ok=True);write(a.output/'report.json',report);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
