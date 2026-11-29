#!/usr/bin/env python3
"""Identify *candidate* animation interruptions in a historical Razor RPV.

Original client code can interrupt active character animations while processing
movement. However an RPV omits the client queue phase. This tool only finds
packet-time overlap with an animation modeled using the v0.29 clock; it never
changes renderer visuals or asserts these overlaps were actually interrupted.
"""
from __future__ import annotations
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path

from rpv_inspector import inspect,parse_events
from offline_rpv import WorldState,be16,be32,signed8
from rpv_historical_animation import decode_animation_command,_command_frame


def active_in_model(cmd, now_ms:int)->bool:
    return _command_frame(cmd,now_ms,max(1,cmd.frame_count)) is not None


def classify_position_event(packet:bytes, state:WorldState):
    """(serial,kind) only when network data establishes a step-like change.

    0x77 body movement: classify only an existing mobile with changed XYZ.
    0x97 forced player step: raw command, queue-consumption time unknown.
    0x78 and 0x20 are not steps; explicitly exclude them.
    """
    if len(packet)==17 and packet[0]==0x77:
        serial=be32(packet,1)
        m=state.mobiles.get(serial)
        if m is not None and (m.x,m.y,m.z)!=(be16(packet,7),be16(packet,9),signed8(packet[11])):
            return serial,'0x77_mobile_coordinate_change'
    elif len(packet)==2 and packet[0]==0x97:
        return state.player_serial,'0x97_forced_step_queued'
    return None


def analyze(info:dict, parsed:dict)->dict:
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']:
        raise ValueError('Input RPV checksum or packet parse is incomplete')
    state=WorldState(info['world'])
    commands={};examined=collections.Counter();candidates=[];started=0
    for packet_index,event in enumerate(parsed['events']):
        p=info['raw'][event['raw_offset']:event['raw_offset']+event['packet_size']]
        t=event['time_ms'];kind=p[0]
        if kind==0x6e and len(p)==14:
            cmd=decode_animation_command(p,t)
            commands[cmd.serial]=(packet_index,cmd)
            started+=1
        elif kind in (0x77,0x97,0x78,0x20):
            classification=classify_position_event(p,state)
            if classification:
                serial,source=classification
                examined[source]+=1
                current=commands.get(serial)
                if current:
                    starting_index,cmd=current
                    # One candidate (the first observed) per 0x6E command.
                    # The overlap only describes the current deterministic model.
                    if active_in_model(cmd,t):
                        candidates.append({
                            'animation_packet_index':starting_index,
                            'animation_time_ms':cmd.start_ms,
                            'mobile_serial':f'0x{serial:08X}',
                            'action':cmd.raw_action,'frames_requested':cmd.frame_count,
                            'repeats':cmd.repeats,'delay':cmd.delay,
                            'movement_packet_index':packet_index,
                            'movement_time_ms':t,
                            'time_since_command_ms':t-cmd.start_ms,
                            'candidate_source':source,
                            'interpretation':'Packet-time overlap; actual original-client interruption unproven',
                        })
                        commands.pop(serial,None)
        if kind==0x1d and len(p)==5:
            commands.pop(be32(p,1),None)
        state.apply(p,t)
    return {
        'source_rpv':Path(info['file']).name,
        'rpv_sha256':hashlib.sha256(Path(info['file']).read_bytes()).hexdigest(),
        'duration_ms':info['duration_ms'],
        'packets_parsed':len(parsed['events']),
        'animation_commands':started,
        'movement_packets_examined':dict(examined),
        'first_candidate_interruptions':len(candidates),
        'candidates_by_packet':dict(collections.Counter(c['candidate_source'] for c in candidates)),
        'candidates':candidates,
        'interpretation_limits':[
            'Original UO client can clear an active animation during queued-movement processing.',
            'RPV packets do not preserve client movement queue phase or frame-update clock phase.',
            'A candidate is a packet-time overlap against the current deterministic v0.29 model, not proven actual interruption.',
            'In particular, a 0x97 packet is queued rather than immediately consumed.',
            'This report does not change the renderer or assert any particular original-client display frame.',
        ],
    }


def write_report(result:dict,out:Path)->None:
    out.mkdir(parents=True,exist_ok=True)
    (out/'animation_preemption_candidates_v37.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    columns=['animation_packet_index','animation_time_ms','mobile_serial','action','frames_requested',
             'repeats','delay','movement_packet_index','movement_time_ms','time_since_command_ms',
             'candidate_source','interpretation']
    with (out/'animation_preemption_candidates_v37.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=columns);w.writeheader();w.writerows(result['candidates'])
    lines=['# v0.37 — Packet-time animation-interruption candidates','',
           f"RPV: `{result['source_rpv']}`; {result['packets_parsed']:,} packets; {result['animation_commands']:,} animation commands.",
           '',f"**{result['first_candidate_interruptions']:,}** commands have a first candidate movement packet during their modeled animation window.",
           '', '| Candidate event kind | Count |','|---|---:|']
    for k,v in sorted(result['candidates_by_packet'].items()):lines.append(f'| `{k}` | {v:,} |')
    lines.extend(['','## What this does and does not establish','']+['- '+x for x in result['interpretation_limits']])
    lines.extend(['','## First ten candidates','',
                  '| Command at (ms) | Mobile | Action | Subsequent packet (ms) | Source |',
                  '|---:|---|---:|---:|---|'])
    for c in result['candidates'][:10]:
        lines.append(f"| {c['animation_time_ms']} | `{c['mobile_serial']}` | {c['action']} | {c['movement_time_ms']} | `{c['candidate_source']}` |")
    (out/'animation_preemption_candidates_v37.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path);p.add_argument('--out',type=Path,default=Path('analysis/preemption_candidates_v37'))
    a=p.parse_args(argv)
    info=inspect(a.rpv);parsed=parse_events(info);result=analyze(info,parsed)
    write_report(result,a.out)
    print(json.dumps({k:v for k,v in result.items() if k!='candidates'},indent=2))
    return 0

if __name__=='__main__':raise SystemExit(main())
