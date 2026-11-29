"""Conditional human ghost apparel binding. No guessed sprite clocks or asset substitutions.
Native reference: ClassicUO ee79d7e MobileView.cs (equipment loop independent of body,
dead hair/beard exclusion). Not a claim about every historical client or race.
"""
from collections import Counter
from bisect import bisect_right
from rpv_phase_track_v93 import Track
from pathlib import Path
import argparse,json
from rpv_asset_pose_v96 import AssetPoseReader,snapshot_key
GHOSTS={402,403}; HAIR={11,16}; SHROUD=8270; ROBE=22; BACKPACK=21

def ghost_plan(candidate,body):
    if body not in GHOSTS:return {'status':'not_supported_ghost'}
    base=candidate['body'];layers=candidate['layers'];out=[];shroud=None;unsupported=False
    for layer in layers:
        n=layer['layer'];a=layer.get('asset',{});status=layer['status']
        if n in HAIR:reason='hidden_dead_hair'
        elif n==ROBE and layer['graphic']==SHROUD and status=='decoded' and a.get('frame_count',0)>0:
            reason='recorded_shroud';shroud=layer
        elif n==BACKPACK and status=='group_unavailable':reason='unavailable_backpack_group'
        else:reason='unresolved_layer';unsupported=True
        out.append(dict(layer=n,serial=layer['serial'],graphic=layer['graphic'],hue=layer['hue'],status=reason))
    if base['status']=='decoded':state='body_available_use_normal_renderer'
    elif base['status']!='group_unavailable':state='body_asset_unverified'
    elif shroud is None:state='no_recorded_decoded_shroud'
    elif unsupported or len({l['layer'] for l in layers})!=len(layers):state='unresolved_equipment'
    else:state='conditional_shroud_only'
    return dict(status=state,body=body,base_status=base['status'],layers=out,frame_count=shroud['asset']['frame_count'] if state=='conditional_shroud_only' else 0)

def bind_frame(row,candidate,frame,live_snapshot):
    """Explicit caller-supplied frame; no automatic motion/frame inference."""
    if snapshot_key(row)!=snapshot_key(live_snapshot):return None
    if tuple(sorted((l['layer'],l['serial'],l['graphic'],l['hue']) for l in candidate['layers']))!=snapshot_key(row)[2]:return None
    p=ghost_plan(candidate,row['body'])
    if p['status']!='conditional_shroud_only' or type(frame) is not int or not 0<=frame<p['frame_count']:return None
    return dict(body_frame=None,frame_count=p['frame_count'],layers=[dict(l,frame=frame if l['status']=='recorded_shroud' else None) for l in p['layers']],provenance='conditional_explicit_ghost_frame')

class GhostSpriteTrack:
    """Bounded, explicit phase spans for qualified body-less ghost steps.
    Does not render or infer time, and never overrides an unknown movement state.
    """
    def __init__(self,phase_data,catalog,spans,*,asset_sha256):
        self.track=Track(phase_data)
        if catalog['schema']!='offline-rpv-ghost-audit/1' or (catalog['recording_sha256'],catalog['manifest_sha256'],catalog['asset_identity']['sha256'])!=(phase_data['recording_sha256'],phase_data['manifest_sha256'],asset_sha256):raise ValueError('identity mismatch')
        self.configs={c['id']:c for c in catalog['configs']};self.events={r['index']:r for r in catalog['rows']};self.spans=tuple(spans);self.starts=tuple(s['start_ms'] for s in spans);last=0
        for s in spans:
            a,b,i,g,f=(s[k] for k in ('start_ms','end_ms','packet_index','group','frame'))
            if any(type(v) is not int for v in (a,b,i,g,f)) or not last<=a<b<=self.track.duration:raise ValueError('bad sprite interval')
            last=b;r=self.events.get(i);c=self.configs[r['configuration_id']] if r else None;p=c['candidates'].get(str(g)) if c else None
            if not r or r['action']!='step' or not p or p['status']!='conditional_shroud_only' or not 0<=f<p['frame_count']:raise ValueError('invalid ghost frame')
            start=bisect_right(self.track.times,a);end=bisect_right(self.track.times,b-1)
            for phase in (self.track.sample(a),*self.track.rows[start:end]):
                if phase['kind']!='step_phase' or phase['packet_index']!=i or phase['direction']!=c['direction']:raise ValueError('ghost span crosses movement barrier')
    def sample(self,t,*,live_snapshot,render_status):
        phase=self.track.sample(t);i=bisect_right(self.starts,t)-1
        if i<0 or render_status not in ('aligned','conditional_offset'):return None
        s=self.spans[i]
        if t>=s['end_ms'] or phase['kind']!='step_phase' or phase['packet_index']!=s['packet_index']:return None
        c=self.configs[self.events[s['packet_index']]['configuration_id']]
        if snapshot_key(c)!=snapshot_key(live_snapshot):return None
        p=c['candidates'][str(s['group'])]
        return dict(packet_index=s['packet_index'],group=s['group'],body_frame=None,frame_count=p['frame_count'],layers=[dict(l,frame=s['frame'] if l['status']=='recorded_shroud' else None) for l in p['layers']],provenance='conditional_explicit_ghost_frame')

def audit(evidence,reader):
    # Enumerate every distinct stored direction exactly once by selecting
    # a unique representative from the public eight-facing mapping.
    from uo_animation import facing_to_stored
    directions={}
    for d in range(8):directions.setdefault(facing_to_stored(d)[0],d)
    groups={str(b):[[reader.group(b,g,directions[d])['frame_count'] for d in range(5)] for g in range(35)] for b in (400,402,403,970)}
    counts=Counter();configs={};rows=[];transitions=[];previous=None
    for r in evidence['rows']:
        if r['body'] not in GHOSTS:previous=r;continue
        k=snapshot_key(r)
        if k not in configs:
            configs[k]=dict(id=len(configs),body=r['body'],direction=r['direction']&7,equipment=r['equipment'],candidates={str(g):ghost_plan(reader.candidate(r,g),r['body']) for g in range(5)})
        c=configs[k];rows.append(dict(index=r['index'],time_ms=r['time_ms'],action=r['action'],configuration_id=c['id']))
        for p in c['candidates'].values():counts[p['status']]+=1
        if previous is None or previous['body'] not in GHOSTS:transitions.append(dict(ghost_index=r['index'],ghost_ms=r['time_ms'],shroud_index=None,shroud_ms=None))
        if transitions and transitions[-1]['shroud_index'] is None and any(e['layer']==ROBE and e['graphic']==SHROUD for e in r['equipment']):
            transitions[-1].update(shroud_index=r['index'],shroud_ms=r['time_ms'],gap_ms=r['time_ms']-transitions[-1]['ghost_ms'])
        previous=r
    return dict(schema='offline-rpv-ghost-audit/1',recording_sha256=evidence['recording_sha256'],manifest_sha256=evidence['manifest_sha256'],asset_identity=reader.identity,group_frame_counts=groups,configs=list(configs.values()),rows=rows,transitions=transitions,summary=dict(ghost_snapshots=len(rows),distinct_configurations=len(configs),candidate_status=dict(counts),actions=dict(Counter(r['action'] for r in rows)),shroud_human_equal_cells=sum(a==b and a>0 for x,y in zip(groups['400'],groups['970']) for a,b in zip(x,y))))

def main():
    p=argparse.ArgumentParser();p.add_argument('evidence',type=Path);p.add_argument('assets',type=Path);p.add_argument('output',type=Path);a=p.parse_args();reader=AssetPoseReader(a.assets)
    try:out=audit(json.loads(a.evidence.read_text()),reader)
    finally:reader.close()
    a.output.write_text(json.dumps(out,separators=(',',':'))+'\n');print(json.dumps(out['summary'],indent=2));print(out['transitions'])
if __name__=='__main__':main()
