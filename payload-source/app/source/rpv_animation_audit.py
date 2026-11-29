#!/usr/bin/env python3
"""Export reproducible, per-event evidence for historical animation research."""
from __future__ import annotations
import argparse,csv,json
from pathlib import Path
from collections import Counter
from rpv_inspector import inspect,parse_events
from rpv_historical_animation import decode_animation_command


def audit(rpv:Path,output_dir:Path):
    info=inspect(rpv); parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete']:
        raise ValueError('RPV must have valid checksum and complete event parse')
    output_dir.mkdir(parents=True,exist_ok=True)
    rows=[];actions=Counter();frame_counts=Counter();delays=Counter()
    running=Counter();distinct_serials=set()
    for event in parsed['events']:
        off=event['raw_offset'];pkt=info['raw'][off:off+event['packet_size']]
        if pkt[0]==0x6E and len(pkt)==14:
            cmd=decode_animation_command(pkt,event['time_ms'])
            rows.append({'time_ms':cmd.start_ms,'serial_hex':f'{cmd.serial:08X}',
                         'action':cmd.raw_action,'frame_count':cmd.frame_count,'repeats':cmd.repeats,
                         'backwards':int(cmd.backwards),'loop':int(cmd.loop),'delay':cmd.delay,
                         'group_mapped':int(cmd.raw_action<=34)})
            actions[cmd.raw_action]+=1;frame_counts[cmd.frame_count]+=1;delays[cmd.delay]+=1
            distinct_serials.add(cmd.serial)
        elif pkt[0] in (0x77,0x78,0x97):
            k={0x77:12,0x78:14,0x97:1}[pkt[0]]
            if len(pkt)>k:
                running['run_flag_on' if pkt[k]&0x80 else 'run_flag_off']+=1
    with (output_dir/'animation_packets.csv').open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=['time_ms','serial_hex','action','frame_count','repeats',
                                            'backwards','loop','delay','group_mapped'])
        writer.writeheader();writer.writerows(rows)
    report={'rpv_file':rpv.name,'duration_ms':info['duration_ms'],
            'animation_events':len(rows), 'tracked_serials':len(distinct_serials),
            'supported_direct_action_packets':sum(x['group_mapped'] for x in rows),
            'unmapped_high_action_packets':sum(not x['group_mapped'] for x in rows),
            'action_frequency':{str(k):v for k,v in actions.most_common()},
            'frame_count_frequency':dict(frame_counts),
            'delay_frequency':dict(delays),
            'recorded_movement_flags':dict(running),
            'qualification':'0x6E fields are preserved; exact historical frame tick and high action translation remain unverified.'}
    (output_dir/'animation_audit.json').write_text(json.dumps(report,indent=2))
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('rpv',type=Path)
    parser.add_argument('--output-dir',type=Path,default=Path('animation_audit'))
    a=parser.parse_args();print(json.dumps(audit(a.rpv,a.output_dir),indent=2))
