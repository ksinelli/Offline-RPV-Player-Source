#!/usr/bin/env python3
"""Per-recording viewport profiles for client-side layout not encoded in RPV.

A per-RPV SHA256 key survives file renames and keeps unrelated RPVs from
sharing inferred window dimensions. The default is always reported as an
assumption, never as viewport metadata recovered from the recording.
"""
from __future__ import annotations
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
from typing import Any
from rpv_client_canvas import ClientLayout

PROFILE_KEYS={
    'viewport_width','viewport_height','sidebar_width','right_margin',
    'top_margin','bottom_margin','canvas_min_height'
}
DEFAULT_PROFILE={
    'viewport_width':1024, 'viewport_height':768, 'sidebar_width':306,
    'right_margin':122, 'top_margin':12, 'bottom_margin':4,
    'canvas_min_height':720
}


def rpv_key(path:Path) -> str:
    d=sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1<<20),b''):
            d.update(block)
    return d.hexdigest()


def even(n:int)->int:
    return n if n%2==0 else n+1


def read_profiles(path:Path|None):
    if path is None:
        candidate=Path(__file__).resolve().parent.parent/'viewport_profiles.json'
        path=candidate if candidate.is_file() else None
    if path is None:
        return {'default':DEFAULT_PROFILE.copy(), 'recordings':{}}
    data=json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data,dict) or set(data)-{'default','recordings'}:
        raise ValueError('Profiles need only default and recordings keys')
    default=data.get('default',{})
    recordings=data.get('recordings',{})
    if not isinstance(default,dict) or not isinstance(recordings,dict):
        raise ValueError('default must be an object and recordings a mapping')
    if set(default)-PROFILE_KEYS:
        raise ValueError(f'Unrecognized default keys: {sorted(set(default)-PROFILE_KEYS)}')
    for key,val in recordings.items():
        if len(key)!=64 or any(c not in '0123456789abcdef' for c in key):
            raise ValueError(f'Invalid SHA256 recording key: {key!r}')
        if not isinstance(val,dict) or set(val)-PROFILE_KEYS:
            raise ValueError(f'Invalid recording profile for {key!r}')
    return {'default':{**DEFAULT_PROFILE,**default}, 'recordings':recordings}


def resolve_profile(rpv:Path,profiles_path:Path|None=None,
                    viewport_width:int|None=None,viewport_height:int|None=None,
                    canvas_width:int|None=None,canvas_height:int|None=None,
                    layout_config:Path|None=None):
    key=rpv_key(rpv)
    profiles=read_profiles(profiles_path)
    known=key in profiles['recordings']
    p={**profiles['default'],**profiles['recordings'].get(key,{})}
    source='recording_profile' if known else 'assumed_default'
    if viewport_width is not None:
        p['viewport_width']=viewport_width
        source='user_override'
    if viewport_height is not None:
        p['viewport_height']=viewport_height
        source='user_override'
    for k in PROFILE_KEYS:
        if not isinstance(p[k],int) or isinstance(p[k],bool):
            raise ValueError(f'{k} must be an integer')
    vw,vh=p['viewport_width'],p['viewport_height']
    sidebar=p['sidebar_width'];right=p['right_margin']
    top=p['top_margin'];bottom=p['bottom_margin']
    if not(200<=vw<=4096 and 200<=vh<=4096 and vw%2==0 and vh%2==0):
        raise ValueError('Viewport width and height must be even, 200..4096')
    if sidebar<296 or right<4 or top<4 or bottom<3:
        raise ValueError('Not enough space for sidebar, border, or margins')
    if canvas_width is None:
        canvas_width=even(sidebar+vw+right)
    if canvas_height is None:
        canvas_height=even(max(vh+top+bottom, p['canvas_min_height']))
    if canvas_width%2 or canvas_height%2:
        raise ValueError('Canvas must have even dimensions')
    # Keep the sidebar left of the playfield, regardless of viewport dimensions.
    radar_x=(sidebar-200)//2
    status_x=(sidebar-154)//2
    journal_width=min(280,sidebar-16)
    journal_x=(sidebar-journal_width)//2
    journal_y=435
    journal_height=min(270,canvas_height-journal_y-12)
    if journal_height<100:
        raise ValueError('Client canvas too short to fit journal')
    layout=ClientLayout(canvas_width=canvas_width,canvas_height=canvas_height,
        viewport_x=sidebar,viewport_y=top,viewport_width=vw,viewport_height=vh,
        radar_x=radar_x,radar_y=25,status_x=status_x,status_y=257,
        journal_x=journal_x,journal_y=journal_y,journal_width=journal_width,
        journal_height=journal_height)
    if layout_config:
        overrides=json.loads(Path(layout_config).read_text(encoding='utf-8'))
        if not isinstance(overrides,dict):
            raise ValueError('layout-config must contain an object')
        allowed=set(asdict(layout))
        if set(overrides)-allowed:
            raise ValueError(f'Unrecognized layout override keys: {sorted(set(overrides)-allowed)}')
        data={**asdict(layout),**overrides}
        # The final output dimensions, when selected explicitly, win.
        data['canvas_width']=canvas_width
        data['canvas_height']=canvas_height
        layout=ClientLayout(**data)
    layout.validate()
    return layout,{'recording_sha256':key,'viewport_dimensions_source':source,
                   'saved_profile_found':known,'rpv_contains_original_dimensions':False,
                   'viewport_width':layout.viewport_width,'viewport_height':layout.viewport_height,
                   'canvas_width':layout.canvas_width,'canvas_height':layout.canvas_height,
                   'warning':'RPV does not contain original client viewport dimensions. Default is assumed unless a reference or user override is supplied.'}


def write_example_profiles(path:Path,rpv:Path|None=None):
    config={'default':DEFAULT_PROFILE.copy(),'recordings':{}}
    if rpv:
        config['recordings'][rpv_key(rpv)]={
            'viewport_width':932, 'viewport_height':704,
            'sidebar_width':306, 'right_margin':122,
            'top_margin':12,'bottom_margin':4,'canvas_min_height':720
        }
    Path(path).write_text(json.dumps(config,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser(description='Generate per-RPV profiles: known OBS example or unverified default')
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--obs-reference-rpv',type=Path,help='RPV with known, measured viewport dimensions: 932x704')
    a=ap.parse_args()
    write_example_profiles(a.output,a.obs_reference_rpv)
    print(a.output)
