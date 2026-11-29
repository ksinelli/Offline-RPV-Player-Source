"""Asset-backed candidate sprite groups and independent explicit pose intervals.
No historical walk/run decision, frame clock or layer ordering is inferred.
Reads user-provided assets; only metadata leaves the asset reader.
"""
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from pathlib import Path
import argparse,hashlib,json
from uo_animation import AnimationSource,facing_to_stored
from uo_equipment import TileDataBank
from rpv_phase_track_v93 import Track

GROUPS=(0,1,2,3) # candidate human locomotion groups, not selected modes

def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def asset_identity(root):
    root=Path(root)
    files={p.name.lower():sha(p) for p in sorted(root.iterdir()) if p.is_file() and (p.suffix.lower() in ('.def','.idx','.mul','.uop'))}
    return dict(files=files,sha256=hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest())

def snapshot_key(row):
    return (row['body'],row['direction']&7,tuple(sorted((x['layer'],x['serial'],x['graphic'],x['hue']) for x in row['equipment'])))

class AssetPoseReader:
    def __init__(self,root):
        self.identity=asset_identity(root);self.tiles=TileDataBank(root);self.anim=AnimationSource(root)
        if not self.tiles.ready:self.anim.close();raise ValueError('tiledata required')
    def close(self):self.anim.close()
    @lru_cache(maxsize=4096)
    def group(self,body,group,direction):
        stored,mirror=facing_to_stored(direction);bank,graphic,hue=self.anim.resolve(body)
        val=dict(body=body,resolved_body=graphic,bank=bank,body_hue_override=hue,group=group,stored_direction=stored,mirror=mirror,frame_count=0)
        # Existing legacy reader falls back to base bank when redirected file is
        # absent. Do not authenticate that fallback as an exact asset binding.
        mapped=self.anim.bodyconv.get(self.anim.body_def.get(body,(body,0))[0])
        if mapped and mapped[0] not in self.anim.banks:return dict(val,status='mapped_bank_unavailable')
        try:frames=self.anim.get(body,group,stored)
        except (ValueError,IndexError,EOFError) as exc:return dict(val,status='decode_error',error=str(exc))
        if not frames:return dict(val,status='group_unavailable')
        return dict(val,status='decoded',frame_count=len(frames),frame_geometry=[[f.image.width,f.image.height,f.center_x,f.center_y] for f in frames])
    def candidate(self,row,group):
        body=row['body'];direction=row['direction']&7
        base=self.group(body,group,direction);layers=[]
        for x in sorted(row['equipment'],key=lambda v:v['layer']):
            tile=self.tiles.item(x['graphic']);layer=dict(x)
            if tile is None:layers.append(dict(layer,status='tile_unknown'));continue
            layer.update(name=tile.name,tile_layer=tile.layer,animation_id=tile.animation_id)
            if tile.animation_id==0:layers.append(dict(layer,status='no_animation_id'));continue
            effective=self.anim.resolve_equipment_id(body,tile.animation_id)
            asset=self.group(effective,group,direction)
            layers.append(dict(layer,converted_animation_id=effective,asset=asset,status=asset['status'],same_frame_count=(base['status']=='decoded' and asset['status']=='decoded' and base['frame_count']==asset['frame_count'])))
        return dict(body=base,layers=layers)

def audit(evidence,reader):
    configurations={};events=[];counts=Counter();layers=Counter();matches=Counter();missing=Counter()
    for row in evidence['rows']:
        if row['action']!='step':continue
        k=snapshot_key(row)
        if k not in configurations:
            configurations[k]=dict(id=len(configurations),body=row['body'],direction=row['direction']&7,equipment=row['equipment'],candidates={str(g):reader.candidate(row,g) for g in GROUPS})
        conf=configurations[k];events.append(dict(packet_index=row['index'],time_ms=row['time_ms'],configuration_id=conf['id']))
        for g,c in conf['candidates'].items():
            counts[c['body']['status']]+=1
            for l in c['layers']:
                layers[l['status']]+=1
                if l.get('same_frame_count'):matches['equal']+=1
                elif l['status']=='decoded' and c['body']['status']=='decoded':matches['different']+=1
                if l['status']!='decoded':missing[(l['graphic'],l.get('name',''),l['status'])]+=1
    return dict(schema='offline-rpv-asset-candidates/1',recording_sha256=evidence['recording_sha256'],manifest_sha256=evidence['manifest_sha256'],asset_identity=reader.identity,configurations=list(configurations.values()),events=events,summary=dict(steps=len(events),configuration_count=len(configurations),candidate_groups=list(GROUPS),body_status=dict(counts),equipment_status=dict(layers),decoded_layer_frame_count_comparison=dict(matches),missing_layers=[dict(graphic=k[0],name=k[1],status=k[2],candidate_instances=v) for k,v in sorted(missing.items())]),limitations=['All four groups are candidates, not selected historical modes.','Matching frame counts permit shared frame indices but do not prove timing, draw order or layer visibility.','Missing base-body frames may be intentional; no body substitute is selected.','Equipment layer visibility and hue overrides are not resolved. Asset set is user-supplied, not authenticated as the historical recording installation.'])

class ExplicitSpriteTrack:
    """Independent, half-open frame spans for a single movement action.
    A caller must provide a selected group and explicit time boundaries; no
    sprite progression is tied to the movement phase counter. Gaps stay unknown.
    """
    def __init__(self,phase_data,catalog,spans,*,asset_sha256):
        self.track=Track(phase_data)
        if (catalog['recording_sha256'],catalog['manifest_sha256'],catalog['asset_identity']['sha256'])!=(phase_data['recording_sha256'],phase_data['manifest_sha256'],asset_sha256):raise ValueError('asset/recording/manifest mismatch')
        self.configs={c['id']:c for c in catalog['configurations']};self.events={r['packet_index']:r['configuration_id'] for r in catalog['events']}
        self.spans=tuple(spans);self.starts=tuple(s['start_ms'] for s in spans);last=0
        # A span must remain inside a single movement intermediate phase or
        # consecutive intermediate phases of the same action. Commits are not
        # assumed to carry locomotion state forward.
        for s in self.spans:
            a,b=s['start_ms'],s['end_ms'];idx=s['packet_index'];g=s['group'];f=s['frame']
            if any(type(v) is not int for v in (a,b,idx,g,f)) or not last<=a<b<=self.track.duration:raise ValueError('invalid sprite interval')
            last=b;conf=self.configs.get(self.events.get(idx));candidate=conf['candidates'].get(str(g)) if conf else None
            if not candidate or candidate['body']['status']!='decoded' or not 0<=f<candidate['body']['frame_count']:raise ValueError('invalid body frame')
            # Check every phase change within span, including the beginning.
            start=bisect_right(self.track.times,a);end=bisect_right(self.track.times,b-1)
            for p in (self.track.sample(a),*self.track.rows[start:end]):
                if p['kind']!='step_phase' or p['packet_index']!=idx or p['direction']!=conf['direction']:raise ValueError('sprite interval crosses movement barrier')
    def sample(self,t,*,live_snapshot,render_status):
        p=self.track.sample(t);i=bisect_right(self.starts,t)-1
        if i<0 or render_status not in ('aligned','conditional_offset'):return None
        s=self.spans[i]
        if t>=s['end_ms'] or p['kind']!='step_phase' or p['packet_index']!=s['packet_index']:return None
        conf=self.configs[self.events[s['packet_index']]]
        if snapshot_key(live_snapshot)!=snapshot_key(conf):return None
        c=conf['candidates'][str(s['group'])];f=s['frame'];layers=[]
        for l in c['layers']:
            # Never use modulo or last-frame repeats on a mismatched layer.
            draw=f if l.get('same_frame_count') and l['status']=='decoded' else None
            layers.append(dict(layer=l['layer'],serial=l['serial'],frame=draw,status='candidate_same_index' if draw is not None else 'unresolved_layer'))
        return dict(packet_index=s['packet_index'],group=s['group'],frame=f,layers=layers,provenance='explicit_conditional_asset_pose_not_historical_truth')

def main():
    p=argparse.ArgumentParser();p.add_argument('evidence',type=Path);p.add_argument('assets',type=Path);p.add_argument('out',type=Path);a=p.parse_args();r=AssetPoseReader(a.assets)
    try:out=audit(json.loads(a.evidence.read_text()),r)
    finally:r.close()
    a.out.write_text(json.dumps(out,separators=(',',':'))+'\n');print(json.dumps(out['summary'],indent=2))
if __name__=='__main__':main()
