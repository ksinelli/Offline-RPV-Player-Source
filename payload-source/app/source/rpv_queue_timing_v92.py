"""Conditional throughput audit and explicit mixed-action compiler.
Neither a queue emulator nor a recovered historical clock. The capacity audit
relaxes the original slot accounting to four outstanding actions, with no trims.
"""
from __future__ import annotations
import argparse, collections, json, math
from pathlib import Path
from bisect import bisect_left, bisect_right
from rpv_native_phase_schedule_v91 import compile_step
from uo5083_native_movement_timing_v35 import QUEUE_UPDATE_GATE_MS, queue_step_divisor, load_animinfo


def runs(events, max_gap=500):
    """Partition reconstructed steps at turns, syncs, unknowns, gaps, or direction changes."""
    r=[]
    for e in events:
        if r and (e['action']!='step' or e['segment']!=r[-1]['segment'] or e['direction']!=r[-1]['direction'] or e['from_xyz']!=r[-1]['endpoint_xyz'] or not 0<=e['time_ms']-r[-1]['time_ms']<=max_gap):
            yield r; r=[]
        if e['action']=='step':r.append(e)
    if r:yield r


def earliest_service(arrivals, divisor, gate=QUEUE_UPDATE_GATE_MS, capacity=4):
    """Greedy fastest possible FIFO consumer, initially empty, immediate admission.
    No pre-admission service; no more than one progress tick per gate; allow
    completion before admission at equal times (optimistic tie ordering).
    Minimal completion times imply a lower bound on live occupancy. Actual
    original queue slot count (including consumed slots) can be larger.
    """
    if type(divisor)!=int or divisor<1 or type(gate)!=int or gate<1 or type(capacity)!=int or capacity<1:raise ValueError('invalid parameters')
    if any(type(t)!=int or t<0 for t in arrivals) or list(arrivals)!=sorted(arrivals):raise ValueError('invalid arrivals')
    ends=[];out=[]
    for i,t in enumerate(arrivals):
        start=max(t,ends[-1]+gate) if ends else t
        end=start+(divisor-1)*gate
        # Only completed PREVIOUS entries can free slots before admission.
        pending=i-bisect_right(ends,t)+1
        ends.append(end)
        out.append(dict(arrival_ms=t,earliest_first_tick_ms=start,earliest_completion_ms=end,optimistic_live_at_admission=pending,minimum_wait_ms=start-t))
    return dict(divisor=divisor,maximum_minimum_live=max((x['optimistic_live_at_admission'] for x in out),default=0),overflow_admissions=sum(x['optimistic_live_at_admission']>capacity for x in out),last_completion_after_last_arrival_ms=ends[-1]-arrivals[-1] if ends else 0,rows=out)


def audit(manifest, animinfo):
    p=load_animinfo(animinfo)[400]
    branches={}
    for second in (False,True):
        for half in (False,True):
            branches[f'{"second" if second else "first"}_{"half" if half else "normal"}']=queue_step_divisor(p,second_component=second,half_divisor_state=half)
    out=[]
    for r in runs(manifest['events']):
        a=[e['time_ms'] for e in r];opts={str(d):earliest_service(a,d) for d in sorted(set(branches.values()))}
        out.append(dict(start_ms=a[0],end_ms=a[-1],count=len(r),direction=r[0]['direction'],event_indices=[e['index'] for e in r],models=opts))
    eligible=[r for r in out if r['count']>=6]
    return dict(schema='offline-rpv-conditional-throughput/1',recording_sha256=manifest['recording_sha256'],body400_branches=branches,summary=dict(runs=len(out),steps=sum(r['count'] for r in out),runs_min_6=len(eligible),steps_in_runs_min_6=sum(r['count'] for r in eligible),models={str(d):dict(runs_with_overflow=sum(r['models'][str(d)]['overflow_admissions']>0 for r in out),steps_in_overflow_runs=sum(r['count'] for r in out if r['models'][str(d)]['overflow_admissions']>0),long_runs_with_overflow=sum(r['models'][str(d)]['overflow_admissions']>0 for r in eligible),overflow_admissions=sum(r['models'][str(d)]['overflow_admissions'] for r in out),max_lower_bound_live=max(r['models'][str(d)]['maximum_minimum_live'] for r in out)) for d in sorted(set(branches.values()))}),runs=out,limitations=['Hypothesis: immediate admission on packet clock, fixed divisor per run, initially empty queue, no trims or resets, continuous eligible consumer, no execution before packet admission.','Minimum gate not a fixed timer; earliest service is an optimistic bound.','Capacity is relaxed to 4 outstanding actions, not the exact original head/count state. Overflow implies this simplified hypothesis cannot hold; no overflow is not proof of admissibility.','Does not distinguish second-normal from first-half (both divisor 2). Special height branch and changing divisor not tested.','No playback changes.'])


def compile_actions(events, states):
    """Explicit mixed action timeline for future adapters. No clock inferred.
    Requires state for turns and syncs too; unresolved directions form a hard
    barrier until the next explicit sync. Segments are not assumed continuous.
    """
    if len(events)!=len(states):raise ValueError('state required for every event')
    pos=None;face=None;seg=None;last_tick=None;prev=None;out=[]
    for e,s in zip(events,states):
        if prev and (e['index']<=prev['index'] or e['time_ms']<prev['time_ms']):raise ValueError('packet order')
        prev=e;action=e['action']
        if action=='legacy_unresolved':
            if s is not None:raise ValueError('unknown event has no recovered timing')
            pos=face=seg=None;out.append(dict(index=e['index'],action='unresolved_barrier',packet_time_ms=e['time_ms']));continue
        if not isinstance(s,dict):raise ValueError('explicit state required')
        if action=='step':
            if pos!=e['from_xyz'] or seg!=e['segment'] or face!=e['direction']:raise ValueError('unanchored or inconsistent step')
            compiled=compile_step(e,**s);first=compiled['phases'][0]['client_tick_ms'];end=compiled['phases'][-1]['client_tick_ms']
            if last_tick is not None and first-last_tick<QUEUE_UPDATE_GATE_MS:raise ValueError('consumer gate or clock reversal')
            out.append(dict(action='step',**compiled));last_tick=end;pos=e['endpoint_xyz'];continue
        if action not in ('bootstrap','absolute_sync','turn'):raise ValueError('unknown action')
        if set(s)!={'client_tick_ms'}:raise ValueError('explicit event clock only')
        t=s['client_tick_ms'];d=e['direction'];p=e['endpoint_xyz']
        if not isinstance(t,(int,float)) or not math.isfinite(t) or t<0 or last_tick is not None and t<last_tick:raise ValueError('invalid event clock')
        if type(d)!=int or not 0<=d<=7 or not isinstance(p,list) or len(p)!=3 or any(type(v)!=int for v in p):raise ValueError('invalid state')
        if action=='turn':
            if pos!=p or e['from_xyz']!=p or seg!=e['segment']:raise ValueError('turn must retain anchored coordinates')
            if last_tick is not None and t-last_tick<QUEUE_UPDATE_GATE_MS:raise ValueError('turn consumer gate')
        # Synchronization is not a consumer tick; its explicit event time is
        # conservatively treated as barrier for following actions.
        pos=p;face=d;seg=e['segment'];last_tick=t
        out.append(dict(index=e['index'],action=action,packet_time_ms=e['time_ms'],client_tick_ms=t,xyz=p,direction=d,clear_offsets=action!='turn',provenance='conditional_explicit_client_state_not_observed'))
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('manifest','animinfo','output'):p.add_argument(k,type=Path)
    a=p.parse_args();r=audit(json.loads(a.manifest.read_text()),a.animinfo.read_bytes());a.output.write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r['summary'],indent=2))
if __name__=='__main__':main()
