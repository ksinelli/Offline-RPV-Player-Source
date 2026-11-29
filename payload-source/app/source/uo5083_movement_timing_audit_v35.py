#!/usr/bin/env python3
"""Read-only audit: original UO client 5.0.8.3 queue timing and animinfo.

Requires the exact, unmodified client.exe supplied by the user. Never runs it.
--animinfo is optional; when omitted the tool makes NO claim about per-body
values in the user's original client installation.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from uo5083_animation_clock_audit_v29 import ORIGINAL_MD5, _va, _rel_target
from uo5083_native_movement_timing_v35 import (
    load_animinfo, ANIMINFO_EXPECTED_BYTES, QUEUE_UPDATE_GATE_MS,
    DEFAULT_FIRST, DEFAULT_SECOND, RECORD_COUNT,
)

# All landmarks are literal bytes in the archived 32-bit executable.
LANDMARKS = {
    'main_loop_76ms_unsigned_threshold': (0x508d8c, '83 fa 4c 0f 82 ba 00 00 00'),
    'main_loop_update_timestamp': (0x508d95, '89 35 24 8d 7d 00'),
    'main_loop_calls_queue_consumer': (0x508deb, 'e8 c0 d8 ff ff'),
    'consumer_reads_progress': (0x506828, '8b 0d e0 84 7d 00'),
    'consumer_increments_progress': (0x50684b, '41'),
    'consumer_saves_progress': (0x506856, '89 0d e0 84 7d 00'),
    'consumer_reads_body_id': (0x506886, '33 d2 66 8b 51 38'),
    'first_body_component_lookup': (0x50688c, '0f be 2c 55 40 1f 78 00'),
    'first_component_normal': (0x5068da, '0f be 04 45 40 1f 78 00'),
    'second_component_normal': (0x5068ca, '0f be 04 55 41 1f 78 00'),
    'half_divisor_rounds_signed': (0x50690b, '99 2b c2 d1 f8'),
    'special_divisor_11_magic': (0x50689c, 'b8 e9 a2 8b 2e f7 ea'),
    'special_divisor_double': (0x5068ac, '8d 44 55 00'),
    'native_completion_comparison': (0x506915, '39 05 e0 84 7d 00 7d 10'),
    'native_progress_reset': (0x5069d0, '89 35 e0 84 7d 00'),
    'animinfo_file_string': (0x5beb84, '61 6e 69 6d 69 6e 66 6f 2e 6d 75 6c 00'),
    'animinfo_loader_fileopen': (0x4e4790, '55 68 40 98 5b 00 68 84 eb 5b 00'),
    'animinfo_missing_default_pair': (0x4e47ae, 'c6 40 ff 04 c6 00 02'),
    'animinfo_byte_loader_1': (0x4e47d4, 'e8 e7 ad ff ff'),
    'animinfo_byte_loader_2': (0x4e47df, 'e8 dc ad ff ff'),
    'animinfo_zero_entry_default': (0x4e47f2, 'c6 07 04 b3 01 c6 06 02'),
    'animinfo_1000_record_loop_limit': (0x4e47fd, '81 fe 11 27 78 00'),
}
CALL_TARGETS = {
    'main_loop_to_movement_consumer':(0x508deb,0x5066b0),
    'animinfo_loader_file_open':(0x4e479b,0x4df070),
    'animinfo_first_byte_read':(0x4e47d4,0x4df5c0),
    'animinfo_second_byte_read':(0x4e47df,0x4df5c0),
}

def audit(binary: bytes, animinfo: bytes | None = None) -> dict:
    digest = hashlib.md5(binary).hexdigest()
    signatures = {name:_va(binary,va,len(bytes.fromhex(raw))) == bytes.fromhex(raw)
                  for name,(va,raw) in LANDMARKS.items()}
    targets = {name:{'source':hex(at),'expected':hex(target),
                     'actual':hex(actual) if (actual:=_rel_target(binary,at,0xE8)) is not None else None,
                     'verified':actual==target}
               for name,(at,target) in CALL_TARGETS.items()}
    verified = (digest == ORIGINAL_MD5 and all(signatures.values()) and
                all(item['verified'] for item in targets.values()))
    result = {
        'exe_md5':digest,'original_client_verified':verified,
        'signature_matches':signatures,'call_targets':targets,
        'derived_from_binary_if_verified':{
            'queue_update_gate_ms':QUEUE_UPDATE_GATE_MS if verified else None,
            'progress_increment_per_eligible_consumer_call':1 if verified else None,
            'animinfo_filename':'animinfo.mul' if verified else None,
            'animinfo_entry_count':RECORD_COUNT if verified else None,
            'animinfo_entry_size_bytes':2 if verified else None,
            'fallback_pair_if_missing_file_or_zero_entry':[DEFAULT_FIRST,DEFAULT_SECOND] if verified else None,
            'step_divisor_changes_with_body_and_client_state':verified,
        },
        'animinfo_supplied':animinfo is not None,
        'limits':[
            'A 76 ms threshold gates main-loop calls, not guaranteed fixed-period video frames.',
            'RPV packets do not record the original client main-loop phase or exact queue state.',
            'Body-specific first/second timing values require the original animinfo.mul; absence from this tool does NOT prove absence in the historical client.',
            'The special queue state includes a dynamic +/- value based on a height difference divided by eleven.',
            'No guessed pixel offsets or movement clock are enabled in the MP4 renderer.',
        ],
    }
    if animinfo is not None:
        if not verified:raise ValueError('Cannot bind animation info to an unverified executable')
        rows = load_animinfo(animinfo)
        result['animinfo'] = {
            'input_bytes':len(animinfo),
            'minimum_bytes':ANIMINFO_EXPECTED_BYTES,
            'fallback_entries':sum(v.fell_back_to_client_defaults for v in rows),
            'bodies_400_401_777':[{ 'body':i, 'first':rows[i].first, 'second':rows[i].second,
                                    'fallback':rows[i].fell_back_to_client_defaults}
                                  for i in (400,401,777)],
        }
    return result


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('client_exe',type=Path)
    ap.add_argument('--animinfo',type=Path,help='Original animinfo.mul from the same UO installation, if available')
    ap.add_argument('--out',type=Path)
    args=ap.parse_args(argv)
    result=audit(args.client_exe.read_bytes(), args.animinfo.read_bytes() if args.animinfo else None)
    s=json.dumps(result,indent=2)+'\n'
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(s,encoding='utf-8')
    print(s)
    return 0 if result['original_client_verified'] else 2

if __name__=='__main__':raise SystemExit(main())
