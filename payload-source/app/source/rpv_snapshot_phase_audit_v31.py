#!/usr/bin/env python3
"""Audit visual movement-phase contamination by 0x78 incoming mobile snapshots.

An incoming 0x78 packet is a baseline/re-entry snapshot, not itself evidence
of a walking stride. This tool measures cases that a naive position-difference
implementation would classify as a step. It does NOT infer real sprite speed.
"""
from __future__ import annotations
import argparse
import collections
import csv
import json
from pathlib import Path
from rpv_inspector import inspect,parse_events
from offline_rpv import WorldState,be16,be32,signed8


def audit_rpv(rpv:Path)->dict:
    info=inspect(rpv)
    if not info['md5_valid']:raise ValueError('RPV failed MD5 checksum')
    parsed=parse_events(info)
    if not parsed['complete'] or parsed['error']:raise ValueError('RPV packet parsing incomplete')
    state=WorldState(info['world'])
    counts=collections.Counter();rows=[]
    for event in parsed['events']:
        raw=info['raw'][event['raw_offset']:event['raw_offset']+event['packet_size']]
        t=event['time_ms']
        if raw[0]==0x78:
            serial=be32(raw,3)
            existing=state.mobiles.get(serial)
            xyz=(be16(raw,9),be16(raw,11),signed8(raw[13]))
            old_xyz=(existing.x,existing.y,existing.z) if existing else (0,0,0)
            old_phase=existing.last_move_ms if existing else -100000
            changed=xyz!=old_xyz
            kind='new_mobile' if existing is None else 'existing_mobile_reposition' if changed else 'unchanged_snapshot'
            # Previous behavior: assign_mobile_position() stamped any changed
            # position as a walking step, including snapshots and re-entries.
            if changed:counts['previously_false_walk_phase']+=1
            if existing and changed and 0<=t-old_phase<400:counts['reposition_while_prior_move_recent']+=1
            counts[kind]+=1
            rows.append({'time_ms':t,'serial':f'0x{serial:08X}', 'category':kind,
                         'old_x':old_xyz[0],'old_y':old_xyz[1],'old_z':old_xyz[2],
                         'new_x':xyz[0],'new_y':xyz[1],'new_z':xyz[2],
                         'would_have_been_marked_step_v30':changed,
                         'previous_move_ms':old_phase})
        state.apply(raw,t)
    counts['0x78_total']=len(rows)
    return {'rpv':rpv.name,'duration_ms':info['duration_ms'],
            'total_packets':len(parsed['events']),
            'counts':dict(sorted(counts.items())), 'rows':rows,
            'interpretation':'0x78 incoming mobile packets do not prove walking; no inferred sprite FPS or movement smoothing'}


def save(result:dict,out:Path):
    out.mkdir(parents=True,exist_ok=True)
    (out/'snapshot_phase_v31.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    with (out/'snapshot_phase_v31.csv').open('w',newline='',encoding='utf-8') as f:
        if result['rows']:
            writer=csv.DictWriter(f,fieldnames=list(result['rows'][0]));writer.writeheader();writer.writerows(result['rows'])
    c=result['counts']
    md=f'''# 0x78 snapshot / false locomotion phase audit (v0.31)

Recording: `{result['rpv']}`, {result['total_packets']:,} packets.

| Incoming mobile event | Count |
|---|---:|
| Total `0x78` snapshots | {c.get('0x78_total',0):,} |
| Newly introduced character | {c.get('new_mobile',0):,} |
| Existing character position corrected | {c.get('existing_mobile_reposition',0):,} |
| No coordinate change | {c.get('unchanged_snapshot',0):,} |
| Previously (v0.30) falsely stamped as walking step | {c.get('previously_false_walk_phase',0):,} |
| Repositions near a previously recorded step | {c.get('reposition_while_prior_move_recent',0):,} |

**Correction:** A `0x78` snapshot updates game coordinates immediately but does not start a new walking/running pose. On a coordinate correction, any pre-existing fallback pose timestamp is invalidated; an identical snapshot preserves it. Real `0x77` / `0x97` movement updates still mark movement. This changes only the provisional fallback walking-pose state; explicit `0x6E` action timing, 62-ms scheduling, world coordinates, and output encoding are unaffected.

**Caution:** The count is false *step attribution* relative to packet semantics; it is NOT proof of how many frames were visibly wrong in the live client. Client walking/running sprite timing remains unverified.
'''
    (out/'snapshot_phase_v31.md').write_text(md,encoding='utf-8')


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('rpv',type=Path);ap.add_argument('--out',type=Path,default=Path('analysis/snapshot_phase_v31'))
    args=ap.parse_args(argv)
    result=audit_rpv(args.rpv);save(result,args.out)
    print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2))
    return 0
if __name__=='__main__':raise SystemExit(main())
