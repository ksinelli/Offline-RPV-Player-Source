#!/usr/bin/env python3
"""Audit *recorded* Razor 0x6E animation command metadata; no timing guesses.

Packet 0x6E stores a one-byte delay control, not a measured duration in ms.
This module intentionally avoids equating it to frame duration or main-loop
scheduler thresholds. Interarrival gaps between commands are *observed packet*
gaps, NOT animation lifetimes or frame delays.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
from statistics import median

from rpv_inspector import inspect, parse_events
from rpv_historical_animation import AnimationCommand, decode_animation_command


def collect_commands(info: dict, events: list[dict]) -> list[AnimationCommand]:
    """Read packet bodies using verified RPV raw offsets in recording order."""
    raw = info['raw']
    result=[]
    for event in events:
        if event['packet_id'] != '0x6E':
            continue
        pos = event['raw_offset']; length = event['packet_size']
        result.append(decode_animation_command(raw[pos:pos+length], event['time_ms']))
    return result


def profile_commands(commands: list[AnimationCommand]) -> dict:
    """A deterministic packet-data profile with no inferred sprite clock."""
    records = []
    last_by_serial: dict[int, tuple[int, int]] = {}
    next_ms=[None]*len(commands)
    # Use the order in the recording to handle same-timestamp commands.
    for i in range(len(commands)-1,-1,-1):
        cmd=commands[i]
        old = last_by_serial.get(cmd.serial)
        if old is not None:
            next_ms[i] = commands[old[1]].start_ms - cmd.start_ms
        last_by_serial[cmd.serial] = (cmd.start_ms,i)
    delays=Counter();frames=Counter(); combos=Counter(); actions=Counter(); serials=set()
    for i,cmd in enumerate(commands):
        if cmd.delay < 0 or cmd.delay > 255:
            raise ValueError('Invalid 0x6E delay field')
        delays[cmd.delay]+=1
        frames[(cmd.delay, cmd.frame_count)]+=1
        combos[(cmd.raw_action, cmd.delay, cmd.frame_count)]+=1
        actions[cmd.raw_action]+=1;serials.add(cmd.serial)
        records.append({
            'time_ms':cmd.start_ms,'serial_hex':f'0x{cmd.serial:08X}',
            'raw_action':cmd.raw_action,'frame_count':cmd.frame_count,
            'repeat_count':cmd.repeats,'reverse':int(cmd.backwards),
            'loop':int(cmd.loop),'delay_field':cmd.delay,
            'next_command_gap_same_serial_ms':next_ms[i],
        })
    gaps = defaultdict(list)
    for cmd, gap in zip(commands,next_ms):
        if gap is not None:
            gaps[cmd.delay].append(gap)
    return {
        'summary': {
            'total_0x6e_commands':len(commands),
            'unique_character_serials':len(serials),
            'delay_field_counts':dict(sorted((str(k),v) for k,v in delays.items())),
            'requested_frames_by_delay':[
                {'delay_field':d,'frame_count':n,'commands':v}
                for (d,n),v in sorted(frames.items())],
            'actions_by_delay_and_frame_count':[
                {'raw_action':a,'delay_field':d,'frame_count':n,'commands':v}
                for (a,d,n),v in sorted(combos.items(),key=lambda x:(-x[1],x[0]))],
            'action_counts':[{ 'raw_action':a,'commands':count }
                             for a,count in sorted(actions.items(),key=lambda x:(-x[1],x[0]))],
            'same_serial_next_command_gap_ms_by_delay':[
                {'delay_field':d,'observed_pairs':len(g),
                 'minimum_ms':min(g),'median_ms':median(g),'maximum_ms':max(g)}
                for d,g in sorted(gaps.items()) if g],
        },
        'events':records,
        'interpretation': [
            'Delay is preserved exactly as sent in the 0x6E packet; this audit makes no claim about milliseconds per sprite frame.',
            'Requested frame_count is a packet input, not necessarily the number of physical animation sprites.',
            'Next-command gap measures time until another 0x6E for the SAME serial, not lifetime of an animation.',
            'No changes to playback timing, interpolation, character positions, or output FPS are made here.',
        ],
    }


def profile_file(path: Path) -> dict:
    info=inspect(path)
    parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete']:
        raise ValueError(f'RPV integrity/packet validation failed: {parsed["error"]}')
    out=profile_commands(collect_commands(info,parsed['events']))
    out['source']={'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                   'packet_count':len(parsed['events']), 'duration_header_ms':info['duration_ms']}
    return out


def save_report(report:dict, directory: Path, stem='animation_command_census') -> None:
    directory.mkdir(parents=True,exist_ok=True)
    (directory/f'{stem}.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    rows=report['events']
    fields=['time_ms','serial_hex','raw_action','frame_count','repeat_count',
            'reverse','loop','delay_field','next_command_gap_same_serial_ms']
    with (directory/f'{stem}.csv').open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
    s=report['summary']
    md=[f'# 0x6E animation-command census — {report.get("source",{}).get("file","RPV")}',
        '',f'- Commands: **{s["total_0x6e_commands"]:,}**',
        f'- Character serials: **{s["unique_character_serials"]}**','',
        '## Delay field distribution','', '| Raw delay | Commands |','|---:|---:|']
    md += [f'| {delay} | {n:,} |' for delay,n in s['delay_field_counts'].items()]
    md += ['','## Raw action, delay and frame-count combinations','',
           '| Action | Delay | Frames requested | Commands |','|---:|---:|---:|---:|']
    md += [f'| {r["raw_action"]} | {r["delay_field"]} | {r["frame_count"]} | {r["commands"]} |'
            for r in s['actions_by_delay_and_frame_count']]
    md += ['','## Evidence limitations','']
    md += [f'- {note}' for note in report['interpretation']]
    (directory/f'{stem}.md').write_text('\n'.join(md)+'\n',encoding='utf-8')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path,help='A Razor .RPV recording')
    p.add_argument('--out',type=Path,required=True,help='Directory for CSV/JSON/Markdown')
    p.add_argument('--stem',default='animation_command_census')
    args=p.parse_args()
    report=profile_file(args.rpv)
    save_report(report,args.out,args.stem)
    print(json.dumps(report['summary'],indent=2))

if __name__=='__main__':main()
