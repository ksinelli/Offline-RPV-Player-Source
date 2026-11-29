#!/usr/bin/env python3
"""Sensitivity of v0.37 *candidate* preemptions to unknown 62ms clock phase.

The true UO 5.0.8.3 clock phase and its OS scheduling jitter are not in an
RPV. This audits all integer epochs [0, 61] of the current *modeled* 62ms
clock. A candidate is NOT proof that the client actually interrupted a sprite.
No animation, movement, client or encoder code is modified by this tool.
"""
from __future__ import annotations
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
from rpv_inspector import inspect, parse_events
from offline_rpv import WorldState,be32
from rpv_historical_animation import decode_animation_command, _command_frame
from rpv_animation_preemption_candidates_v37 import classify_position_event

TICK_MS=62


def build_event_stream(info:dict, parsed:dict)->tuple[list,dict]:
    """Parse state once; defer all 62 possible clock epochs until afterward."""
    if not info.get('md5_valid') or not parsed.get('complete') or parsed.get('error'):
        raise ValueError('RPV checksum or packet decoding failed')
    state=WorldState(info['world'])
    stream=[]; stats=collections.Counter(); anims={}
    for index,e in enumerate(parsed['events']):
        p=info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]
        t=e['time_ms'];kind=p[0]
        if kind==0x6e and len(p)==14:
            cmd=decode_animation_command(p,t)
            stream.append(('command',cmd.serial,index,t,cmd,None))
            anims[index]=cmd
            stats['commands']+=1
        elif kind in (0x77,0x97,0x78,0x20):
            cl=classify_position_event(p,state)
            if cl:
                serial,source=cl
                stream.append(('movement',serial,index,t,None,source))
                stats[source]+=1
        elif kind==0x1d and len(p)==5:
            stream.append(('delete',be32(p,1),index,t,None,None))
        state.apply(p,t)
    return stream, {'counts':dict(stats), 'commands':anims}


def phase_candidates(stream:list,epoch_ms:int,tick_ms:int=TICK_MS)->dict:
    if not isinstance(epoch_ms,int) or not 0<=epoch_ms<tick_ms:
        raise ValueError('epoch must be an integer in [0, tick_ms)')
    active={}; hits={}; all_hits=[]
    for kind,serial,index,t,cmd,source in stream:
        if kind=='command':
            active[serial]=(index,cmd)
        elif kind=='delete':
            active.pop(serial,None)
        elif kind=='movement' and serial in active:
            cmd_index,cur=active[serial]
            if _command_frame(cur,t,max(1,cur.frame_count),tick_ms=tick_ms,epoch_ms=epoch_ms) is not None:
                hit={'animation_packet_index':cmd_index,
                     'animation_time_ms':cur.start_ms,
                     'mobile_serial':f'0x{serial:08X}',
                     'action':cur.raw_action,
                     'movement_packet_index':index,'movement_time_ms':t,
                     'candidate_source':source,'delay':cur.delay}
                hits[cmd_index]=hit
                all_hits.append(hit)
                active.pop(serial,None)
    return hits


def analyze_phase_envelope(info:dict,parsed:dict,tick_ms:int=TICK_MS)->dict:
    if tick_ms!=TICK_MS: raise ValueError('Only the client-verified 62 ms model is supported')
    stream,meta=build_event_stream(info,parsed)
    per_phase=[];hits_by_command=collections.defaultdict(dict)
    for epoch in range(tick_ms):
        hits=phase_candidates(stream,epoch,tick_ms)
        per_phase.append({'epoch_ms':epoch,'candidate_count':len(hits),
                          '0x77_candidates':sum(h['candidate_source'].startswith('0x77') for h in hits.values()),
                          '0x97_candidates':sum(h['candidate_source'].startswith('0x97') for h in hits.values())})
        for key,hit in hits.items():hits_by_command[key][epoch]=hit
    stable=[];sensitive=[];any_count=len(hits_by_command)
    for idx,epochs in sorted(hits_by_command.items()):
        example=epochs[min(epochs)]
        unique_sources=sorted(set(h['candidate_source'] for h in epochs.values()))
        unique_packets=sorted(set(h['movement_packet_index'] for h in epochs.values()))
        entry={**example,
               'phases_with_candidate':len(epochs),
               'phases_without_candidate':tick_ms-len(epochs),
               'candidate_epoch_ms':sorted(epochs),
               'candidate_packet_indices':unique_packets,
               'possible_sources':unique_sources,
               'always_candidate':len(epochs)==tick_ms,
               'same_movement_packet_in_all_phases':len(unique_packets)==1,
              }
        (stable if entry['always_candidate'] else sensitive).append(entry)
    stable_by_packet=dict(sorted(collections.Counter(c['candidate_source'] for c in stable).items()))
    sensitive_by_packet=dict(sorted(collections.Counter(c['candidate_source'] for c in sensitive).items()))
    result={
        'source_rpv':Path(info['file']).name,
        'rpv_sha256':hashlib.sha256(Path(info['file']).read_bytes()).hexdigest(),
        'modeled_tick_ms':tick_ms,
        'tested_integer_clock_epochs_ms':list(range(tick_ms)),
        'parsed_packets':len(parsed['events']),
        'animation_commands':meta['counts'].get('commands',0),
        'movement_events_examined':{k:v for k,v in meta['counts'].items() if k!='commands'},
        'phase_zero_candidate_count':per_phase[0]['candidate_count'],
        'candidate_range_across_phases':{'minimum':min(p['candidate_count'] for p in per_phase),
                                        'maximum':max(p['candidate_count'] for p in per_phase)},
        'commands_with_candidate_in_every_phase':len(stable),
        'stable_candidates_by_packet':stable_by_packet,
        'phase_sensitive_candidates_by_packet':sensitive_by_packet,
        'commands_with_candidate_in_some_not_all_phases':len(sensitive),
        'commands_with_candidate_in_any_phase':any_count,
        'commands_without_candidate_in_any_phase':meta['counts'].get('commands',0)-any_count,
        'stable_candidates':stable,'phase_sensitive_candidates':sensitive,
        'per_phase_summary':per_phase,
        'limits':[
            'Only 62 idealized integer clock epochs are explored; real scheduler jitter and client state are not reconstructed.',
            'A phase-stable packet overlap is still NOT a confirmed historical animation interruption.',
            'The 0x97 packet enqueues movement; its actual consume/visual update time is absent from the recording.',
            'The 0x77 packet update may not execute the checked original-client interruption branch.',
            'The model uses recorded packet arrival times, not a reconstructed client render-frame timeline.',
            'No change to encoded video or real-time playback is implied.',
        ],
    }
    return result


def write_outputs(result:dict,output:Path)->None:
    output.mkdir(parents=True,exist_ok=True)
    (output/'phase_envelope_v38.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    with (output/'phase_counts_v38.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=['epoch_ms','candidate_count','0x77_candidates','0x97_candidates'])
        w.writeheader();w.writerows(result['per_phase_summary'])
    with (output/'phase_sensitive_events_v38.csv').open('w',newline='',encoding='utf-8') as f:
        cols=['animation_packet_index','animation_time_ms','mobile_serial','action','delay',
              'movement_packet_index','movement_time_ms','candidate_source','phases_with_candidate',
              'phases_without_candidate','candidate_packet_indices','possible_sources']
        w=csv.DictWriter(f,fieldnames=cols);w.writeheader()
        for x in result['phase_sensitive_candidates']:
            w.writerow({k:json.dumps(x[k]) if isinstance(x.get(k),list) else x.get(k) for k in cols})
    lines=['# v0.38: 62-phase sensitivity of animation/movement overlap candidates','',
           f"RPV: `{result['source_rpv']}` — {result['parsed_packets']:,} packets and {result['animation_commands']:,} animation commands.",'',
           f"- With phase 0, **{result['per_phase_summary'][0]['candidate_count']}** candidates (baseline v0.37).",
           f"- Candidate count across 62 modeled phases: **{result['candidate_range_across_phases']['minimum']} to {result['candidate_range_across_phases']['maximum']}**.",
           f"- Candidates in **every** modeled phase: **{result['commands_with_candidate_in_every_phase']}**.",
           f"- Candidate in **some but not all** modeled phases: **{result['commands_with_candidate_in_some_not_all_phases']}**.",
           f"- Candidate in **any** modeled phase: **{result['commands_with_candidate_in_any_phase']}**.",'',
           'A phase-stable candidate is *only* a stable packet-time overlap against the modeled 62 ms scheduler. It is not a confirmed animation interruption.',
           '', '## Per-phase counts','', '| Epoch (ms) | Total | `0x77` | `0x97` |', '|---:|---:|---:|---:|']
    for row in result['per_phase_summary']:
        lines.append(f"| {row['epoch_ms']} | {row['candidate_count']} | {row['0x77_candidates']} | {row['0x97_candidates']} |")
    lines.extend(['','## Interpretation limits','']+['- '+x for x in result['limits']])
    (output/'phase_envelope_v38.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path)
    p.add_argument('--out',type=Path,default=Path('analysis/phase_envelope_v38'))
    args=p.parse_args(argv)
    info=inspect(args.rpv)
    result=analyze_phase_envelope(info,parse_events(info))
    write_outputs(result,args.out)
    print(json.dumps({k:v for k,v in result.items() if k not in ('stable_candidates','phase_sensitive_candidates','per_phase_summary','tested_integer_clock_epochs_ms')},indent=2))
    return 0

if __name__=='__main__': raise SystemExit(main())
