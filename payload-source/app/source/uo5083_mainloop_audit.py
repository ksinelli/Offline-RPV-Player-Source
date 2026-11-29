#!/usr/bin/env python3
"""Read-only audit of a historically fingerprinted UO 5.0.8.3 main-loop fragment.

Does NOT execute the client, load DLLs, emulate any code, or distribute copyrighted
executables. Verifies byte signatures before interpreting addresses. The script
intentionally does NOT imply that frame-loop scheduling equals animation timing.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

REFERENCE_MD5 = 'fea4323aec8c71f993aad4af812ab1ed'
MODIFIED_MD5 = '550a075d19b3bb442eb09c55232ee639'
PE_BASE_OFFSET = 0x400000 # VA minus on-disk offset in the .text section of this PE

# RVA/VA snippets manually confirmed against the hash-matched client.exe.
# No conditional branch is accepted without exactly matching the known bytes.
SCHEDULER_SIGNATURES = {
    0x536151: bytes.fromhex('ff 15 a4 b2 89 00'), # indirect millisecond timer call
    0x53615d: bytes.fromhex('2b c1'),             # delta = now - last
    0x53615f: bytes.fromhex('8b 0d 98 be 81 00'),# threshold variable
    0x536165: bytes.fromhex('3b c1 72 4b'),       # delta < threshold -> no major tick
    0x536169: bytes.fromhex('03 c9 3b c1 72 2b'),# delta < 2*threshold -> next path
    0x53619a: bytes.fromhex('6a 00 e8 4f 2b fd ff'), # 50..99 path call (function not labeled)
    0x5361b4: bytes.fromhex('e8 a7 0a ff ff'),   # per-pass update call
}
ORIGINAL_IDLE_RETURN = bytes.fromhex('e9 98 fe ff ff')
MODIFIED_IDLE_RETURN = bytes.fromhex('e9 fb 00 00 00')
MODIFIED_CODE_CAVE_A = bytes.fromhex('6a 01 e9 05 07 00 00')
MODIFIED_CODE_CAVE_B = bytes.fromhex('ff 15 2c b2 57 00 e9 86 f6 ff ff')

def at_va(contents: bytes, virtual_address: int, size: int) -> bytes:
    off = virtual_address-PE_BASE_OFFSET
    if off < 0 or off+size > len(contents):
        return b''
    return contents[off:off+size]

def analyze(contents: bytes) -> dict:
    digest = hashlib.md5(contents).hexdigest()
    sig_matches = {f'0x{va:08x}': at_va(contents,va,len(pattern))==pattern
                   for va,pattern in SCHEDULER_SIGNATURES.items()}
    idle_return=at_va(contents,0x5361b9,5)
    orig=idle_return==ORIGINAL_IDLE_RETURN
    patched=idle_return==MODIFIED_IDLE_RETURN
    cave_a=at_va(contents,0x5362b9,len(MODIFIED_CODE_CAVE_A))==MODIFIED_CODE_CAVE_A
    cave_b=at_va(contents,0x5369c5,len(MODIFIED_CODE_CAVE_B))==MODIFIED_CODE_CAVE_B
    verified=all(sig_matches.values())
    return {
      'md5':digest, 'bytes':len(contents),
      'matches_published_unpatched_md5': digest==REFERENCE_MD5,
      'matches_uploaded_modified_client_md5': digest==MODIFIED_MD5,
      'scheduler_byte_signatures':sig_matches,
      'scheduler_sequence_verified':verified,
      'original_idle_branch_at_0x5361b9':orig,
      'sleep_patched_idle_branch_at_0x5361b9':patched,
      'sleep_patch_code_cave_a_matches':cave_a,
      'sleep_patch_code_cave_b_matches':cave_b,
      'sleep1_patch_chain_verified':patched and cave_a and cave_b and verified,
      'interpretation':(
          'The verified code compares a millisecond tick delta with a threshold and then its double. '
          'Contemporary 2009 reverse-engineering documentation identifies the configured threshold as 50 ms, '
          'giving 50-ms and 100-ms branches. In the altered EXE the Sleep(1) trampoline runs '
          'after the idle/per-pass update path, not at each individual player step. '
          'This is main-loop timing evidence, NOT an animation-frame delay formula or '
          'proof of a fixed display FPS.' if verified else
          'Unknown executable layout/signature: no scheduler conclusion is supported.'
      ),
      'provenance_note': 'Published reference checksum supports identity; other altered builds may exist.',
    }

def main(argv=None):
    p=argparse.ArgumentParser(description='Static audit of UO 5.0.8.3 main-loop branch and optional CPU sleep patch')
    p.add_argument('executable',type=Path)
    p.add_argument('--comparison',type=Path)
    p.add_argument('--output',type=Path)
    args=p.parse_args(argv)
    results={'primary':analyze(args.executable.read_bytes()),
             'evidence_boundaries': {
                'main_loop_schedule':'Verified 2-level threshold comparison in original code',
                'default_threshold':'50 ms according to contemporary reverse-engineering publication, not embedded literal in checked snippet',
                'animation_frame_delay':'Unresolved. Do not automatically set sprite animations to 50 ms.',
                'native_display_fps':'Unresolved. 50-ms scheduling does not equal a proven 20 FPS display rate.',
                'movement_rate_cap':'Unresolved. This Sleep(1) patch is not a speed-hack prevention mechanism.',
             },
             'sources': [
                 'https://uo98.org/forums/viewtopic.php?t=175',
                 'https://www.download.uo98.org/PDF%20-%20INSIDE%20THE%20ULTIMA%20ONLINE%20CLIENT/INSIDE%20THE%20ULTIMA%20ONLINE%20CLIENT%20-%20Inserting%20a%20Sleep%20%28Publish%201%29.pdf',
                 'https://forums.uosecondage.com/viewtopic.php?start=15&t=12621'
             ]}
    if args.comparison:results['comparison']=analyze(args.comparison.read_bytes())
    txt=json.dumps(results,indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(txt+'\n')
    print(txt)
    return 0 if results['primary']['scheduler_sequence_verified'] else 2

if __name__=='__main__': raise SystemExit(main())
