"""Conditional cross-clock phase-to-renderer mapping. Never schedules movement.
Logical packet world is not mutated. Conservative one-action alignment only.
ClassicUO Offset.X/Y are planar pixels; Offset.Z is vertical pixels (4 per Z).
"""
from bisect import bisect_right
import hashlib,json
from rpv_phase_track_v93 import Track
from offline_rpv import DIRECTIONS
from uo5083_native_step_offsets_v34 import native_step_offsets

def projection(a,b):
    dx,dy,dz=(y-x for x,y in zip(a,b))
    return (22*(dx-dy),22*(dx+dy),4*dz)

class RenderBridge:
    def __init__(self,manifest_bytes,track_data,*,preview_sha256):
        m=json.loads(manifest_bytes)
        if (track_data['manifest_sha256']!=hashlib.sha256(manifest_bytes).hexdigest() or track_data['recording_sha256']!=m['recording_sha256'] or m['preview_sha256']!=preview_sha256):raise ValueError('track, recording or preview binding mismatch')
        self.track=Track(track_data);self.events=tuple(m['events']);self.indices=tuple(e['index'] for e in self.events)
        if not self.events or self.events[0]['action']!='bootstrap' or self.indices[0]!=-1 or any(a>=b for a,b in zip(self.indices,self.indices[1:])):raise ValueError('invalid action indices')
        self.by_id={e['index']:i for i,e in enumerate(self.events)}
        for e in self.events:
            if e['action']=='step':
                a,b=e['from_xyz'],e['endpoint_xyz'];d=e['direction']
                if type(d) is not int or not 0<=d<8 or tuple(y-x for x,y in zip(a[:2],b[:2]))!=DIRECTIONS[d]:raise ValueError('invalid step geometry')
    def sample(self,replay_ms,applied_packet_index,xyz,direction):
        """Return offsets relative to current native tile or explicit refusal.
        applied_packet_index is the last original packet applied; -1 at bootstrap.
        The caller must use the same verified preview feed, not legacy pathfinding.
        """
        p=self.track.sample(replay_ms);xyz=tuple(xyz);i=self.by_id.get(p['packet_index']);j=bisect_right(self.indices,applied_packet_index)-1
        def result(status,offset=(0,0,0)):
            return dict(status=status,offset=list(offset),phase_index=p['packet_index'],native_action_index=self.indices[j] if j>=0 else -2)
        if i is None or j<0:return result('action_mismatch')
        e=self.events[i];kind=p['kind'];a=e['action']
        if not p['xyz'] or self.events[j]['action']=='legacy_unresolved':return result('unknown')
        if e['time_ms']!=p['packet_time_ms'] or direction!=p['direction'] or e['direction']!=p['direction']:return result('action_mismatch')
        if a!='step':
            if kind!=a or j!=i or tuple(p['xyz'])!=tuple(e['endpoint_xyz']) or xyz!=tuple(p['xyz']):return result('action_mismatch')
            return result('aligned')
        start,end=tuple(e['from_xyz']),tuple(e['endpoint_xyz'])
        if j==i-1: expected=start
        elif j==i: expected=end
        else:return result('action_mismatch')
        if xyz!=expected:return result('tile_mismatch')
        if kind=='step_phase':
            if tuple(p['xyz'])!=start or not 0<p['progress']<p['divisor'] or tuple(p['native_offset_px'])!=native_step_offsets(p['direction'],p['progress'],p['divisor']) or not min(0,end[2]-start[2])<=p['z_offset']<=max(0,end[2]-start[2]):return result('action_mismatch')
            off=(*p['native_offset_px'],4*p['z_offset'])
        elif kind=='step_commit':
            if tuple(p['xyz'])!=end or p['native_offset_px']!=[0,0] or p['z_offset']!=0:return result('action_mismatch')
            off=projection(start,end)
        else:return result('action_mismatch')
        base=projection(start,xyz);rebased=tuple(x-y for x,y in zip(off,base))
        return result('aligned' if not any(rebased) else 'conditional_offset',rebased)
