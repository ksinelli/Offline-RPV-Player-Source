"""Conditional replay-clock phase track, independent of packet-world mutation.
Requires explicit clock mapping and unresolved-barrier timing. Never infers ticks.
Not connected to any production launch path.
"""
from __future__ import annotations
from bisect import bisect_right
import hashlib, json
from rpv_queue_timing_v92 import compile_actions

SCHEMA='offline-rpv-conditional-phase-track/1'

def compile_track(manifest_bytes, states, *, client_origin_ms, duration_ms, barrier_times):
    if type(client_origin_ms) is not int or type(duration_ms) is not int or duration_ms<=0:
        raise ValueError('explicit integer clock origin and duration required')
    manifest=json.loads(manifest_bytes)
    events=manifest['events']
    if not events or events[0]['action']!='bootstrap':raise ValueError('bootstrap required')
    unknown={e['index'] for e in events if e['action']=='legacy_unresolved'}
    if set(barrier_times)!=unknown:raise ValueError('explicit replay time for every unresolved barrier required')
    compiled=compile_actions(events,states)
    rows=[];last=-1
    def append(t,e,kind,xyz,face,offset=(0,0),z=0,progress=0,divisor=0):
        nonlocal last
        if type(t) is not int or not last<=t<=duration_ms:raise ValueError('phase clock not monotonic or outside replay')
        last=t
        rows.append(dict(time_ms=t,packet_index=e['index'],packet_time_ms=e['time_ms'],kind=kind,xyz=xyz,direction=face,native_offset_px=list(offset),z_offset=z,progress=progress,divisor=divisor))
    for e,c in zip(events,compiled):
        a=c['action']
        if a=='unresolved_barrier':
            append(barrier_times[e['index']],e,a,None,None);continue
        if a=='step':
            for p in c['phases']:
                t=p['client_tick_ms']-client_origin_ms
                if p['commit_xyz'] is None:
                    append(t,e,'step_phase',c['from_xyz'],e['direction'],p['native_offset_px'],p['z_offset'],p['progress'],c['divisor'])
                else:
                    # Once committed, offsets MUST be relative to the new tile (zero).
                    append(t,e,'step_commit',p['commit_xyz'],e['direction'],progress=p['progress'],divisor=c['divisor'])
        else:append(c['client_tick_ms']-client_origin_ms,e,a,c['xyz'],c['direction'])
    if rows[0]['time_ms']!=0:raise ValueError('bootstrap must align with replay zero')
    return dict(schema=SCHEMA,provenance='conditional_explicit_clock_not_historical_truth',recording_sha256=manifest['recording_sha256'],manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),duration_ms=duration_ms,rows=rows)

class Track:
    """Pure sample-at-time lookup; no wall clock, no network, no interpolation."""
    def __init__(self, data):
        if data['schema']!=SCHEMA or data['provenance']!='conditional_explicit_clock_not_historical_truth':raise ValueError('wrong track schema')
        self.duration=data['duration_ms'];self.rows=tuple(data['rows']);self.times=tuple(r['time_ms'] for r in self.rows)
        if not self.rows or self.times[0]!=0 or self.times[-1]>self.duration or any(a>b for a,b in zip(self.times,self.times[1:])):raise ValueError('invalid replay range')
    def sample(self,t):
        if type(t) is not int or not 0<=t<=self.duration:raise ValueError('sample outside track')
        return self.rows[bisect_right(self.times,t)-1]
