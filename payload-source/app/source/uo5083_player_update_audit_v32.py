#!/usr/bin/env python3
"""Fail-closed static byte audit of the original 5.0.8.3 0x20 player-update path.

Shows immediate, authoritative XYZ assignment and a world-view sync. It DOES NOT
prove an exhaustive negative about other animation routines or sprite timing.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from uo5083_animation_clock_audit_v29 import _va, _rel_target, ORIGINAL_MD5

# This verified original image is matched by checksum first; static signatures
# then ensure that an accidental offset error cannot produce positive evidence.
SIG = {
    '0x20_decoder_start': (0x41E490, '83 ec 28 8d 44 24 24 56 8b 74 24 30'),
    '0x20_player_refresh_entry': (0x41E230, '8b 44 24 04 8b 0d 80 c0 81 00 3b c1'),
    '0x20_player_x_write': (0x41E281, '66 89 71 24'),
    '0x20_player_y_write': (0x41E28F, '66 89 7a 26'),
    '0x20_player_z_write': (0x41E29D, '66 89 41 28'),
    '0x20_world_refresh': (0x41E2EF, '51 52 57 56 e8 78 2d 0e 00'),
}
CALLS = {
    '0x20_decoder_to_player_refresh': (0x41E575, 0x41E230),
    '0x20_position_to_view_sync': (0x41E2F3, 0x501070),
}

def audit(binary: bytes) -> dict:
    digest = hashlib.md5(binary).hexdigest()
    signature_matches = {
        label: _va(binary, addr, len(bytes.fromhex(sig))) == bytes.fromhex(sig)
        for label, (addr, sig) in SIG.items()
    }
    calls = {
        label: {'actual': hex(t) if t is not None else None,
                'expected': hex(target), 'matches': t == target}
        for label, (at, target) in CALLS.items()
        for t in [_rel_target(binary, at, 0xE8)]
    }
    ok = digest == ORIGINAL_MD5 and all(signature_matches.values()) and all(v['matches'] for v in calls.values())
    return {
        'executable_md5': digest,
        'original_executable_matches': digest == ORIGINAL_MD5,
        'static_signatures': signature_matches,
        'calls': calls,
        'player_state_reset_path_verified': ok,
        'evidence' if ok else 'unverified': (
            '0x20 decoder 0x41E490 calls 0x41E230, writing authoritative player '
            'XYZ at offsets 0x24, 0x26, 0x28 and calling 0x501070. This is a '
            'player-position state update, not an ordinary 0x77 packet step.' if ok else
            'Cannot independently verify original client; no timing conclusions allowed.'),
        'limits': [
            'This is a static trace of selected call sites, not an exhaustive analysis of the entire executable.',
            'It does not establish historical walk/run sprite-frame durations or client animation phase.',
            'A position correction may represent resynchronization, relocation, or another server-driven update.',
            'The executable is read but never run, modified, or bundled into the project.'
        ]
    }

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('exe', type=Path)
    ap.add_argument('--out', type=Path)
    args = ap.parse_args(argv)
    result = audit(args.exe.read_bytes())
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(result, indent=2))
    return 0 if result['player_state_reset_path_verified'] else 2

if __name__ == '__main__':
    raise SystemExit(main())
