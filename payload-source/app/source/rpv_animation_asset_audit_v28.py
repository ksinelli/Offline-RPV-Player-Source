#!/usr/bin/env python3
"""Audit actual frame counts for each replayed 0x6E command, using user-owned UO assets.

This module reports *data and asset-resolution observations*, NOT animation
speed. Only a matching historical game asset set can establish what the old
client actually drew. Never converts packet delay=0/1 into milliseconds.

World state must be replayed from the initial snapshot, not reconstructed from
packet metadata alone, because mobile body IDs can change during the replay.
"""
from __future__ import annotations
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from offline_rpv import WorldState
from rpv_inspector import inspect, parse_events
from rpv_historical_animation import decode_animation_command
from uo_animation import AnimationSource, facing_to_stored
from uo_legacy_actions import LegacyActionResolver


def summarize_rows(rows: list[dict[str, Any]]) -> dict:
    """Count real evidence without conflating missing assets and mismatched frames."""
    status=Counter(row['status'] for row in rows)
    delay=Counter(row['delay_field'] for row in rows)
    bodies=Counter((row['raw_body'],row['delay_field']) for row in rows
                   if row['raw_body'] is not None)
    requested_vs_asset=Counter((row['delay_field'],row['requested_frames'],row['asset_frames'])
                               for row in rows if row['asset_frames'] is not None)
    overrides=Counter((row['raw_body'],row['effective_body'],row['hue_override'],row['delay_field'])
                      for row in rows if row['body_def_override'])
    return {
        'total_commands':len(rows),
        'status_counts':dict(sorted(status.items())),
        'delay_counts':{str(k):v for k,v in sorted(delay.items())},
        'raw_body_by_delay':[{'raw_body':body,'delay_field':d,'commands':n}
                             for (body,d),n in sorted(bodies.items(),key=lambda x:(x[0][1],x[0][0]))],
        'requested_frames_vs_source_frames':[
            {'delay_field':d,'requested_frames':req,'source_group_frames':src,'commands':n}
            for (d,req,src),n in sorted(requested_vs_asset.items())],
        'body_def_redirects':[
            {'raw_body':b,'effective_body':eff,'hue_override':hue,'delay_field':d,'commands':n}
            for (b,eff,hue,d),n in sorted(overrides.items())],
    }


def inspect_command(cmd, mob, assets: AnimationSource, actions: LegacyActionResolver) -> dict:
    """Resolver-only inspection; no selected frame index and no guessed playback rate."""
    row={
        'time_ms':cmd.start_ms, 'serial_hex':f'0x{cmd.serial:08X}',
        'raw_action':cmd.raw_action, 'delay_field':cmd.delay,
        'requested_frames':cmd.frame_count, 'repeat_count':cmd.repeats,
        'reverse':int(cmd.backwards), 'loop':int(cmd.loop),
        'raw_body':None,'effective_body':None,'resolved_bank':None,
        'hue_override':None,'body_def_override':False,
        'bodyconv_raw_mapping':None,'action_group':None,
        'source_group_frames':None,'asset_frames':None,
        'status':'missing_mobile',
    }
    if mob is None:return row
    body=mob.body
    bank,effective,hue=assets.resolve(body)
    r=actions.resolve(body,cmd.raw_action,effective)
    direction,_=facing_to_stored(mob.direction)
    row.update({'raw_body':body,'effective_body':effective,'resolved_bank':bank,
                'hue_override':hue,'body_def_override':body in assets.body_def,
                'bodyconv_raw_mapping':(list(assets.bodyconv[body]) if body in assets.bodyconv else None),
                'action_group':r.group,'animation_direction_index':direction,
                'action_mapping_source':r.source})
    try:
        group=assets.get(body,r.group,direction)
    except (ValueError,IndexError,EOFError):
        group=None
    if not group:
        row['status']='asset_unavailable'
        return row
    n=len(group)
    row.update({'source_group_frames':n,'asset_frames':n,
                'status':('requested_exceeds_source' if cmd.frame_count>n
                          else 'requested_subsequence' if 0<cmd.frame_count<n
                          else 'requested_equals_source' if cmd.frame_count==n
                          else 'source_frame_count_unspecified')})
    return row


def profile_file_with_assets(rpv:Path, assets_path:Path)->dict:
    info=inspect(rpv)
    parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete']:
        raise ValueError(f'RPV integrity/packet parsing failed: {parsed["error"]}')
    world=WorldState(info['world'])
    assets=AnimationSource(assets_path)
    actions=LegacyActionResolver(assets_path)
    rows=[]
    try:
        for e in parsed['events']:
            offset=e['raw_offset'];pkt=info['raw'][offset:offset+e['packet_size']]
            world.apply(pkt,e['time_ms'])
            if pkt[0]==0x6E:
                cmd=decode_animation_command(pkt,e['time_ms'])
                rows.append(inspect_command(cmd,world.mobiles.get(cmd.serial),assets,actions))
    finally:
        assets.close()
    return {
        'source':{'rpv_file':rpv.name,'rpv_sha256':hashlib.sha256(rpv.read_bytes()).hexdigest(),
                  'parsed_packet_count':len(parsed['events']), 'assets_directory':assets_path.name,
                  'asset_fingerprints':{
                      p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in sorted(Path(assets_path).iterdir()) if p.is_file()
                      and p.name.casefold() in ('body.def','bodyconv.def','anim1.def','anim2.def')
                  }},
        'summary':summarize_rows(rows),
        'events':rows,
        'limitations':[
            '0x6E delay is a RAW 0/1 input, not calibrated frame milliseconds.',
            'body.def and bodyconv.def precedence follows this experimental offline renderer; not proven to match 5.0.8.3 exactly.',
            'User-provided graphic files may differ from the exact 2010 shard installation.',
            'An action group with seven source frames can be instructed to play only five; this is not proof of shorter frame duration.',
            'This audit does not alter packet scheduling, world positions, sprite frame tick, or FPS.'
        ],
    }


def save_report(report:dict,directory:Path,stem:str='animation_asset_binding_v28')->None:
    directory.mkdir(parents=True,exist_ok=True)
    (directory/f'{stem}.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    rows=report['events']
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with (directory/f'{stem}.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
    s=report['summary']
    notes=[
        '# RPV animation-to-source-art binding audit (v0.28)',
        '',f'Commands checked: **{s["total_commands"]:,}**',
        '', '## Sprite availability and frame-selection cases',
        '', '| Status | Commands |','|---|---:|',
    ]
    notes += [f'| {name} | {n:,} |' for name,n in s['status_counts'].items()]
    notes += ['','## Packet frame request vs decoded graphic group','','| Raw delay | Requested | Source group frames | Commands |', '|---:|---:|---:|---:|']
    notes += [f'| {i["delay_field"]} | {i["requested_frames"]} | {i["source_group_frames"]} | {i["commands"]:,} |'
              for i in s['requested_frames_vs_source_frames']]
    notes += ['','## Recorded body ID vs delay field','','| Body | Raw delay | Commands |', '|---:|---:|---:|']
    notes += [f'| {i["raw_body"]} | {i["delay_field"]} | {i["commands"]:,} |' for i in s['raw_body_by_delay']]
    notes += ['','## Evidence boundaries','']
    notes += ['- '+n for n in report['limitations']]
    (directory/f'{stem}.md').write_text('\n'.join(notes)+'\n',encoding='utf-8')


def make_body_777_reference(assets_path:Path,out:Path)->dict:
    """Display actual user-supplied action-11 artwork and which frames RPV requests."""
    from PIL import Image,ImageDraw
    anim=AnimationSource(assets_path)
    try:
        bank,body,hue=anim.resolve(777)
        frames=anim.get(777,11,3)
        if not frames:raise ValueError('Body 777 action 11 sprites unavailable')
        count=len(frames)
        col_w=150;col_h=190
        sheet=Image.new('RGB',(col_w*count,col_h+54),(20,24,29))
        d=ImageDraw.Draw(sheet)
        d.text((12,8),f'Body 777 -> body {body} hue override {hue}; action 11; {count} source frames',fill='white')
        d.text((12,25),'RPV requests first FIVE of these seven frames. Timing remains unknown.',fill=(255,205,154))
        for index,f in enumerate(frames):
            x=index*col_w
            img=f.image.copy()
            img.thumbnail((col_w-16,col_h-38),Image.Resampling.NEAREST)
            sheet.paste(img,(x+(col_w-img.width)//2,54+22+(col_h-38-img.height)//2),img)
            d.text((x+12,54+4),f'Frame {index+1}',fill='white' if index<5 else (255,184,112))
            d.text((x+8,54+col_h-19),'requested' if index<5 else 'not requested',fill=(157,220,169) if index<5 else (255,172,135))
        out.parent.mkdir(parents=True,exist_ok=True)
        sheet.save(out,optimize=True)
        return {'effective_body':body,'hue_override':hue,'group_frames':count,'preview':out.name}
    finally:anim.close()


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path)
    p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--preview-body-777',action='store_true',help='Generate a reference sheet from supplied assets')
    args=p.parse_args(argv)
    report=profile_file_with_assets(args.rpv,args.assets)
    save_report(report,args.out)
    if args.preview_body_777:
        report['body_777_preview']=make_body_777_reference(args.assets,args.out/'body_777_action11_frames.png')
    print(json.dumps({'source':report['source']['rpv_file'],'summary':report['summary'],
                      'preview':report.get('body_777_preview')},indent=2))
    return 0

if __name__=='__main__':raise SystemExit(main())
