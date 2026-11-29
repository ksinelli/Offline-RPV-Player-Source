#!/usr/bin/env python3
"""Conservative, reproducible timing analysis for Razor packet-video 0x6E actions.

Read-only: this module never changes the playback clock, scene positions, or MP4 FPS.
Estimates based on the current 100-ms renderer tick are always explicitly labeled
PROVISIONAL. Source facts and assumptions appear in separate CSV fields.
"""
from __future__ import annotations
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import statistics

from rpv_inspector import inspect,parse_events
from offline_rpv import WorldState
from rpv_historical_animation import decode_animation_command,PROVISIONAL_TICK_MS
from uo_legacy_actions import LegacyActionResolver


def collect_commands(rpv:Path, assets:Path):
    info=inspect(Path(rpv))
    parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete']:
        raise ValueError('RPV integrity or packet-stream validation failed')
    world=WorldState(info['world'])
    resolver=LegacyActionResolver(Path(assets))
    observations=[]
    for event in parsed['events']:
        offset=event['raw_offset'];size=event['packet_size'];t=event['time_ms']
        packet=info['raw'][offset:offset+size]
        # Preserve the original packet timeline even when a mobile is temporarily
        # unknown in the world snapshot. Do NOT invent/guess an animation body.
        cmd=decode_animation_command(packet,t) if packet and packet[0]==0x6E else None
        world.apply(packet,t)
        if cmd:
            mob=world.mobiles.get(cmd.serial)
            body=mob.body if mob is not None else None
            resolved=resolver.resolve(body,cmd.raw_action) if body is not None else None
            observations.append(dict(
                packet_time_ms=cmd.start_ms,
                serial=f'{cmd.serial:08X}',
                body=body,
                action=cmd.raw_action,
                action_hex=f'0x{cmd.raw_action:04X}',
                group=resolved.group if resolved is not None else None,
                mapping=resolved.source if resolved is not None else 'unresolved_body',
                frame_count=cmd.frame_count,
                repeats=cmd.repeats,
                backwards=int(cmd.backwards),
                loop=int(cmd.loop),
                packet_delay=cmd.delay,
            ))
    return info,observations


def analyze_commands(commands:list[dict],assumed_tick_ms:int=PROVISIONAL_TICK_MS):
    """Estimate preemption by subsequent commands for the same serial.

    This is intentionally NOT a measurement of historical client frame duration.
    The existing model currently treats both delay=0 and delay=1 as one tick;
    never conceal that, or conflate the network field with milliseconds.
    """
    if assumed_tick_ms < 1:raise ValueError('invalid diagnostic tick')
    rows=[]
    by_serial={}
    for original in commands:
        row=dict(original)
        serial=row['serial']
        previous=by_serial.get(serial)
        if previous is not None:
            previous['next_command_ms']=row['packet_time_ms']
            previous['next_gap_ms']=row['packet_time_ms']-previous['packet_time_ms']
        rows.append(row)
        by_serial[serial]=row
    for row in rows:
        # Mirrors the current renderer's math for the diagnostic only, even
        # though a historical reference implementation is still needed.
        # A looping command has no finite lifetime in this simplified model.
        frame_count=max(1,row['frame_count'])
        tick_units=max(1,row['packet_delay'])
        modeled_duration=None if row['loop'] else frame_count*max(1,row['repeats'])*assumed_tick_ms*tick_units
        next_gap=row.get('next_gap_ms')
        preempted=(modeled_duration is not None and next_gap is not None and next_gap<modeled_duration)
        row.update(
            modeled_tick_ms_PROVISIONAL=assumed_tick_ms,
            modeled_duration_ms_PROVISIONAL=modeled_duration,
            next_command_ms=row.get('next_command_ms'),
            next_gap_ms=next_gap,
            preempted_under_model=int(preempted),
            note='Packet fields factual; timing model provisional; delay 0 and 1 currently treated equally',
        )
    delays=Counter(x['packet_delay'] for x in rows)
    intervals=[x['next_gap_ms'] for x in rows if x['next_gap_ms'] is not None]
    summary={
        'commands':len(rows),
        'unique_mobiles':len({x['serial'] for x in rows}),
        'raw_delay_values':dict(sorted(delays.items())),
        'frame_counts':dict(sorted(Counter(x['frame_count'] for x in rows).items())),
        'repeat_values':dict(sorted(Counter(x['repeats'] for x in rows).items())),
        'mapped_action_commands':sum(x['mapping'].startswith('Anim') for x in rows),
        'unresolved_body_actions':sum(x['group'] is None for x in rows),
        'with_later_action_same_mobile':len(intervals),
        'median_same_mobile_action_gap_ms':statistics.median(intervals) if intervals else None,
        'preempted_under_provisional_model':sum(x['preempted_under_model'] for x in rows),
        'provisional_tick_ms':assumed_tick_ms,
        'renderer_delay_field_ambiguity':'0 and 1 treated identically by current prototype; requires old-client validation',
        'important_warning':'Action timestamps and packet fields are verified from RPV; modeled durations and interruption labels are not historical proof. This audit does not alter playback.',
    }
    return rows,summary


def write_audit(rpv:Path,assets:Path,outdir:Path):
    info,commands=collect_commands(rpv,assets)
    rows,summary=analyze_commands(commands)
    summary['recording_duration_ms']=info['duration_ms']
    outdir=Path(outdir);outdir.mkdir(parents=True,exist_ok=True)
    with (outdir/'animation_timing_events.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]) if rows else [])
        if rows:w.writeheader();w.writerows(rows)
    (outdir/'animation_timing_summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    return summary

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Audit RPV animation timing without modifying or guessing historical playback')
    p.add_argument('rpv',type=Path);p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(write_audit(a.rpv,a.assets,a.out),indent=2))
