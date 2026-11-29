"""Conservative shadow feed: acknowledged turn-first paths plus audited evidence.
No native consumer, no edits to packet time, no invented missing movement.
"""
import argparse, collections, hashlib, json
from pathlib import Path
from offline_rpv import DIRECTIONS
from rpv_collision_evidence_v124 import WallIndex
from rpv_movement_reconstruction_v71 import write
from rpv_command_coverage_v125 import coverage


def strict_path(start, commands):
    xy = tuple(start['xyz'][:2]); facing = start['direction'] & 7
    out = []
    for c in commands:
        d = c['direction'] & 7; dx, dy = DIRECTIONS[d]; step = d == facing
        xy = (xy[0]+dx*step, xy[1]+dy*step); facing = d
        out.append((xy, 'step' if step else 'turn'))
    return out, facing


def validate_alternative(start, end, commands, alt):
    """Recheck the conditional alternative; no same-facing holds allowed."""
    if len(alt['positions'])!=len(commands) or len(alt['move_options'])!=len(commands): raise ValueError('alternative length mismatch')
    xy=tuple(start['xyz'][:2]); f=start['direction']&7
    for c,qs,ms in zip(commands,alt['positions'],alt['move_options']):
        d=c['direction']&7
        if len(qs)!=1 or len(ms)!=1 or type(ms[0]) is not bool or (d==f and not ms[0]): raise ValueError('invalid alternative action')
        dx,dy=DIRECTIONS[d];xy=(xy[0]+dx*ms[0],xy[1]+dy*ms[0]);f=d
        if xy!=tuple(qs[0]):raise ValueError('alternative action position mismatch')
    if xy!=tuple(end['xyz'][:2]):raise ValueError('alternative endpoint mismatch')


def build(timeline, intervals, sync, elevation, prefixes, wall=None):
    if not timeline or timeline[0]['source'] != 'bootstrap': raise ValueError('bootstrap required')
    if any(b['index']<=a['index'] or b['time_ms']<a['time_ms'] for a,b in zip(timeline,timeline[1:])): raise ValueError('unordered timeline')
    by_end = {r['end']['index']:r for r in intervals}
    stationary = {r['end']['index']:r for r in sync['stationary_cases']}
    elev = {r['index']:r for r in elevation}; used=set()
    pref = {r['end']['index']:r for r in prefixes}
    if len(by_end)!=len(intervals) or len(elev)!=len(elevation): raise ValueError('duplicate evidence')
    out=[]; brackets=[]; pending=[]; start=timeline[0]; count=collections.Counter()
    bound=wall.calibrate() if wall else None
    def anchor(q):
        return dict(index=q['index'],time_ms=q['time_ms'],source=q['source'],direction=q['direction'],body=q['body'],recorded_xyz=q['xyz'],candidate_xyz=q['xyz'],xy_provenance='recorded',z_provenance='recorded')
    out.append(anchor(start))
    def flush(end):
        end_id=end['index'] if end else None
        row=by_end.get(end_id); st=stationary.get(end_id); p=pref.get(end_id)
        path,facing=strict_path(start,pending); final=path[-1][0] if path else tuple(start['xyz'][:2]); match=end is not None and final==tuple(end['xyz'][:2]); face_match=end is not None and facing==end['direction']&7
        if end and (not row or row['start']!=start or row['end']!=end or row['commands']!=len(pending) or row['strict_matches_absolute_xy']!=match or row['strict_matches_absolute_facing']!=face_match): raise ValueError('interval binding mismatch')
        new_reloc=st and st['classification'] in ('paired_stationary_effect_candidate','stationary_respawn_candidate')
        status='unbracketed_tail' if end is None else 'relocation_candidate' if row['relocation_candidate'] or new_reloc else 'strict_endpoint_match' if match else 'unresolved'
        # Keep weak auxiliary alternatives separate, never commit as strict.
        alt=None
        if status=='unresolved':
            vs=[row.get('variants',{}).get(f'turn_or_step_{lag}ms',{}) for lag in (250,500,1000)]
            if all(v.get('status')=='conditional' and v.get('path_count')==1 for v in vs) and all(v.get('positions')==vs[0]['positions'] and v.get('move_options')==vs[0]['move_options'] for v in vs):
                alt=vs[0];validate_alternative(start,end,pending,alt)
        b=dict(start_index=start['index'],end_index=end_id,status=status,commands=len(pending),strict_endpoint_xy=list(final),endpoint_xy_matches=match,endpoint_facing_matches=face_match,kind=(st['classification'] if st else row['kind'] if row else status),effect_compatible_lags_ms=[lag for lag in (0,250,500,1000) if row and row.get('variants',{}).get(f'strict_{lag}ms',{}).get('status')=='conditional'],alternative_unique_stable=bool(alt),stationary_evidence=st,remote_departure_witnesses=[],wall_gap_evidence=[])
        if p and pending:
            if p['command_indices']!=[c['index'] for c in pending]: raise ValueError('prefix binding mismatch')
            for w in p['remote_witnesses']:
                if max(abs(a-bb) for a,bb in zip(final,w['source'][:2]))<=1: b['remote_departure_witnesses'].append(w)
            for w in p['wall_gap_clues']:
                k=w['command_count']; q=list(path[k-1][0]) if k else start['xyz'][:2]
                if any(q==g[:2] for g in w['gap_candidates']): b['wall_gap_evidence'].append(dict(index=w['index'],time_ms=w['time_ms'],strict_xy=q,gap_candidates=w['gap_candidates']))
        for k,(c,(xy,action)) in enumerate(zip(pending,path)):
            if end is not None and c['end_anchor_index']!=end_id: raise ValueError('command bracket mismatch')
            candidate=None; zp='unresolved'; ev=None; i=c['index']; base=c['xyz']; xp=status
            # The inherited map/witness Z is only meaningful at its original XY.
            if status!='unresolved' and list(xy)==base[:2]:
                candidate=list(base); zp='inherited_v85_estimate'
                if i in elev:
                    e=elev[i]
                    if e['before']!=base or e['xyz'][:2]!=list(xy) or e['time_ms']!=c['time_ms']: raise ValueError('elevation binding mismatch')
                    candidate=list(e['xyz']);zp='parallel_lane_candidate';ev=e.get('evidence');used.add(i)
            elif status!='unresolved': xp='strict_xy_only'
            contacts=[]
            if wall and candidate and action=='step' and bound is not None:
                contacts=[w['serial'] for w in wall.recent(candidate,i,bound) if list(w['xyz'])==candidate]
            out.append(dict(index=i,time_ms=c['time_ms'],source=c['source'],direction=c['raw_direction'],body=start['body'],recorded_xyz=None,legacy_v85_xyz=base,candidate_xyz=candidate,strict_diagnostic_xy=list(xy),action=action,xy_provenance=xp,z_provenance=zp,elevation_evidence=ev,recent_wall_contacts=contacts,interval_end_index=end_id,alternative_diagnostic_xy=(alt['positions'][k][0] if alt else None)))
            count['commands']+=1;count['candidate_xyz_commands']+=candidate is not None;count['unresolved_commands']+=status=='unresolved';count['alternative_commands']+=alt is not None;count['recent_wall_contacts']+=bool(contacts)
        brackets.append(b);count[status]+=1
        if end: out.append(anchor(end))
    for q in timeline[1:]:
        if q['source']=='ack_prediction': pending.append(q)
        elif q['source']=='absolute_packet': flush(q); start=q;pending=[]
        else: raise ValueError('unknown source')
    if pending: flush(None)
    if len(by_end)!=sum(b['end_index'] is not None for b in brackets): raise ValueError('unused intervals')
    if len(out)!=len(timeline): raise ValueError('row loss')
    count['elevation_candidates_used']=len(used);count['elevation_candidates_unused']=len(elev)-len(used)
    return out,brackets,dict(count)


def compare(rows, corrections, terminal):
    by={r['index']:r for r in rows}; result=collections.Counter(); differences=[]
    for c in corrections:
        r=by[c['index']];result['v120_landmark_rows']+=1;result['v120_landmark_matches']+=r['candidate_xyz']==c['xyz']
    for t in terminal:
        r=by.get(t['index']);result['v120_terminal_rows']+=1
        if r is None:result['v120_terminal_unbound']+=1;continue
        if r['candidate_xyz'] is None:result['v120_terminal_abstentions']+=1;continue
        if r['candidate_xyz']==t['xyz']:result['v120_terminal_matches']+=1
        else:
            result['v120_terminal_differences']+=1;differences.append(dict(index=t['index'],time_ms=r['time_ms'],v120_xyz=t['xyz'],candidate_xyz=r['candidate_xyz']))
    return dict(result),differences


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('analysis',type=Path);p.add_argument('output',type=Path);a=p.parse_args(); root=a.analysis
    hashes={}
    def load(n):
        raw=(root/n).read_bytes();hashes[n]=hashlib.sha256(raw).hexdigest();return json.loads(raw)
    def v(n,f='report.json'):return load(f'movement_reconstruction_v{n}/{f}')
    boot=load('classicuo_full_v66/bootstrap.json');feed=load('classicuo_full_v66/clip.json');t=v(85,'position_timeline.json');m=v(85);r=v(126,'intervals.json');s=v(127);e=v(121);pfx=v(123,'conditional_prefixes.json');m120=v(120);terminal=v(120,'local_terminal_track.json');m123=v(123);m126=v(126);m124=v(124)
    if len({x['recording_sha256'] for x in (boot,m,s,e,terminal,m123,m126,m124)})!=1:raise ValueError('recording mismatch')
    if feed['bootstrap_sha256']!=hashes['classicuo_full_v66/bootstrap.json'] or e['original_feed_sha256']!=hashes['classicuo_full_v66/clip.json'] or m123['original_feed_sha256']!=e['original_feed_sha256'] or m124['feed_sha256']!=e['original_feed_sha256']:raise ValueError('feed mismatch')
    audit=coverage(boot,feed,load('movement_cadence_v30/movement_cadence_v30.json'),t,m)
    rows,brackets,counts=build(t,r,s,e['local_candidates'],pfx,WallIndex(boot,feed)); cmp,diff=compare(rows,m120['corrections'],terminal['rows'])
    out=dict(schema='offline-rpv-shadow-movement/1',recording_sha256=boot['recording_sha256'],input_sha256=hashes,rows=rows,intervals=brackets)
    report=dict(recording_sha256=boot['recording_sha256'],counts=counts,coverage=audit,comparison=cmp,terminal_differences=diff,anchor_rows=sum(x['recorded_xyz'] is not None for x in rows),limits=['Shadow feed only, no native consumer.','Inherited Z is not authoritative; parallel lane candidates are conditional.','Relocation prefixes and unbracketed tail lack continuous endpoint validation.','Unresolved rows deliberately have null candidate XYZ; alternatives are diagnostic only.','Terminal preview is partial, packet-index comparison only, not rendered-frame or timing parity.','Archived raw-derived census, not fresh RPV decode.','No independent recording validation.'])
    a.output.mkdir(parents=True,exist_ok=True);write(a.output/'shadow_timeline.json',out);write(a.output/'report.json',report);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
