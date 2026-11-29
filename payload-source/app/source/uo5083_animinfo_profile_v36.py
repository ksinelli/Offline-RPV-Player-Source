#!/usr/bin/env python3
"""Profile original UO `animinfo.mul` contents without pretending RPV preserves queue phase.

Version 0.36: keeps file-origin claims distinct from verified byte content. The
unmodified original 5.0.8.3 executable, if supplied, is verified read-only.
No native movement offsets are enabled in the MP4 renderer.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from rpv_inspector import inspect,parse_events
from offline_rpv import WorldState,be32
from uo5083_native_movement_timing_v35 import (
    ANIMINFO_EXPECTED_BYTES,RECORD_COUNT,load_animinfo,queue_step_divisor,
)


def profile(data:bytes, *, original_client:bytes|None=None)->dict:
    """Profile all 1000 stored byte-pairs and their *resolved* client values.

    Source authenticity is ALWAYS unknown without independent file provenance.
    Even MD5 verification of a distinct client executable cannot authenticate
    when the animinfo file was created or whether the 2010 client used it.
    """
    if not isinstance(data,bytes):raise TypeError('raw file bytes required')
    rows=load_animinfo(data)
    raw_counts=Counter((data[i*2],data[i*2+1]) for i in range(RECORD_COUNT))
    resolved_counts=Counter((r.first,r.second) for r in rows)
    fallbacks=sum(r.fell_back_to_client_defaults for r in rows)
    nondefaults=sum((r.first,r.second)!=(4,2) for r in rows)
    report={
        'file_size_bytes':len(data),
        'expected_consumed_bytes':ANIMINFO_EXPECTED_BYTES,
        'trailing_bytes_not_read_by_verified_loader':len(data)-ANIMINFO_EXPECTED_BYTES,
        'sha256':hashlib.sha256(data).hexdigest(),
        'raw_distinct_pair_count':len(raw_counts),
        'raw_pair_histogram':[{'first_unsigned':p[0],'second_unsigned':p[1],'count':n}
                              for p,n in sorted(raw_counts.items(),key=lambda x:(-x[1],x[0]))],
        'resolved_pair_histogram':[{'first':p[0],'second':p[1],'count':n}
                                   for p,n in sorted(resolved_counts.items(),key=lambda x:(-x[1],x[0]))],
        'zero_containing_records_replaced_by_client_defaults':fallbacks,
        'nondefault_resolved_records':nondefaults,
        'all_records_explicit_default_4_2':raw_counts==Counter({(4,2):RECORD_COUNT}),
        'historical_installation_provenance':'unknown; file bytes do not establish whether this file existed in the 2010 recording environment',
        'body_profiles':[],
        'limitations':[
            'A (4,2) pair specifies eligible queue-consumer passes, not sprite animation frames or milliseconds.',
            'The original 76ms queue update threshold is a minimum gate, not evidence of an exact wall-clock interval.',
            'The client chooses which component to use from internal state; terrain/flags can alter the divisor.',
            'The RPV does not contain the original client movement queue phase or historical clock jitter.',
            'An identical-to-default file could be original or reconstructed; its source cannot be inferred from the contents.',
            'Movement offsets remain disabled in the video exporter until timing/queue state is validated.',
        ],
    }
    for i in (400,401,777):
        p=rows[i]
        report['body_profiles'].append({
            'body':i,'raw_hex':data[2*i:2*i+2].hex(),
            'resolved_first':p.first,'resolved_second':p.second,
            'zero_entry_fallback':p.fell_back_to_client_defaults,
            'nominal_eligible_passes_first':queue_step_divisor(p),
            'nominal_eligible_passes_second':queue_step_divisor(p,second_component=True),
            'eligible_passes_half_first':queue_step_divisor(p,half_divisor_state=True),
            'eligible_passes_half_second':queue_step_divisor(p,second_component=True,half_divisor_state=True),
        })
    if original_client is not None:
        # Audited binary supplies code path, *not* proof that it used this file.
        from uo5083_movement_timing_audit_v35 import audit
        binary_audit=audit(original_client,data)
        if not binary_audit['original_client_verified']:
            raise ValueError('The supplied executable is not the checksum-verified original UO 5.0.8.3 client')
        report['verified_client_md5']=binary_audit['exe_md5']
        report['verified_original_client_timing_gate_ms']=binary_audit['derived_from_binary_if_verified']['queue_update_gate_ms']
    else:
        report['verified_client_md5']=None
        report['verified_original_client_timing_gate_ms']=None
    return report


def movement_body_census(rpv:Path,params:bytes)->dict:
    """Audit body IDs present in each movement-related RPV packet after state application.

    This does not infer a queue duration from packets; packet kinds are counted
    regardless of whether coordinates changed, and mobile body is recorded as
    represented by the replay's reconstructed world snapshot/state.
    """
    info=inspect(rpv)
    if info['format_version']!=4 or not info['md5_valid']:
        raise ValueError('Requires intact v4 RPV recording')
    parsed=parse_events(info)
    if not parsed['complete']:
        raise ValueError('Incomplete RPV packet stream: '+str(parsed['error']))
    world=WorldState(info['world']); rows=load_animinfo(params)
    body_counter=Counter();outside=Counter();missing=Counter();packet_totals=Counter()
    for event in parsed['events']:
        start=event['raw_offset']; pkt=info['raw'][start:start+event['packet_size']]
        kind=pkt[0]
        world.apply(pkt,event['time_ms'])
        if kind not in (0x77,0x97,0x20,0x78):continue
        pid=f'0x{kind:02X}';packet_totals[pid]+=1
        serial=world.player_serial if kind==0x97 else be32(pkt,3 if kind==0x78 else 1)
        mob=world.mobiles.get(serial)
        if mob is None:
            missing[pid]+=1
            continue
        body=mob.body
        if not 0<=body<RECORD_COUNT:
            outside[(pid,body)]+=1
            continue
        body_counter[(pid,body)]+=1
    return {
        'source_rpv':rpv.name,
        'source_rpv_sha256':hashlib.sha256(rpv.read_bytes()).hexdigest(),
        'packet_count':len(parsed['events']),
        'movement_related_packet_counts':dict(sorted(packet_totals.items())),
        'movement_body_counts':[
            {'packet_id':kind,'body':body,'count':count,'first':rows[body].first,
             'second':rows[body].second,'zero_entry_fallback':rows[body].fell_back_to_client_defaults}
             for (kind,body),count in sorted(body_counter.items())],
        'out_of_range_body_counts':[{'packet_id':kind,'body':body,'count':count}
             for (kind,body),count in sorted(outside.items())],
        'missing_mobile_state_counts':dict(sorted(missing.items())),
        'world_decode_errors':dict(sorted(world.decode_errors.items())),
        'warning':'Counts refer to packet-body pairings, not unique movement steps or verified client queue ticks.',
    }


def markdown_report(profile_data:dict, body_data:dict|None=None)->str:
    p=profile_data
    lines=[
        '# v0.36 — Supplied `animinfo.mul` audit', '',
        f"**Size:** {p['file_size_bytes']:,} bytes; **SHA-256:** `{p['sha256']}`.", '',
        f"**All 1,000 pairs are explicitly `(4, 2)`:** {'yes' if p['all_records_explicit_default_4_2'] else 'no'}.",
        f"**Unique stored pairs:** {p['raw_distinct_pair_count']}; **zero-containing entries:** {p['zero_containing_records_replaced_by_client_defaults']}; **non-default resolved pairs:** {p['nondefault_resolved_records']}.", '',
        'The file has the exact format expected by the verified historical client. The bytes do not prove it was used in the 2010 session.',
        '', '| Body | Raw bytes | First | Second | Half-first | Half-second |',
        '|---:|---|---:|---:|---:|---:|',
    ]
    for x in p['body_profiles']:
        lines.append(f"| {x['body']} | `{x['raw_hex']}` | {x['resolved_first']} | {x['resolved_second']} | {x['eligible_passes_half_first']} | {x['eligible_passes_half_second']} |")
    if p['verified_client_md5']:
        lines.extend(['',f"**Original client executable verified:** MD5 `{p['verified_client_md5']}`; minimum queue-consumer gate {p['verified_original_client_timing_gate_ms']} ms."])
    if body_data:
        lines.extend(['','## Observed movement packet bodies', '',
                      f"**RPV:** `{body_data['source_rpv']}`; {body_data['packet_count']:,} packets.", '',
                      '| Packet type | Body ID | Count | First | Second |',
                      '|---|---:|---:|---:|---:|'])
        for x in body_data['movement_body_counts']:
            lines.append(f"| `{x['packet_id']}` | {x['body']} | {x['count']:,} | {x['first']} | {x['second']} |")
        lines.append('')
        if body_data['out_of_range_body_counts']:
            lines.append('**Caution:** Some movement body IDs lie outside the 0–999 file index; see JSON for details.')
        if body_data['world_decode_errors']:
            lines.append('**Caution:** Some world packet types were not fully decoded; see JSON for details.')
    lines.extend(['','## What this does **not** establish','']+['- '+x for x in p['limitations']])
    return '\n'.join(lines)+'\n'


def main(argv=None):
    pa=argparse.ArgumentParser(description=__doc__)
    pa.add_argument('animinfo',type=Path)
    pa.add_argument('--client-exe',type=Path,help='Unmodified UO 5.0.8.3 client for read-only checksum/signature verification')
    pa.add_argument('--rpv',type=Path,help='Optional v4 replay to audit movement packet body IDs')
    pa.add_argument('--out',type=Path,default=Path('analysis/animinfo_profile_v36'))
    args=pa.parse_args(argv)
    data=args.animinfo.read_bytes()
    result=profile(data,original_client=args.client_exe.read_bytes() if args.client_exe else None)
    census=movement_body_census(args.rpv,data) if args.rpv else None
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/'animinfo_profile_v36.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    if census is not None:
        (args.out/'movement_body_census_v36.json').write_text(json.dumps(census,indent=2)+'\n',encoding='utf-8')
    (args.out/'animinfo_profile_v36.md').write_text(markdown_report(result,census),encoding='utf-8')
    print(json.dumps({'sha256':result['sha256'],'all_explicit_4_2':result['all_records_explicit_default_4_2'],
                      'verified_client':bool(result['verified_client_md5']),
                      'report_directory':str(args.out)},indent=2))
    return 0

if __name__=='__main__':raise SystemExit(main())
