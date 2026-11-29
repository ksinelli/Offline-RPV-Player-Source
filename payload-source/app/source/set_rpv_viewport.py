#!/usr/bin/env python3
"""Store approximate, user-selected viewport dimensions under a file's SHA256."""
from __future__ import annotations
import argparse,json
from pathlib import Path
from rpv_viewport_profiles import rpv_key,read_profiles,DEFAULT_PROFILE,resolve_profile

if __name__=='__main__':
    a=argparse.ArgumentParser(description='Assign a viewport size to an RPV without editing JSON by hand')
    a.add_argument('rpv',type=Path)
    a.add_argument('--profiles',type=Path,default=Path(__file__).resolve().parent.parent/'viewport_profiles.json')
    a.add_argument('--width',type=int,required=True,help='Chosen game-world viewport width (not overall MP4 width)')
    a.add_argument('--height',type=int,required=True,help='Chosen game-world viewport height (not overall MP4 height)')
    args=a.parse_args()
    p=args.profiles
    cfg=read_profiles(p if p.exists() else None)
    key=rpv_key(args.rpv)
    original=cfg['recordings'].get(key,{})
    candidate={**original,'viewport_width':args.width,'viewport_height':args.height}
    # Validate through the same path as the renderer, before writing persistent changes.
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        probe=Path(tmp)/'profiles.json'
        probe.write_text(json.dumps({'default':cfg['default'],'recordings':{key:candidate}}))
        l,info=resolve_profile(args.rpv,probe)
    cfg['recordings'][key]=candidate
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(cfg,indent=2)+'\n')
    print(f'Saved {l.viewport_width}x{l.viewport_height} viewport for RPV SHA256 {key} in {p}')
    print(f'Output video canvas will be {l.canvas_width}x{l.canvas_height} (default sidebar and margins).')
    print('NOTE: This is a chosen profile, not metadata recovered from the RPV.')
