"""Raw RPV v4 -> portable conditional movement audit, no per-recording sidecars.
Not a native replacement feed. Unknown Z remains unknown; no invented steps.
"""
import argparse, collections, hashlib, json
from pathlib import Path
from rpv_inspector import inspect, parse_events
from offline_rpv import read_snapshot
from rpv_movement_reconstruction_v71 import position, write
from rpv_shadow_timeline_v128 import strict_path
from rpv_parallel_elevation_v121 import Edge, Witnesses, LIVING
from rpv_native_effects_v102 import decode, OPCODES
from rpv_sync_boundaries_v127 import stationary_pairs, pair_for_gap


def extract(info):
    if info['format_version'] != 4 or not info['md5_valid']:
        raise ValueError('Requires checksum-valid RPV storage v4')
    stream = parse_events(info)
    if not stream['complete'] or stream['error']:
        raise ValueError('Unsupported or incomplete packet stream: '+str(stream['error']))
    if stream['events'] and stream['events'][-1]['time_ms'] > info['duration_ms']:
        raise ValueError('Packet after declared duration')
    player, mobiles, _ = read_snapshot(info['world']); m=mobiles[player]
    local=[dict(index=-1,time_ms=0,source='bootstrap',direction=m.direction,body=m.body,xyz=[m.x,m.y,m.z])]
    last={s:((m.x,m.y,m.z),0,m.body) for s,m in mobiles.items() if s!=player}
    edges=[]; effects=[]; census=collections.Counter()
    for i,e in enumerate(stream['events']):
        o=e['raw_offset']; b=info['raw'][o:o+e['packet_size']]; t=e['time_ms']; op=b[0]; census[f'0x{op:02x}']+=1
        # This is intentionally a single-facet, single-player, legacy 0x97 model.
        if op in (0x02,0x21,0x22,0x1b,0x76) or (op==0xbf and b[3:5]==b'\x00\x08'):
            raise ValueError(f'Unsupported movement/session/facet packet 0x{op:02x} at {i}')
        if op==0x1d:
            s=int.from_bytes(b[1:5],'big')
            if s==player: raise ValueError('Player removed; session boundary unsupported')
            last.pop(s,None)
        if op==0x97:
            if len(b)!=2 or b[1]&0x78: raise ValueError('Unsupported direction byte')
            local.append(dict(index=i,time_ms=t,source='ack_prediction',direction=b[1]))
        elif op in (0x20,0x77,0x78):
            a=position(b)
            if a is None: raise ValueError('Malformed movement packet')
            s,q,d,body=a
            if s==player:
                local.append(dict(index=i,time_ms=t,source='absolute_packet',direction=d,body=body,xyz=list(q),kind=f'0x{op:02x}'))
            else:
                prev=last.get(s);last[s]=(q,t,body)
                if op==0x77 and prev and prev[2] in LIVING and body in LIVING and 0<=t-prev[1]<=750 and max(abs(q[k]-prev[0][k]) for k in (0,1))==1 and abs(q[2]-prev[0][2])<=5:
                    edges.append(Edge(i,t,s,prev[0],q))
        elif op in OPCODES: effects.append(dict(index=i,time_ms=t,**decode(b)))
    return local,edges,effects,dict(census),len(stream['events']),player


def elevation(w,src,dst):
    """Require unambiguous local witness surface, or v121 parallel evidence.
    No assumed flat Z when a step has no witness. Not a collision map."""
    if src is None:return None,'unknown',None
    p=w.propose(src,dst)
    if p:return p['z'],'parallel_lane_candidate',p
    source_levels={z for z,_ in w.tiles.get(src[:2],())}
    target_levels={z for z,_ in w.tiles.get(dst,())}
    exact=[(z,e) for a,z,e in w.edges.get((src[:2],dst),()) if a==src[2]]
    zs={z for z,_ in exact}
    if source_levels!={src[2]} or len(zs)!=1 or target_levels!=zs:return None,'unknown',None
    z=next(iter(zs))
    return z,'observed_edge_candidate',{'witness_indices':sorted({e.index for _,e in exact})}


def reconstruct(local,edges,effects):
    if not local or local[0]['source']!='bootstrap' or any(b['index']<=a['index'] or b['time_ms']<a['time_ms'] for a,b in zip(local,local[1:])):raise ValueError('Invalid local timeline')
    w=Witnesses(edges); pairs=stationary_pairs(effects); out=[]; intervals=[]; pending=[]; counts=collections.Counter(); start=local[0]
    def anchor(a):return dict(a,recorded_xyz=a['xyz'],candidate_xy=a['xyz'][:2],candidate_xyz=a['xyz'],z_provenance='recorded')
    out.append(anchor(start))
    def flush(end):
        path,facing=strict_path(start,pending); final=path[-1][0] if path else tuple(start['xyz'][:2]); match=end is not None and final==tuple(end['xyz'][:2]); face=end is not None and facing==end['direction']&7
        # Stationary teleport effect pair is evidence, not a proven ownership claim.
        paired=pair_for_gap(start,end,pairs,local) if end and not pending and not match else []
        status='unbracketed_tail' if end is None else 'strict_endpoint_match' if match else 'paired_stationary_effect_candidate' if paired else 'unresolved'
        intervals.append(dict(start_index=start['index'],end_index=end['index'] if end else None,commands=len(pending),status=status,strict_endpoint_xy=list(final),endpoint_xy_matches=match,endpoint_facing_matches=face,paired_effects=paired))
        counts[status]+=1; prev=tuple(start['xyz']); z_conflict=False; staged=[]
        for c,(xy,action) in zip(pending,path):
            z=None; zp='unknown'; evidence=None
            if match and start['body'] in LIVING and end['body'] in LIVING:
                if action=='turn' and prev is not None:z=prev[2];zp='turn_retains_candidate_z'
                elif action=='step':z,zp,evidence=elevation(w,prev,xy)
            candidate=[*xy,z] if z is not None else None
            prev=tuple(candidate) if candidate is not None else None
            staged.append(dict(c,recorded_xyz=None,candidate_xy=list(xy) if match else None,candidate_xyz=candidate,strict_diagnostic_xy=list(xy),action=action,z_provenance=zp,elevation_evidence=evidence,interval_end_index=end['index'] if end else None))
        # A contradictory final Z invalidates the interval's unbroken Z chain.
        if match and staged and prev is not None and prev[2]!=end['xyz'][2]:
            z_conflict=True
            for r in staged:r.update(candidate_xyz=None,z_provenance='endpoint_z_conflict',elevation_evidence=None)
            counts['z_conflict_intervals']+=1
        for r in staged:
            counts['commands']+=1;counts['candidate_xy_commands']+=r['candidate_xy'] is not None;counts['candidate_xyz_commands']+=r['candidate_xyz'] is not None;counts['parallel_candidates']+=r['z_provenance']=='parallel_lane_candidate'
        out.extend(staged)
        if end:out.append(anchor(end))
    for a in local[1:]:
        if a['source']=='ack_prediction':pending.append(a)
        elif a['source']=='absolute_packet':flush(a);start=a;pending=[]
        else:raise ValueError('Unknown local event')
    if pending:flush(None)
    return out,intervals,dict(counts)


def compare(rows,shadow):
    source=shadow['rows'];
    if len(rows)!=len(source):raise ValueError('comparison row count mismatch')
    counts=collections.Counter();differences=[]
    for a,b in zip(rows,source):
        if (a['index'],a['time_ms'],a['source'],a['direction'])!=(b['index'],b['time_ms'],b['source'],b['direction']):raise ValueError('raw event identity mismatch')
        if a['recorded_xyz']!=b['recorded_xyz']:raise ValueError('raw anchor mismatch')
        counts['local_rows_matched']+=1
        if a['recorded_xyz'] is not None:counts['absolute_and_bootstrap_matched']+=1;continue
        if a['strict_diagnostic_xy']!=b['strict_diagnostic_xy']:raise ValueError('strict XY calculation mismatch')
        counts['strict_diagnostic_xy_matched']+=1
        if a['candidate_xyz'] is not None:
            counts['portable_xyz_compared']+=1
            if a['candidate_xyz']==b['candidate_xyz']:counts['portable_xyz_equal']+=1
            else:differences.append(dict(index=a['index'],time_ms=a['time_ms'],portable=a['candidate_xyz'],shadow=b['candidate_xyz']))
    return dict(counts),differences


def audit(path,shadow=None):
    path=Path(path); sha=hashlib.sha256(path.read_bytes()).hexdigest();info=inspect(path)
    local,edges,effects,census,n,player=extract(info);rows,intervals,counts=reconstruct(local,edges,effects)
    result=dict(schema='offline-rpv-portable-movement/1',recording_sha256=sha,rows=rows,intervals=intervals)
    report=dict(recording_sha256=sha,format_version=info['format_version'],duration_ms=info['duration_ms'],packets=n,packet_counts=census,local_rows=len(local),absolute_and_bootstrap=sum(r['source']!='ack_prediction' for r in local),remote_edges=len(edges),effect_pairs=len(stationary_pairs(effects)),counts=counts,limits=['RPV v4 and currently known legacy packet lengths only.','Single session/facet; unsupported movement packet families refused.','Turn-first is a historical model, not proof of trajectory.','No recording-specific calibration, relocation-prefix promotion, collision ranking or legacy Z fallback. Unknown Z remains null.','Offline witnesses can come from later in the recording. No native playback changes.'])
    if shadow is not None:
        if shadow['recording_sha256']!=sha:raise ValueError('comparison recording mismatch')
        report['comparison'],report['xyz_differences']=compare(rows,shadow)
    return result,report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('output',type=Path);p.add_argument('--compare-shadow',type=Path);a=p.parse_args()
    result,report=audit(a.rpv,json.loads(a.compare_shadow.read_text()) if a.compare_shadow else None)
    a.output.mkdir(parents=True,exist_ok=True);write(a.output/'portable_timeline.json',result);write(a.output/'report.json',report);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
