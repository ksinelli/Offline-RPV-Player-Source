"""Movement semantics and attached-effect anchors, diagnostic only.
Remote consecutive position packets describe observed states, not individual acknowledgments.
Attached effects are corroborating coordinates, never authoritative positions.
"""
import argparse, bisect, collections, json
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_inspector import inspect, parse_events
from rpv_portable_movement_v129 import extract
from rpv_portable_evidence_v132 import audit as portable_audit
from rpv_parallel_elevation_v121 import LIVING
from rpv_movement_reconstruction_v71 import position
from rpv_shadow_timeline_v128 import strict_path


def facing_sensitivity(start, cmds, end):
    return [dict(facing=f, endpoint=list(q), residual=[end['xyz'][0]-q[0],end['xyz'][1]-q[1]])
            for f in range(8) for path,_ in [strict_path(dict(start,direction=f),cmds)]
            for q in [path[-1][0] if path else start['xyz'][:2]]]


def remote_transitions(packets, player, max_gap=750):
    """Input (index, time, opcode, serial, xyz, direction, body); delete resets continuity.
    Only two consecutive 0x77 observations, living body unchanged, positive time gap,
    stationary or adjacent XY and |dz|<=5. Counts stratified by recorded run bit.
    """
    last={}; counts=collections.Counter(); excluded=collections.Counter()
    for i,t,op,s,q,d,body in packets:
        if s==player:continue
        if op==0x1d:last.pop(s,None);continue
        old=last.get(s);last[s]=(t,op,q,d,body)
        if op!=0x77 or old is None or old[1]!=0x77:continue
        ot,_,oq,od,ob=old
        if body not in LIVING or ob!=body:excluded['body']+=1;continue
        if not 0<t-ot<=max_gap:excluded['time']+=1;continue
        delta=tuple(a-b for a,b in zip(q,oq))
        if abs(delta[2])>5 or (delta[:2]!=(0,0) and delta[:2] not in DIRECTIONS):excluded['displacement']+=1;continue
        motion='hold' if delta[:2]==(0,0) else 'step_facing' if delta[:2]==DIRECTIONS[d&7] else 'step_other'
        counts[('changed' if d&7!=od&7 else 'same',motion,'run' if d&128 else 'walk')]+=1
    return dict(counts={'/'.join(k):v for k,v in sorted(counts.items())},excluded=dict(excluded))


def local_effects(effects,player):
    return [dict(index=f['index'],time_ms=f['time_ms'],xyz=[f['source_x'],f['source_y'],f['source_z']],graphic=f['graphic'])
            for f in effects if f['kind']==3 and f['source_serial']==player and f['target_serial']==0 and
            (f['source_x'],f['source_y'],f['source_z'])==(f['target_x'],f['target_y'],f['target_z'])]


def anchor_segments(start,commands,end,effects):
    """Partition by packet order, retain every command once. Hypothetical effect XY anchors
    inherit the preceding command's facing; matched segment does not establish truth.
    """
    if not start['index']<end['index']:raise ValueError('invalid interval')
    entries=[(r['index'],'command',r) for r in commands]+[(r['index'],'effect',r) for r in effects]+[(end['index'],'absolute',end)]
    entries.sort(key=lambda a:a[0]);ids=[x[0] for x in entries]
    if len(set(ids))!=len(ids) or ids[0]<=start['index'] or ids[-1]!=end['index']:raise ValueError('invalid packet coverage')
    a=dict(start,kind='absolute'); facing=a['direction']; pending=[];out=[]
    for i,k,r in entries:
        if k=='command':pending.append(r);facing=r['direction'];continue
        b=dict(r,kind=k,direction=facing if k=='effect' else r['direction'])
        path,f=strict_path(a,pending);q=path[-1][0] if path else a['xyz'][:2]
        residual=[b['xyz'][j]-q[j] for j in range(2)];match=residual==[0,0] and f==b['direction']&7
        out.append(dict(start=a,end=b,commands=len(pending),command_indices=[c['index'] for c in pending],residual=residual,xy_and_facing_match=match,
                        conditional_positions=[dict(index=c['index'],time_ms=c['time_ms'],xy=list(q),action=action) for c,(q,action) in zip(pending,path)] if match else []))
        a=b;facing=b['direction'];pending=[]
    return out


def audit(path):
    info=inspect(path); local,_,fx,_,n,player=extract(info); result,_=portable_audit(path)
    packets=[]
    for i,e in enumerate(parse_events(info)['events']):
        off=e['raw_offset'];b=info['raw'][off:off+e['packet_size']];op=b[0]
        if op==0x1d:packets.append((i,e['time_ms'],op,int.from_bytes(b[1:5],'big'),None,None,None))
        elif op in (0x20,0x77,0x78):
            s,q,d,body=position(b);packets.append((i,e['time_ms'],op,s,q,d,body))
    first=next(j for j,r in enumerate(local[1:],1) if r['source']=='absolute_packet')
    effects=local_effects(fx,player); rows=result['rows'];by={r['index']:j for j,r in enumerate(rows)}
    skip={c['end_index'] for c in result['relocation_cases'] if c['classification']!='unresolved'}|{c['end_index'] for c in result['recall_cases'] if c['classification']=='recall_supported_relocation_candidate'}
    calibration=[];cases=[]
    for iv in result['intervals']:
        if iv['end_index'] is None or not iv['endpoint_facing_matches']:continue
        a,b=by[iv['start_index']],by[iv['end_index']];s,e=rows[a],rows[b];cmd=rows[a+1:b]
        selected=[f for f in effects if s['index']<f['index']<e['index']]
        if not selected:continue
        if iv['status']=='strict_endpoint_match':
            xy=[s['recorded_xyz'][:2]]+[r['strict_diagnostic_xy'] for r in cmd];idx=[r['index'] for r in cmd]
            for f in selected:
                q=xy[bisect.bisect_left(idx,f['index'])];calibration.append(dict(effect=f,strict_xy=q,match=f['xyz'][:2]==list(q)))
        elif iv['status']=='unresolved' and e['index'] not in skip and s['body'] in LIVING and e['body'] in LIVING:
            start=dict(index=s['index'],time_ms=s['time_ms'],xyz=s['recorded_xyz'],direction=s['direction']);end=dict(index=e['index'],time_ms=e['time_ms'],xyz=e['recorded_xyz'],direction=e['direction'])
            cases.append(dict(start_ms=s['time_ms'],end_ms=e['time_ms'],segments=anchor_segments(start,cmd,end,selected)))
    return dict(recording=Path(path).name,packet_events=n,initial_facing=local[0]['direction'],first_command=local[1],first_absolute=local[first],first_interval_facing_sensitivity=facing_sensitivity(local[0],local[1:first],local[first]),remote_windows={str(w):remote_transitions(packets,player,w) for w in (100,250,750)},effect_calibration=calibration,unresolved_cases=cases,
                limitations=['Remote snapshots are not individual server acknowledgments. No inference of missing moves from sample counts.','Effect anchors are conditional; no coordinate corrections promoted to playback.','Endpoint-compatible intervals are a selected calibration set, not independent truth.'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);p.add_argument('recordings',nargs='+',type=Path);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);r=[audit(x) for x in a.recordings];(a.output/'report.json').write_text(json.dumps(r,indent=2)+'\n')
    for v in r:
        seg=[s for c in v['unresolved_cases'] for s in c['segments']]; print(v['recording'],v['remote_windows'],len(v['effect_calibration']),sum(c['match'] for c in v['effect_calibration']),len(seg),sum(s['xy_and_facing_match'] for s in seg),sum(len(s['conditional_positions']) for s in seg))
