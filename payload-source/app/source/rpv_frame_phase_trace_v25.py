#!/usr/bin/env python3
"""Reproducible frame-phase trace for the v0.29 binary-verified animation rules.

Replays recorded 0x6E packet animations on a modeled 62-ms update schedule,
with a declared global epoch of zero. The original client's actual clock phase,
OS scheduling, and dropped update passes were not recorded by Razor. Walking
pose timing remains provisional. All character artwork is read from local assets.
"""
from __future__ import annotations
import argparse, csv, hashlib, json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from rpv_inspector import inspect, parse_events
from offline_rpv import WorldState
from rpv_historical_animation import decode_animation_command, select_pose, frame_for_action, UO5083_ANIMATION_UPDATE_THRESHOLD_MS
from uo_animation import AnimationSource, facing_to_stored, mirrored_frame
from uo_legacy_actions import LegacyActionResolver


def animation_events(info, events):
    raw=info['raw']
    return [(e['time_ms'], decode_animation_command(raw[e['raw_offset']:e['raw_offset']+e['packet_size']],e['time_ms']))
            for e in events if e['packet_id']=='0x6E']


def find_event(anims, wanted_time, wanted_serial=None):
    choices=[(abs(t-wanted_time),t,cmd) for t,cmd in anims if wanted_serial is None or cmd.serial==wanted_serial]
    if not choices:raise ValueError('No matching 0x6E events')
    _,t,c=min(choices,key=lambda x:(x[0],x[1]))
    return t,c


def sample_event(rpv:Path, assets:Path, at_ms:int, serial:int|None=None, window_ms:int=800, step_ms:int=50):
    if step_ms<1 or step_ms>1000 or not 50<=window_ms<=6000:
        raise ValueError('Sample cadence/window out of range')
    info=inspect(rpv);parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete']:raise ValueError('RPV integrity check failed')
    all_animations=animation_events(info,parsed['events'])
    start,command=find_event(all_animations,at_ms,serial)
    world=WorldState(info['world'])
    asset=AnimationSource(assets)
    resolver=LegacyActionResolver(assets)
    rows=[];images=[]
    event_iter=iter(parsed['events']); next_event=next(event_iter,None)
    try:
        for offset in range(0,window_ms+1,step_ms):
            t=start+offset
            while next_event and next_event['time_ms']<=t:
                e=next_event
                world.apply(info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']],e['time_ms'])
                next_event=next(event_iter,None)
            mob=world.mobiles.get(command.serial)
            if mob is None:
                row={'offset_ms':offset,'time_ms':t,'serial':f'{command.serial:08X}', 'state':'missing_mobile'}
                rows.append(row);images.append(None);continue
            bank,body,_hue=asset.resolve(mob.body)
            group_info=resolver.resolve(mob.body,command.raw_action,body)
            def map_action(a):return resolver.resolve(mob.body,a,body).group
            pose=select_pose(mob,t,action_mapper=map_action)
            direction,flip=facing_to_stored(mob.direction)
            try:
                frames=asset.get(mob.body,pose.action,direction)
                selected=mirrored_frame(frames[frame_for_action(pose,len(frames))],flip).image if frames else None
            except ValueError:
                frames=None;selected=None
            cmd_active=getattr(mob,'anim_command',None)
            row={
                'offset_ms':offset,'time_ms':t,'serial':f'{mob.serial:08X}',
                'name':mob.name,'body':mob.body,'direction':mob.direction,
                'trigger_raw_action':command.raw_action,'trigger_group':group_info.group,
                'trigger_delay_field':command.delay,'trigger_frame_count':command.frame_count,
                'trigger_repeats':command.repeats,
                'active_command_start_ms':getattr(cmd_active,'start_ms',None),
                'active_command_delay_field':getattr(cmd_active,'delay',None),
                'active_command_raw_action':getattr(cmd_active,'raw_action',None),
                'pose_action':pose.action,'pose_frame_ordinal':pose.frame_index,
                'pose_source':pose.source,'actual_group_frames':len(frames) if frames else 0,
                'sprite_frame_index':frame_for_action(pose,len(frames)) if frames else None,
                'sprite_available':bool(selected),
                'uo5083_scheduler_minimum_tick_ms':UO5083_ANIMATION_UPDATE_THRESHOLD_MS,
                'model_assumed_scheduler_epoch_ms':0,
                'model_frame_advance_passes':(cmd_active.delay+2 if cmd_active else None),
            }
            rows.append(row);images.append(selected)
    finally:asset.close()
    return {'source_file':rpv.name,'sha256':hashlib.sha256(rpv.read_bytes()).hexdigest(),
            'event_start_ms':start,'serial':f'{command.serial:08X}',
            'original_delay':command.delay,'original_action':command.raw_action,
            'note':'0x6E frame advancement rule and 62 ms scheduler threshold verified in original 5.0.8.3 binary; wall-clock scheduler phase / jitter NOT stored in RPV. Render uses global 62 ms ticks with assumed epoch zero.',
            'rows':rows},images


def storyboard(report, images, path:Path, columns:int=6):
    rows=report['rows'];w=165;h=167
    nrow=(len(rows)+columns-1)//columns
    out=Image.new('RGB',(columns*w,nrow*h+55),(22,26,30))
    d=ImageDraw.Draw(out)
    d.text((8,7),f"RPV 0x6E event at {report['event_start_ms']/1000:.3f}s / serial {report['serial']}",fill=(244,235,209))
    d.text((8,26),'Real UO sprites; binary-verified 62 ms threshold; epoch assumed 0',fill=(235,172,126))
    for i,(row,im) in enumerate(zip(rows,images)):
        x=(i%columns)*w;y=55+(i//columns)*h
        d.rectangle((x+2,y+2,x+w-3,y+h-3),outline=(70,74,78))
        d.text((x+9,y+7),f"+{row['offset_ms']}ms",fill=(244,244,244))
        if im is not None:
            tile=im.copy();tile.thumbnail((w-12,108),Image.Resampling.NEAREST)
            out.paste(tile,(x+(w-tile.width)//2,y+28+(112-tile.height)//2),tile)
        d.text((x+9,y+143),f"group {row.get('pose_action','?')} / frame {row.get('sprite_frame_index','?')}",fill=(181,211,184))
    path.parent.mkdir(parents=True,exist_ok=True);out.save(path)


def save_trace(report,frames,out_dir:Path,stem:str):
    out_dir.mkdir(parents=True,exist_ok=True)
    (out_dir/f'{stem}.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    fields=list(dict.fromkeys(k for row in report['rows'] for k in row))
    with (out_dir/f'{stem}.csv').open('w',newline='',encoding='utf-8') as f:
        cw=csv.DictWriter(f,fieldnames=fields);cw.writeheader();cw.writerows(report['rows'])
    storyboard(report,frames,out_dir/f'{stem}.png')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path);p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--time-ms',type=int,default=11205);p.add_argument('--serial',type=lambda s:int(s,0))
    p.add_argument('--window-ms',type=int,default=800);p.add_argument('--step-ms',type=int,default=50)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--stem',default='trace')
    a=p.parse_args()
    report,frames=sample_event(a.rpv,a.assets,a.time_ms,a.serial,a.window_ms,a.step_ms)
    save_trace(report,frames,a.out,a.stem)
    print(json.dumps({k:v for k,v in report.items() if k!='rows'},indent=2))
if __name__=='__main__':main()
