"""Extract sprite evidence without interpreting 0x97 as a recorded run mode.
Conditional pose bindings use caller-provided actual asset groups/frames, not
packet gaps or inferred movement progress. No native playback changes.
"""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import argparse,hashlib,json
from offline_rpv import WorldState,be32,DIRECTIONS
from rpv_inspector import inspect,parse_events
from rpv_historical_animation import decode_animation_command
from rpv_phase_track_v93 import Track

def extract(path, manifest_bytes):
    m=json.loads(manifest_bytes); digest=hashlib.sha256(path.read_bytes()).hexdigest()
    if digest!=m['recording_sha256']:raise ValueError('recording mismatch')
    info=inspect(path); parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']:raise ValueError('invalid recording')
    w=WorldState(info['world']); local=w.player_serial; events={e['index']:e for e in m['events']}; rows=[]; remote=Counter(); commands=[]; last={}; gaps={'walk':[],'run':[]}; overlaps=[]
    def capture(e,packet):
        p=w.player
        equipment=[dict(layer=l,serial=s,graphic=w.items[s].art,hue=w.items[s].hue) for l,s in sorted(p.equipment.items()) if s in w.items]
        rows.append(dict(index=e['index'],time_ms=e['time_ms'],action=e['action'],body=p.body,flags=p.flags,direction=e['direction'],equipment=equipment,raw_direction=packet[1] if packet and packet[0]==0x97 else None,run_mode=None,mode_provenance='forcewalk_run_bit_not_preserved' if packet and packet[0]==0x97 else 'not_a_locomotion_event'))
    capture(events[-1],None)
    for i,e in enumerate(parsed['events']):
        p=info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']];t=e['time_ms'];k=p[0]
        prior=None
        if k==0x77 and len(p)==17:
            s=be32(p,1); mob=w.mobiles.get(s)
            if mob:prior=(mob.x,mob.y,mob.z,mob.direction,mob.body)
        if k==0x6e and len(p)==14:
            c=decode_animation_command(p,t); mob=w.mobiles.get(c.serial)
            commands.append(dict(index=i,time_ms=t,serial=c.serial,local=c.serial==local,body=mob.body if mob else None,action=c.raw_action,frame_count=c.frame_count,repeats=c.repeats,backwards=c.backwards,loop=c.loop,delay=c.delay))
        w.apply(p,t)
        if k==0x77 and len(p)==17 and s!=local and prior:
            mob=w.mobiles[s]; dx,dy=mob.x-prior[0],mob.y-prior[1]
            if (dx,dy)==DIRECTIONS[mob.direction&7] and (prior[3]&7)==(mob.direction&7) and prior[4]==mob.body:
                mode='run' if mob.direction&128 else 'walk';remote[mode]+=1
                old=last.get(s)
                if old and old[0]==mode and old[1]==mob.direction and old[2]==prior[:3] and 0<t-old[3]<=500:gaps[mode].append(t-old[3])
                last[s]=(mode,mob.direction,(mob.x,mob.y,mob.z),t)
            else:last.pop(s,None)
        elif k==0x78 and len(p)>=23:last.pop(be32(p,3),None)
        elif k==0x1d and len(p)==5:last.pop(be32(p,1),None)
        if i in events:
            a=events[i]
            if a['time_ms']!=t:raise ValueError('manifest packet time mismatch')
            if a['action'] in ('step','turn','legacy_unresolved') and (k!=0x97 or a['recorded_direction']!=p[1]):raise ValueError('manifest direction mismatch')
            capture(a,p)
    if len(rows)!=len(events):raise ValueError('missing manifest events')
    steps=[r for r in rows if r['action']=='step']; counts=Counter(r['body'] for r in steps)
    import statistics
    summary=dict(actions=len(rows),steps=len(steps),step_body_counts=dict(counts),step_mount_layer_present=sum(any(x['layer']==25 for x in r['equipment']) for r in steps),local_direction_bit7_set=sum(bool(r['raw_direction']&128) for r in rows if r['raw_direction'] is not None),remote_adjacent_step_mode_counts=dict(remote),remote_same_direction_same_mode_packet_gaps={k:dict(count=len(v),median_ms=statistics.median(v) if v else None,min_ms=min(v) if v else None,max_ms=max(v) if v else None) for k,v in gaps.items()},animation_packets=len(commands),local_animation_packets=sum(c['local'] for c in commands))
    return dict(schema='offline-rpv-sprite-evidence/1',recording_sha256=digest,manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),summary=summary,rows=rows,animation_commands=commands,limitations=['Body/equipment are packet-clock snapshots, not authenticated animation-clock state.','Remote run bit observed; local ForceWalk run mode unknown. Packet-gap distributions are not sprite timing.','Explicit animation command fields do not establish displayed frame, asset binding or interruption time.'])

def command_frame_at(cmd, t, available_frames, passes, *, interrupted_at=None):
    """Explicit client sprite clock, independent of displacement clock.
    Passes are observed/supplied eligible frame-update timestamps in replay
    coordinates, not generated from packet timestamps. A supplied interruption
    is explicit; no attempt to infer actual interruption from packet overlap.
    Uses the v29 verified-binary conditional delay/repeat/return model.
    """
    from bisect import bisect_right
    if type(available_frames) is not int or available_frames<=0 or type(t) is not int or t<0:raise ValueError('invalid frame input')
    if any(type(x) is not int or x<0 for x in passes) or any(b-a<62 for a,b in zip(passes,passes[1:])):raise ValueError('invalid eligible sprite clock')
    if interrupted_at is not None and (type(interrupted_at) is not int or interrupted_at<cmd.start_ms):raise ValueError('invalid interruption')
    if t<cmd.start_ms or interrupted_at is not None and t>=interrupted_at:return None
    n=bisect_right(passes,t)-bisect_right(passes,cmd.start_ms)
    transitions=n//(cmd.delay+2)
    count=min(cmd.frame_count or available_frames,available_frames)
    primary=count*cmd.repeats
    if cmd.repeats==0 or transitions<primary:
        i=transitions%count
        return count-1-i if cmd.backwards else i
    if cmd.loop and count>1 and transitions-primary<count-1:
        i=transitions-primary
        return 1+i if cmd.backwards else count-2-i
    return None


class PoseBindings:
    """Phase-specific poses supplied by a verified asset/clock consumer.
    No invented frames and no reuse of a stale pose at a reset or turn.
    Only intermediate step phases are eligible; commit alone does not tell
    whether locomotion animation continues. Independent sprite clock remains
    unresolved; this is a conservative renderer handoff, not a scheduler.
    """
    def __init__(self, track_data, evidence, bindings, *, asset_sha256):
        self.track=Track(track_data)
        if evidence['manifest_sha256']!=track_data['manifest_sha256'] or evidence['recording_sha256']!=track_data['recording_sha256']:raise ValueError('evidence binding mismatch')
        self.evidence={r['index']:r for r in evidence['rows']}; self.poses={}
        phases={(r['packet_index'],r['progress']):r for r in self.track.rows if r['kind']=='step_phase'}
        for b in bindings:
            key=(b['packet_index'],b['progress']); phase=phases.get(key); ev=self.evidence.get(key[0])
            if key in self.poses or not phase or not ev or ev['action']!='step':raise ValueError('invalid phase binding')
            if b['asset_sha256']!=asset_sha256 or b['body']!=ev['body'] or b['direction']!=phase['direction'] or b['mode'] not in ('walk','run'):raise ValueError('invalid pose provenance')
            if any(type(b[k]) is not int for k in ('group','frame','frame_count')) or b['group']<0 or not 0<=b['frame']<b['frame_count']:raise ValueError('invalid frame selection')
            self.poses[key]=dict(b)
    def sample(self,t,*,body,direction,render_status):
        p=self.track.sample(t);key=(p['packet_index'],p['progress']); b=self.poses.get(key)
        if p['kind']!='step_phase' or not b or body!=b['body'] or direction!=b['direction'] or render_status not in ('aligned','conditional_offset'):return None
        return dict(b,provenance='conditional_explicit_pose_not_historical_truth')

def main():
    p=argparse.ArgumentParser();p.add_argument('rpv',type=Path);p.add_argument('manifest',type=Path);p.add_argument('output',type=Path);a=p.parse_args();r=extract(a.rpv,a.manifest.read_bytes());a.output.write_text(json.dumps(r,separators=(',',':'))+'\n');print(json.dumps(r['summary'],indent=2))
if __name__=='__main__':main()
