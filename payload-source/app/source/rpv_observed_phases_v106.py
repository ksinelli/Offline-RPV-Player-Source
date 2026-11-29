"""Sparse OBS-derived local-player render offsets; not a timing inference engine."""
import hashlib,json,math
from pathlib import Path
from collections import Counter
from bisect import bisect_right
from rpv_render_bridge_v94 import projection
ROOT=Path(__file__).resolve().parents[1]
A=ROOT/'analysis'
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p): return json.loads(p.read_text())
def compile_observations(manifest,clip,landmarks,geometry,phases,audit):
    actions=manifest['events']; by={e['index']:i for i,e in enumerate(actions)}; out=[]; rejected=[]
    events=clip['events']; assert all(e['index']==i for i,e in enumerate(events))
    def add(idx,samples,z,origin):
        e=actions[by[idx]]; pos=by[idx]; start,end=e['from_xyz'],e['endpoint_xyz']
        if e['action']!='step' or not start or not end: raise ValueError('not a step')
        if len(samples)<2: rejected.append(dict(index=idx,reason='single sample',source=origin));return
        if any(not 0<b-a<=55 for a,b in zip(samples,samples[1:])):raise ValueError('nonconsecutive observation samples')
        if not min(0,end[2]-start[2])<=z<=max(0,end[2]-start[2]):raise ValueError('invalid elevation')
        delta=events[idx]; local=[r for r in delta['mobiles_upsert'] if r['serial']==523245]
        if delta['packet_id']!=32 or len(local)!=1 or [local[0][k] for k in ('x','y','z')]!=end or local[0]['direction']&7!=e['direction'] or delta['time_ms']!=e['time_ms']:raise ValueError('clip endpoint mismatch')
        # Restrict to packet cursor with adjacent source/destination action. Never extend
        # beyond observed first/last video frames, even if the phase likely persisted.
        low=max(math.ceil(samples[0]),actions[pos-1]['time_ms']);high=min(math.floor(samples[-1]),actions[pos+1]['time_ms']-1 if pos+1<len(actions) else clip['end_ms'])
        if low>=high:rejected.append(dict(index=idx,reason='no supported adjacent-clock interval',source=origin));return
        if any(r['index']==idx for r in out):rejected.append(dict(index=idx,reason='duplicate evidence',source=origin));return
        if actions[pos-1]['endpoint_xyz']!=start:rejected.append(dict(index=idx,reason='source not previous known endpoint',source=origin));return
        out.append(dict(index=idx,start_ms=low,end_ms=high,observed_first_ms=samples[0],observed_last_ms=samples[-1],samples=len(samples),source=origin,previous_index=actions[pos-1]['index'],next_index=actions[pos+1]['index'] if pos+1<len(actions) else len(events),direction=e['direction'],from_xyz=start,to_xyz=end,z_offset=z))
    # v89: unique exact midpoint, not already explained by a full tile within tolerance.
    group={}
    for r in landmarks['rows']:
        c=r.get('midpoint_candidates',[])
        if len(c)==1 and c[0]['error']==0 and r.get('tolerance_error',0)>4:group.setdefault(c[0]['event_index'],[]).append(r['estimated_rpv_ms'])
    for idx,s in group.items():
        e=actions[by[idx]]
        if e['from_xyz'][2]==e['endpoint_xyz'][2]:add(idx,s,0,'v89 landmark midpoint')
    # v91 isolated unique pair, using actual aligned intermediate video samples (not
    # the completion frame and not a fabricated universal phase duration).
    for p in audit['pairs']:
        w=next(x for x in phases['windows'] if x['start']==p['window']); g=next(x for x in geometry['windows'] if x['start']==p['window'])
        c=[x for x in g['candidate_pairs'] if len(x['candidates'])==1 and x['candidates'][0]['event_index']==p['event_index']]
        if len(c)!=1:raise ValueError('ambiguous v91 pair')
        c=c[0]; rows=w['rows'][c['first_row']:c['second_row']]
        if not rows or any(x['rpv_ms'] is None for x in rows):raise ValueError('unaligned phase')
        add(p['event_index'],[x['rpv_ms'] for x in rows],p['z_split'][0],'v90 isolated pair, v91 audit')
    out.sort(key=lambda r:r['start_ms'])
    if any(a['end_ms']>=b['start_ms'] for a,b in zip(out,out[1:])):raise ValueError('overlapping windows')
    return out,rejected

def sample(rows,t,applied,xyz,face):
    i=bisect_right([r['start_ms'] for r in rows],t)-1
    if i<0:return (0,0,0)
    r=rows[i]
    if t>r['end_ms'] or not r['previous_index']<=applied<r['next_index'] or face!=r['direction']:return (0,0,0)
    a,b=r['from_xyz'],r['to_xyz']; anchor=a if applied<r['index'] else b
    if list(xyz)!=anchor:return (0,0,0)
    x,y,_=projection(a,b); dx,dy,dz=projection(a,anchor)
    return (x//2-dx,y//2-dy,4*r['z_offset']-dz)

def build():
    paths=[A/'movement_reconstruction_v87/movement_intents.json',A/'movement_reconstruction_v105/clip_corpses.json',A/'movement_reconstruction_v89/landmark_report.json',A/'movement_reconstruction_v90/geometry_report.json',A/'movement_reconstruction_v90/phase_report.json',A/'movement_reconstruction_v91/timing_audit.json']
    objects=list(map(read,paths)); rows,rejected=compile_observations(*objects)
    dest=A/'movement_reconstruction_v106';dest.mkdir(exist_ok=True)
    track=dict(schema='offline-rpv-observed-midpoints/1',provenance='sparse_video_observations_estimated_clock_not_historical_schedule',clip_sha256=digest(paths[1]),recording_sha256=objects[0]['recording_sha256'],duration_ms=objects[1]['end_ms'],rows=rows)
    (dest/'observed_midpoints.json').write_text(json.dumps(track,indent=2)+'\n')
    report=dict(windows=len(rows),samples=sum(r['samples'] for r in rows),coverage_ms=sum(r['end_ms']-r['start_ms']+1 for r in rows),elevation_windows=sum(r['from_xyz'][2]!=r['to_xyz'][2] for r in rows),rejected=rejected,source_sha256={str(p.relative_to(ROOT)):digest(p) for p in paths},track_sha256=digest(dest/'observed_midpoints.json'))
    (dest/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
if __name__=='__main__':build()
