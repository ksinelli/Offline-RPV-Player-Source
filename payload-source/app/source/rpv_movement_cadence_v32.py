#!/usr/bin/env python3
"""Audit *recorded* UO movement packet cadence and snapshot-phase resets (v0.32).

This is intentionally a measurement tool, NOT a walking-frame scheduler. In
particular, server packet intervals are not historical animation frame lengths.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
from statistics import median

from offline_rpv import read_snapshot
from rpv_inspector import inspect, parse_events

MOVEMENT_IDS=(0x77,0x20,0x97,0x78)

def _u16(b,n):return int.from_bytes(b[n:n+2], 'big')
def _u32(b,n):return int.from_bytes(b[n:n+4], 'big')
def _s8(x):return x-256 if x>=128 else x
DIRS=((0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1))


def movement_row(t_ms:int,pkt:bytes,player_serial:int,positions:dict[int,tuple[int,int,int]]):
    """Parse an individual movement-related packet; returns None for others.

    For 0x97, expose the raw byte instead of inferring running from packet gaps.
    A received 0x77 has a direction high bit that may indicate running.
    The 0x20 and 0x78 packets are authoritative position snapshots, not
    evidence of an ordinary walking step; 0x97 carries its own direction byte.
    """
    if not pkt:return None
    kind=pkt[0]
    if kind not in MOVEMENT_IDS:return None
    if kind==0x77:
        if len(pkt)!=17:raise ValueError('bad 0x77 length')
        serial=_u32(pkt,1);pos=(_u16(pkt,7),_u16(pkt,9),_s8(pkt[11]));direction=pkt[12]
        source='mobile_moving';flag_source='packet_direction_bit7'
    elif kind==0x20:
        if len(pkt)!=19:raise ValueError('bad 0x20 length')
        serial=_u32(pkt,1);pos=(_u16(pkt,11),_u16(pkt,13),_s8(pkt[18]));direction=pkt[17]
        source='player_state_snapshot';flag_source='not_a_step'
    elif kind==0x78:
        if len(pkt)<23 or _u16(pkt,1)!=len(pkt):raise ValueError('bad 0x78 length')
        serial=_u32(pkt,3);pos=(_u16(pkt,9),_u16(pkt,11),_s8(pkt[13]));direction=pkt[14]
        source='incoming_mobile_snapshot';flag_source='not_a_step'
    else:
        if len(pkt)!=2:raise ValueError('bad 0x97 length')
        serial=player_serial;direction=pkt[1]
        before=positions.get(serial)
        if before is None:raise ValueError('player position unavailable for 0x97')
        dx,dy=DIRS[direction&7]
        pos=(before[0]+dx,before[1]+dy,before[2]);source='forced_player_step'
        # The packet byte is preserved. Its high bit is not sufficient by
        # itself to prove the client's running animation behavior in this path.
        flag_source='unverified_0x97_client_path'
    old=positions.get(serial)
    positions[serial]=pos
    displacement=tuple(pos[i]-old[i] for i in range(3)) if old is not None else None
    return {'time_ms':t_ms,'packet_id':f'0x{kind:02X}','serial':f'0x{serial:08X}',
            'source':source,'direction_byte':direction,'direction':direction&7,
            'direction_bit7':bool(direction&0x80),
            'run_flag_source':flag_source,
            'recorded_running': bool(direction&0x80) if kind==0x77 else None,
            'old_xyz':list(old) if old is not None else None,
            'xyz':list(pos),'delta_xyz':list(displacement) if displacement is not None else None,
            'position_changed':old is None or old!=pos,
            'is_observed_step':kind in (0x77,0x97) and old is not None and old!=pos,
            'is_authoritative_reposition':kind in (0x20,0x78) and old is not None and old!=pos,
            'gap_same_serial_ms':None}


def analyze_packets(packets:list[tuple[int,bytes]],player_serial:int,
                    initial_positions:dict[int,tuple[int,int,int]]|None=None)->dict:
    positions=dict(initial_positions or {})
    if player_serial not in positions:raise ValueError('initial player position required')
    last_step:dict[int,int]={}
    rows=[];packet_counts=Counter();step_counts=Counter();run_bits=Counter();
    gaps=defaultdict(list);run_state_gaps=defaultdict(list);global_step_gaps=[]
    step_phase_resets=Counter()
    for t,pkt in packets:
        if pkt and pkt[0]==0x1D and len(pkt)==5:
            # Removed mobiles may subsequently re-enter view as fresh entries.
            # The audit needs the same visibility lifecycle as WorldState.
            serial=_u32(pkt,1)
            if serial!=player_serial:
                positions.pop(serial,None)
                last_step.pop(serial,None)
            continue
        if not pkt or pkt[0] not in MOVEMENT_IDS:continue
        row=movement_row(t,pkt,player_serial,positions)
        rows.append(row)
        packet_counts[row['packet_id']]+=1
        run_bits[(row['packet_id'],'set' if row['direction_bit7'] else 'clear')]+=1
        if row['is_authoritative_reposition']:
            # Do not measure a stride interval across a position correction,
            # which might represent teleportation, resync, or entering view.
            last_step.pop(int(row['serial'],16),None)
            step_phase_resets[row['packet_id']]+=1
        if row['is_observed_step']:
            step_counts[row['packet_id']]+=1
            serial=int(row['serial'],16)
            if serial in last_step:
                gap=t-last_step[serial]
                if gap<0:raise ValueError('packets must be timestamp-ordered')
                row['gap_same_serial_ms']=gap
                gaps[row['packet_id']].append(gap)
                if row['recorded_running'] is not None:
                    run_state_gaps[(row['packet_id'],'running' if row['recorded_running'] else 'walking')].append(gap)
                global_step_gaps.append(gap)
            last_step[serial]=t
    def stats(values):
        if not values:return {'n':0,'min_ms':None,'median_ms':None,'p90_ms':None,'max_ms':None,
                               'zero_ms':0,'at_most_100ms':0,'at_most_200ms':0}
        ordered=sorted(values)
        return {'n':len(ordered),'min_ms':ordered[0], 'median_ms':median(ordered),
                'p90_ms':ordered[min(len(ordered)-1,(len(ordered)*9+9)//10-1)],
                'max_ms':ordered[-1],'zero_ms':sum(x==0 for x in ordered),
                'at_most_100ms':sum(x<=100 for x in ordered),
                'at_most_200ms':sum(x<=200 for x in ordered)}
    return {'packet_counts':dict(sorted(packet_counts.items())),
            'observed_step_counts':dict(sorted(step_counts.items())),
            'authoritative_reposition_counts':dict(sorted(step_phase_resets.items())),
            'direction_bit7_by_packet':{pid:{bit:run_bits[pid,bit] for bit in ('set','clear')}
                                        for pid in sorted(packet_counts)},
            'gap_by_packet':{pid:stats(values) for pid,values in sorted(gaps.items())},
            'gap_by_recorded_run_state':{
                f'{pid}_{state}':stats(values)
                for (pid,state),values in sorted(run_state_gaps.items())},
            'gap_all_observed_steps':stats(global_step_gaps),
            'distinct_serials_with_steps':len(last_step),
            'rows':rows,
            'interpretation':{
                '0x77':'Direction bit7 is captured directly; this is evidence of encoded run state, not the sprite frame duration.',
                '0x20':'Player-state position updates are not observed walking steps. Coordinates remain authoritative; phase is reset on correction.',
                '0x97':'The packet direction byte is retained but its animation behavior is UNVERIFIED; this audit does not use its gap to invent a run flag.',
                '0x78':'Incoming-character snapshots establish positions, not a step interval; corrections reset stride-gap measurement.',
                'timing':'Inter-packet gaps are network/replay observation intervals; they are NOT measured per-sprite frame times.',
                'movement_renderer':'v0.32 corrects 0x20 and 0x78 step attribution; 0x77/0x97 walking/running fallback remains provisional.'}}


def audit_rpv(path:Path)->dict:
    info=inspect(path)
    if not info['md5_valid']:raise ValueError('RPV checksum failed')
    parsed=parse_events(info)
    if not parsed['complete']:raise ValueError('incomplete packet stream: '+str(parsed['error']))
    player,mobiles,_items=read_snapshot(info['world'])
    packets=[(e['time_ms'],info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']])
             for e in parsed['events'] if int(e['packet_id'],16) in (*MOVEMENT_IDS,0x1D)]
    result=analyze_packets(packets,player,{s:(m.x,m.y,m.z) for s,m in mobiles.items()})
    result['source_rpv_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    result['source_rpv_name']=path.name
    result['rpv_duration_ms']=info['duration_ms']
    result['packet_total']=len(parsed['events'])
    return result


def write_report(report:dict,out_dir:Path)->None:
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/'movement_cadence_v32.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    rows=report['rows']
    cols=['time_ms','packet_id','serial','source','direction_byte','direction','direction_bit7',
          'run_flag_source','recorded_running','position_changed','is_observed_step',
          'gap_same_serial_ms','is_authoritative_reposition','old_xyz','xyz','delta_xyz']
    with (out_dir/'movement_events_v32.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=cols)
        w.writeheader()
        for row in rows:w.writerow({k:json.dumps(row[k]) if isinstance(row[k],list) else row[k] for k in cols})
    lines=['# RPV movement-cadence audit v0.32','',
           'This is a packet-observation audit, **not** a client sprite-timing measurement. Changes in 0x20/0x78 packets are snapshots, not observed steps.','',
           f"Recording: `{report.get('source_rpv_name','synthetic')}`",'',
           '| Packet | Observed packets | Position-changing steps | Snapshot repositions | Bit7 set | Bit7 clear |',
           '|---|---:|---:|---:|---:|---:|']
    for k,n in sorted(report['packet_counts'].items()):
        bits=report['direction_bit7_by_packet'][k]
        lines.append(f"| {k} | {n:,} | {report['observed_step_counts'].get(k,0):,} | {report['authoritative_reposition_counts'].get(k,0):,} | {bits['set']:,} | {bits['clear']:,} |")
    lines+=['',f"Distinct moving mobiles: **{report['distinct_serials_with_steps']}**",'','## Interval statistics',
            'Gaps are measured between consecutive observed steps for the same serial, excluding spans across 0x20/0x78 snapshot corrections.','',
            '| Packet | Measured gaps | Median (ms) | P90 (ms) | Zero-ms |',
            '|---|---:|---:|---:|---:|---:|']
    for k,s in sorted(report['gap_by_packet'].items()):
        lines.append(f"| {k} | {s['n']:,} | {s['median_ms']} | {s['p90_ms']} | {s['zero_ms']:,} |")
    lines+=['','### Separately recorded run-bit states',
            'This comparison uses **only** packets where the direction high bit has a validated interpretation, not `0x97`.','',
            '| Packet and recorded state | Measured gaps | Median (ms) | P90 (ms) |',
            '|---|---:|---:|---:|']
    for k,s in sorted(report['gap_by_recorded_run_state'].items()):
        lines.append(f"| {k} | {s['n']:,} | {s['median_ms']} | {s['p90_ms']} |")
    lines+=['','## Limits','',
            '- `0x97` contains no unequivocally verified run-animation timing in this analysis. In this recording its raw direction high bit can be checked in the packet table.',
            '- **No 100 ms, 124 ms or 186 ms walking/running animation clock is established by movement packet gaps.**',
            '- The original 5.0.8.3 client movement pathway still needs independent sprite-clock tracing.',
            '- A 0x20/0x78 coordinate correction interrupts step-gap measurement; this does not imply a visible teleport on every correction.',
            '- Object removals (`0x1D`) are tracked to avoid mistaking subsequent re-entries for ordinary strides.',
            '- The converter still renders packet-sourced positions without artificial between-tile interpolation.','']
    (out_dir/'movement_cadence_v32.md').write_text('\n'.join(lines),encoding='utf-8')


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('rpv',type=Path)
    ap.add_argument('--out',type=Path,default=Path('analysis/movement_cadence_v32'))
    args=ap.parse_args(argv)
    report=audit_rpv(args.rpv);write_report(report,args.out)
    print(json.dumps({k:v for k,v in report.items() if k!='rows'},indent=2))

if __name__=='__main__':main()
