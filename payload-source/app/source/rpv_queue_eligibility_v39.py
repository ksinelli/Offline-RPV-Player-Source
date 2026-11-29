#!/usr/bin/env python3
"""Optimistic model for queued 0x97 versus an active 0x6E animation.

An 0x97 packet ENQUEUES a step. The original client's 76ms gate is a
threshold, not a guarantee that the queue is consumed. Explore 62 possible
idealized animation-clock epochs times 76 idealized movement-clock epochs.
Never use the resulting bounds to automatically preempt rendered sprites.
"""
from __future__ import annotations
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
from rpv_inspector import inspect,parse_events
from rpv_animation_phase_envelope_v38 import build_event_stream
from rpv_historical_animation import _command_frame

ANIMATION_PERIOD=62
MOVEMENT_PERIOD=76


def next_eligible_tick(t:int,epoch:int,period:int=MOVEMENT_PERIOD)->int:
    """First periodic update at/after enqueue, for an idealized fixed phase.

    Allow a zero-delay tick. This is an optimistic bound, not a prediction of
    the historical client, where exact packet-vs-scheduler ordering is unknown.
    """
    if not isinstance(t,int) or t<0: raise ValueError('timestamp must be a nonnegative integer')
    if not isinstance(period,int) or period<1: raise ValueError('period must be positive')
    if not isinstance(epoch,int) or not 0<=epoch<period: raise ValueError('epoch must be in [0, period)')
    return t + (epoch - t) % period


def collect_forced_step_windows(stream:list)->dict:
    """Collect *all* 0x97 enqueues while a command is the most recent one.

    Preserve command replacement/deletion limits rather than treating the
    first candidate enqueue as a guaranteed interruption.
    """
    active={}
    commands={}
    for kind,serial,index,t,cmd,source in stream:
        if kind=='command':
            if serial in active:
                commands[active[serial]]['end_ms']=t
                commands[active[serial]]['end_reason']='replaced_by_new_0x6e'
            commands[index]={'index':index,'cmd':cmd,'start_ms':t,'serial':serial,
                             'end_ms':None,'end_reason':None,'enqueues':[],
                             'intervening_0x77_packets':0}
            active[serial]=index
        elif kind=='delete':
            if serial in active:
                w=commands[active.pop(serial)]
                w['end_ms']=t
                w['end_reason']='mobile_deleted'
        elif kind=='movement' and serial in active:
            w=commands[active[serial]]
            if source=='0x97_forced_step_queued':
                w['enqueues'].append({'packet_index':index,'time_ms':t,
                                      'preceding_0x77_count':w['intervening_0x77_packets']})
            elif source.startswith('0x77'):
                w['intervening_0x77_packets']+=1
    return commands


def _qualifying_enqueue(window:dict, animation_epoch:int, movement_epoch:int):
    cmd=window['cmd']; stop=window['end_ms']
    for enqueue in window['enqueues']:
        arrive=enqueue['time_ms']
        if _command_frame(cmd,arrive,max(1,cmd.frame_count),epoch_ms=animation_epoch) is None:
            continue
        consume=next_eligible_tick(arrive,movement_epoch)
        if stop is not None and consume>=stop:
            continue
        if _command_frame(cmd,consume,max(1,cmd.frame_count),epoch_ms=animation_epoch) is not None:
            return {'animation_packet_index':window['index'],
                    'enqueue_packet_index':enqueue['packet_index'],
                    'enqueue_time_ms':arrive,
                    'earliest_modeled_consumer_time_ms':consume,
                    'modeled_queue_wait_ms':consume-arrive,
                    'preceding_0x77_count':enqueue['preceding_0x77_count']}
    return None


def analyze(info:dict,parsed:dict)->dict:
    stream,meta=build_event_stream(info,parsed)  # checksum + completeness checked here
    windows=collect_forced_step_windows(stream)
    with_enqueue={idx:w for idx,w in windows.items() if w['enqueues']}
    phase_pair_counts=[]
    by_command=collections.Counter()
    first_hit={}
    for a_phase in range(ANIMATION_PERIOD):
        for m_phase in range(MOVEMENT_PERIOD):
            count=0
            for idx,window in with_enqueue.items():
                hit=_qualifying_enqueue(window,a_phase,m_phase)
                if hit is None:continue
                count+=1
                by_command[idx]+=1
                if idx not in first_hit:
                    first_hit[idx]={**hit,'animation_epoch_ms':a_phase,'movement_epoch_ms':m_phase}
            phase_pair_counts.append({'animation_epoch_ms':a_phase,
                                      'movement_epoch_ms':m_phase,
                                      'optimistic_candidate_commands':count})
    combos=ANIMATION_PERIOD*MOVEMENT_PERIOD
    stable=sum(n==combos for n in by_command.values())
    sensitive=sum(0<n<combos for n in by_command.values())
    examples=[]
    for idx in sorted(by_command):
        w=with_enqueue[idx]
        examples.append({**first_hit[idx],
                         'mobile_serial':f"0x{w['serial']:08X}",
                         'command_time_ms':w['start_ms'],
                         'action':w['cmd'].raw_action,'delay':w['cmd'].delay,
                         'enqueues_in_window':len(w['enqueues']),
                         'qualifying_phase_pairs':by_command[idx],
                         'total_phase_pairs':combos,
                         'all_modeled_phase_pairs':by_command[idx]==combos})
    counts=[x['optimistic_candidate_commands'] for x in phase_pair_counts]
    return {'rpv_filename':Path(info['file']).name,
            'rpv_sha256':hashlib.sha256(Path(info['file']).read_bytes()).hexdigest(),
            'packet_count':len(parsed['events']),
            'animation_command_count':meta['counts'].get('commands',0),
            'animation_period_ms':ANIMATION_PERIOD,
            'movement_period_ms':MOVEMENT_PERIOD,
            'phase_pairs_tested':combos,
            'animation_commands_with_any_0x97_enqueue_before_next_command_or_deletion':len(with_enqueue),
            'optimistic_candidate_range':{'minimum':min(counts),'maximum':max(counts)},
            'optimistic_candidates_in_every_modeled_phase_pair':stable,
            'optimistic_candidates_in_some_but_not_all_phase_pairs':sensitive,
            'optimistic_candidates_in_any_phase_pair':len(by_command),
            'phase_zero_both_clocks_candidates':phase_pair_counts[0]['optimistic_candidate_commands'],
            'candidate_commands':examples,
            'per_phase_pair':phase_pair_counts,
            'limits':[
                'These are optimistic *earliest eligible update* overlaps, not confirmed movement consumption or animation preemption.',
                'A 76ms scheduling threshold in a Windows game loop does not guarantee a periodic 76ms timer.',
                'Real scheduler phase, jitter, queue head/slot validity, blocked state and active-animation flag are absent from an RPV.',
                'A previous 0x77 mobile update might already have interrupted the command; the model does not assert whether it did.',
                'Zero wait is allowed in the model to avoid excluding same-timestamp possibilities when packet and scheduler order is not preserved.',
                'If another 0x6E for that mobile or deletion occurs by the idealized consumer tick, the earlier command is treated as superseded.',
                'The standalone analysis never mutates renderer source or exported video.',
            ]}


def write_outputs(result:dict,out:Path)->None:
    out.mkdir(parents=True,exist_ok=True)
    (out/'queue_eligibility_v39.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    cols=['animation_packet_index','mobile_serial','command_time_ms','action','delay','enqueue_packet_index',
          'enqueue_time_ms','earliest_modeled_consumer_time_ms','modeled_queue_wait_ms','preceding_0x77_count',
          'animation_epoch_ms','movement_epoch_ms','enqueues_in_window','qualifying_phase_pairs','total_phase_pairs','all_modeled_phase_pairs']
    with (out/'queue_eligibility_candidates_v39.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=cols);w.writeheader()
        for c in result['candidate_commands']:w.writerow({k:c[k] for k in cols})
    with (out/'phase_pair_counts_v39.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=['animation_epoch_ms','movement_epoch_ms','optimistic_candidate_commands'])
        w.writeheader();w.writerows(result['per_phase_pair'])
    lines=['# v0.39 — Optimistic queued-step eligibility bounds','',
          f"Recording: `{result['rpv_filename']}`. {result['packet_count']:,} packets; {result['animation_command_count']:,} explicit animation commands.",'',
          '| Measurement | Count |','|---|---:|',
          f"| 0x6E commands with 0x97 enqueues before command replacement/deletion | {result['animation_commands_with_any_0x97_enqueue_before_next_command_or_deletion']} |",
          f"| Explored 62 × 76 idealized phase pairs | {result['phase_pairs_tested']:,} |",
          f"| Optimistic overlap count, minimum to maximum | {result['optimistic_candidate_range']['minimum']}–{result['optimistic_candidate_range']['maximum']} |",
          f"| Overlap in every idealized phase pair | {result['optimistic_candidates_in_every_modeled_phase_pair']} |",
          f"| Overlap in some but not all phase pairs | {result['optimistic_candidates_in_some_but_not_all_phase_pairs']} |",
          f"| Overlap in at least one phase pair | {result['optimistic_candidates_in_any_phase_pair']} |",
          '', '**These counts are not confirmed historical interruptions.** A gate becoming eligible is not proof the consumer ran or cleared an animation.',
          '', '## Limitations','']
    lines+=['- '+s for s in result['limits']]
    lines+=['','## First ten possible events','','| Command (ms) | Enqueue (ms) | Optimistic eligible (ms) | Phase pairs |','|---:|---:|---:|---:|']
    for c in result['candidate_commands'][:10]:
        lines.append(f"| {c['command_time_ms']} | {c['enqueue_time_ms']} | {c['earliest_modeled_consumer_time_ms']} | {c['qualifying_phase_pairs']:,}/{c['total_phase_pairs']:,} |")
    (out/'queue_eligibility_v39.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('rpv',type=Path)
    ap.add_argument('--out',type=Path,default=Path('analysis/queue_eligibility_v39'))
    args=ap.parse_args(argv)
    info=inspect(args.rpv);res=analyze(info,parse_events(info));write_outputs(res,args.out)
    print(json.dumps({k:v for k,v in res.items() if k not in ('candidate_commands','per_phase_pair')},indent=2))
    return 0
if __name__=='__main__': raise SystemExit(main())
