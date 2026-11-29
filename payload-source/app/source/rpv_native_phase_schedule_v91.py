"""Conditional original-client phase compiler and OBS timing audit.
No automatic assignment of queue admission, divisor state or clock ticks.
The renderer must not use diagnostic schedules as historical truth.
"""
from __future__ import annotations
import argparse, hashlib, json, math, collections
from pathlib import Path
from uo5083_native_movement_timing_v35 import load_animinfo, queue_progress_tick, QUEUE_UPDATE_GATE_MS
from uo5083_native_step_offsets_v34 import native_step_offsets
from offline_rpv import DIRECTIONS


def compile_step(intent, divisor, ticks_ms, z_progress):
    """Compile one admitted step given explicit eligible ticks and Z offsets.
    ticks use a caller-supplied client clock, NOT necessarily the packet clock.
    Z offsets are integer world units relative to start, one per tick.
    No guesses for the queue state, Z phase, or timer jitter are made.
    """
    if intent['action'] != 'step': raise ValueError('not a walking step')
    if type(divisor) is not int or divisor <= 0: raise ValueError('invalid divisor')
    a,b=intent['from_xyz'],intent['endpoint_xyz'];d=intent['direction']
    if len(a)!=3 or len(b)!=3 or not 0<=d<=7 or tuple(y-x for x,y in zip(a[:2],b[:2]))!=DIRECTIONS[d]:
        raise ValueError('non-adjacent step or direction mismatch')
    if len(ticks_ms)!=divisor or len(z_progress)!=divisor: raise ValueError('explicit state required for each tick')
    if any(not isinstance(t,(int,float)) or not math.isfinite(t) or t<0 for t in ticks_ms):raise ValueError('invalid clock')
    if any(y-x<QUEUE_UPDATE_GATE_MS for x,y in zip(ticks_ms,ticks_ms[1:])):raise ValueError('violates minimum gate')
    dz=b[2]-a[2]
    if any(type(z) is not int or not min(0,dz)<=z<=max(0,dz) for z in z_progress) or z_progress[-1]!=dz:raise ValueError('invalid elevation phase')
    if any((y-x)*dz<0 for x,y in zip([0]+list(z_progress),z_progress)):raise ValueError('nonmonotone elevation assumption')
    progress=0;out=[]
    for i,(t,z) in enumerate(zip(ticks_ms,z_progress),1):
        progress,done=queue_progress_tick(progress,divisor,same_direction=True)
        # Native planar offsets have the opposite sign to the OBS scene translation.
        x,y=native_step_offsets(d,divisor if done else progress,divisor)
        out.append(dict(client_tick_ms=t,progress=i,native_offset_px=[x,y],camera_offset_px=[-x,-y+4*z],z_offset=z,commit_xyz=list(b) if done else None))
    return dict(index=intent['index'],packet_time_ms=intent['time_ms'],divisor=divisor,from_xyz=list(a),endpoint_xyz=list(b),phases=out,provenance='conditional_explicit_client_state_not_observed')


def compile_run(intents, states):
    """Compile a contiguous known step run only. Refuse ambiguous barriers,
    missing state, mismatched endpoints, or overlapping consumer ticks."""
    if len(intents)!=len(states):raise ValueError('explicit state required for every step')
    schedules=[];prev=None
    for a,s in zip(intents,states):
        r=compile_step(a,**s)
        if prev is not None:
            if a['segment']!=prev[0]['segment'] or r['from_xyz']!=prev[1]['endpoint_xyz'] or a['index']<=prev[0]['index'] or a['time_ms']<prev[0]['time_ms']:raise ValueError('discontinuous run')
            if r['phases'][0]['client_tick_ms']-prev[1]['phases'][-1]['client_tick_ms']<QUEUE_UPDATE_GATE_MS:raise ValueError('overlapping or too-close ticks')
        schedules.append(r);prev=(a,r)
    return schedules


def timing_bounds(rows,first,second):
    """Capture-time brackets on two transitions. Each occurs after the
    preceding frame and by the frame in which its displacement is visible."""
    if not 0<first<second<len(rows):raise ValueError('invalid pair')
    t=[rows[i]['obs_ms'] for i in range(first-1,second+1)]
    if any(not 0<y-x<=40 for x,y in zip(t,t[1:])):raise ValueError('frame gap')
    if any(rows[i].get('shift') is None for i in range(first,second+1)):raise ValueError('missing registration')
    if any(math.hypot(*rows[i]['shift'])>.5 for i in range(first+1,second)):raise ValueError('intervening camera jump')
    return max(0,t[-2]-t[1]),t[-1]-t[0]


def audit(phase,geometry,intents,animinfo):
    params=load_animinfo(animinfo);by_id={e['index']:e for e in intents['events']};out=[]
    if [w['start'] for w in phase['windows']]!=[w['start'] for w in geometry['windows']]:raise ValueError('window mismatch')
    for w,g in zip(phase['windows'],geometry['windows']):
        rows=w['rows']
        for pair in g['isolated_unique_pairs']:
            i,j=pair['first_row'],pair['second_row']; c=pair['candidates'][0];a=by_id[c['event_index']]
            lo,hi=timing_bounds(rows,i,j)
            # midpoint -> completion needs divisor/2 eligible calls. At 30fps
            # a distinct 3/4 planar offset held >=76ms should be captured.
            opts=[]
            for d in (2,4):
                enough_time=hi+1e-6>=d//2*QUEUE_UPDATE_GATE_MS
                intermediate_visible=d==4 and max(rows[k]['obs_ms']-rows[k-1]['obs_ms'] for k in range(i,j+1))<QUEUE_UPDATE_GATE_MS
                opts.append(dict(divisor=d,minimum_mid_to_end_ms=d//2*QUEUE_UPDATE_GATE_MS,compatible_time_bound=enough_time,compatible_no_extra_visible_planar_phase=not intermediate_visible,compatible_under_continuous_visible_tick_model=enough_time and not intermediate_visible))
            out.append(dict(window=w['start'],event_index=a['index'],packet_time_ms=a['time_ms'],phase_hold_sample_ms=pair['hold_ms'],actual_capture_hold_bounds_ms=[lo,hi],estimated_rpv_first_phase_minus_packet_ms=rows[i]['rpv_ms']-a['time_ms'],estimated_rpv_second_phase_minus_packet_ms=rows[j]['rpv_ms']-a['time_ms'],z_split=[c['z_first'],c['z_second']],options=opts))
    return dict(schema='offline-rpv-phase-schedule-audit/1',animinfo_sha256=hashlib.sha256(animinfo).hexdigest(),animinfo_resolved_pairs=[dict(pair=list(k),count=n) for k,n in collections.Counter((p.first,p.second) for p in params).items()],animinfo_fallback_entries=sum(p.fell_back_to_client_defaults for p in params),pairs=out,summary=dict(pair_count=len(out),two_tick_compatible=sum(x['options'][0]['compatible_under_continuous_visible_tick_model'] for x in out),four_tick_time_compatible=sum(x['options'][1]['compatible_time_bound'] for x in out),four_tick_visible_compatible=sum(x['options'][1]['compatible_under_continuous_visible_tick_model'] for x in out),completion_before_estimated_packet=sum(x['estimated_rpv_second_phase_minus_packet_ms']<0 for x in out)),limitations=['Asset provenance does not prove historical installation used this file.','Observed jump pair to packet matching is conditional and selected, not representative.','Visibility model assumes every intermediate planar offset is rendered and captured; missed render updates invalidate exclusion.','Capture-clock hold brackets do not determine exact RPV-clock admission or completion.','No automatic schedule or changes to native playback.'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('phase','geometry','intents','animinfo','output'):p.add_argument(k,type=Path)
    a=p.parse_args();r=audit(*(json.loads(getattr(a,k).read_text()) for k in ('phase','geometry','intents')),a.animinfo.read_bytes());a.output.write_text(json.dumps(r,indent=2)+'\n');print(r['summary'])
if __name__=='__main__':main()
