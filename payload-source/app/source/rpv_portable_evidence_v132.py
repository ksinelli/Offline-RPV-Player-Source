"""Conservative Recall evidence and two-anchor elevation candidates. No native changes."""
import argparse, collections, json
from pathlib import Path
from rpv_inspector import inspect, parse_events
from rpv_portable_movement_v129 import extract
from rpv_portable_relocations_v131 import audit as relocation_audit
from rpv_cross_recording_v130 import ConservativeWitnesses
from rpv_parallel_elevation_v121 import LIVING
from rpv_status_text_v108 import decode
from rpv_movement_reconstruction_v71 import write

PROFILES={'generic': {'recall':'possible','jewelry':'unknown'},
          'defiance_ctf': {'recall':'prohibited','jewelry':'prohibited'}}

def recall_messages(info,player):
    found=[]
    for i,e in enumerate(parse_events(info)['events']):
        o=e['raw_offset'];b=info['raw'][o:o+e['packet_size']]
        if b[0] not in (0x1c,0xae):continue
        _,d=decode(b)
        if d['serial']==player and d['type']==10 and d.get('text','').strip().casefold() in ('kal ort por [recall]','[recall]','kal ort por'):
            found.append(dict(index=i,time_ms=e['time_ms'],serial=player,text=d['text']))
    return found

def recall_evidence(result,messages,profile):
    """Stationary long jump after unique local spell speech, no attribution by distance alone.
    Profile only excludes cause hypotheses, never suppresses observed evidence.
    """
    rules=PROFILES[profile]; anchors={r['index']:r for r in result['rows'] if r['source']!='ack_prediction'};out=[]
    for c in result['relocation_cases']:
        if c['classification']!='unresolved' or c['commands'] or c['residual_xy']<20:continue
        s,e=anchors[c['start_index']],anchors[c['end_index']]
        if s['body'] not in LIVING or e['body'] not in LIVING:continue
        matches=[m for m in messages if s['index']<m['index']<e['index'] and s['time_ms']<=m['time_ms']<=e['time_ms'] and e['time_ms']-m['time_ms']<=3000]
        if len(matches)!=1:continue
        out.append(dict(start_index=s['index'],end_index=e['index'],start_ms=s['time_ms'],end_ms=e['time_ms'],message=matches[0],delay_ms=e['time_ms']-matches[0]['time_ms'],classification='profile_conflict' if rules['recall']=='prohibited' else 'recall_supported_relocation_candidate'))
    return out

def exact(w,src,dst):
    source={z for z,_ in w.tiles.get(src[:2],())}; target={z for z,_ in w.tiles.get(dst,())}
    support=[(z,e) for a,z,e in w.edges.get((src[:2],dst),()) if a==src[2]]; zs={z for z,_ in support}
    if source!={src[2]} or len(zs)!=1 or target!=zs:return None
    return dict(z=next(iter(zs)),kind='exact_observed_edge',witness_indices=sorted({e.index for _,e in support}))

def forward_step(w,src,dst):
    a=exact(w,src,dst); b=w.propose(src,dst)
    if a and b and a['z']!=b['z']:return None
    if a:return a
    if b:return dict(b,kind='conservative_parallel_lane')
    return None

def elevation_chain(start,commands,end,w):
    """Both endpoints conditional on strict XY model. No bridging an unsupported edge.
    A turn keeps Z. Reverse traversal uses only unambiguous witnessed edges.
    If chains disagree anywhere, withhold the entire interval's new Z candidates.
    """
    if start['body'] not in LIVING or end['body'] not in LIVING:return {},False
    xy=[tuple(start['recorded_xyz'][:2])]+[tuple(r['candidate_xy']) for r in commands]
    if xy[-1]!=tuple(end['recorded_xyz'][:2]):raise ValueError('Endpoint XY mismatch')
    f={0:(start['recorded_xyz'][2],dict(kind='start_anchor',anchor_index=start['index']))}
    b={len(commands):(end['recorded_xyz'][2],dict(kind='end_anchor',anchor_index=end['index']))}
    for j,r in enumerate(commands,1):
        z=f[j-1][0]; ev=dict(z=z,kind='turn') if r['action']=='turn' else forward_step(w,(*xy[j-1],z),xy[j])
        if not ev:break
        f[j]=(ev['z'],ev)
    for j in range(len(commands),0,-1):
        z=b[j][0]; ev=dict(z=z,kind='turn') if commands[j-1]['action']=='turn' else exact(w,(*xy[j],z),xy[j-1])
        if not ev:break
        b[j-1]=(ev['z'],ev)
    if any(f[j][0]!=b[j][0] for j in f.keys()&b.keys()):return {},True
    out={}
    for j,r in enumerate(commands,1):
        if j not in f and j not in b:continue
        z=(f.get(j) or b[j])[0]
        out[r['index']]=dict(xyz=[*xy[j],z],support='both' if j in f and j in b else 'forward' if j in f else 'backward',forward_evidence=f[j][1] if j in f else None,backward_evidence=b[j][1] if j in b else None)
    return out,False

def add_elevation(result,edges):
    w=ConservativeWitnesses(edges);rows=result['rows'];by={r['index']:i for i,r in enumerate(rows)};counts=collections.Counter(); conflicts=[]; differences=[]
    for iv in result['intervals']:
        if iv['status']!='strict_endpoint_match' or not iv['commands']:continue
        a,b=by[iv['start_index']],by[iv['end_index']];cmds=rows[a+1:b]
        candidates,conflict=elevation_chain(rows[a],cmds,rows[b],w)
        if conflict:conflicts.append(iv['end_index'])
        for r in cmds:
            q=candidates.get(r['index']);r['two_anchor_elevation']=q
            old=r['candidate_xyz'];new=q['xyz'] if q else None
            counts['eligible_commands']+=1
            if old:counts['previous_xyz']+=1
            if new:counts['new_xyz']+=1;counts[q['support']]+=1
            if old and new and old!=new:differences.append(dict(index=r['index'],time_ms=r['time_ms'],old=old,new=new))
            elif old and not new:counts['withheld_previous']+=1
            elif new and not old:counts['added_xyz']+=1
    return dict(counts),conflicts,differences

def audit(path,profile='generic'):
    if profile not in PROFILES:raise ValueError('Unknown profile')
    result,report=relocation_audit(path);info=inspect(path);_,edges,_,_,_,player=extract(info)
    messages=recall_messages(info,player);recalls=recall_evidence(result,messages,profile);counts,conflicts,diffs=add_elevation(result,edges)
    result.update(schema='offline-rpv-portable-evidence/1',profile=profile,profile_rules=PROFILES[profile],recall_messages=messages,recall_cases=recalls)
    supported=sum(c['classification']=='recall_supported_relocation_candidate' for c in recalls)
    report.update(profile=profile,profile_rules=PROFILES[profile],recall_messages=messages,recall_cases=recalls,unresolved_after_recall=report['unresolved_intervals']-supported,two_anchor_elevation=counts,elevation_conflict_end_indices=conflicts,elevation_differences=diffs)
    return result,report

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);p.add_argument('recordings',nargs='+',type=Path);p.add_argument('--profile',action='append',choices=PROFILES);a=p.parse_args();profiles=a.profile or ['generic']*len(a.recordings)
    if len(profiles)!=len(a.recordings):p.error('Specify one profile per recording, or omit all profiles')
    a.output.mkdir(parents=True,exist_ok=True);reports=[]
    for i,(path,profile) in enumerate(zip(a.recordings,profiles),1):
        r,s=audit(path,profile);write(a.output/f'timeline_{i}.json',r);reports.append(s)
    write(a.output/'report.json',reports);print(json.dumps([{k:v for k,v in s.items() if k not in ('cases','elevation_differences')} for s in reports],indent=2))
if __name__=='__main__':main()
