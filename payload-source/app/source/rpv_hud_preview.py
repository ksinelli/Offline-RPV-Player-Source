#!/usr/bin/env python3
"""Add original UO classic-client status/minimap gumps to an offline RPV render.

The art is exact for supplied game assets; the *placements* are calibrated
approximately against the user's OBS reference, not encoded in the RPV.
The minimap's internal maze pixels and journal layout are preliminary. No
application title bar, Windows taskbar, OBS overlay or background music.
"""
from __future__ import annotations
import argparse
from collections import Counter
import json
import math
import tempfile
from pathlib import Path
import subprocess
import sys
from PIL import Image, ImageDraw, ImageFont
from offline_rpv import WorldState,be16,be32
from rpv_inspector import inspect,parse_events
from rpv_art_preview import ArtRenderer
from uo_gumps import GumpSource
from uo_fonts import ClassicFontBank
from uo_sound import SoundBank, extract_sound_events, mix_sounds


class HudWorldState(WorldState):
    def __init__(self, raw_world):
        super().__init__(raw_world)
        # Rates from 0xA1 health, 0xA2 mana, 0xA3 stamina packets.
        # Present only when a valid matching server packet has been processed.
        self.vitals={}
        self.vitals_update_count=Counter()
    def apply(self, packet, t):
        super().apply(packet, t)
        if len(packet)==9 and packet[0] in (0xa1,0xa2,0xa3):
            typ=packet[0]
            serial=be32(packet,1)
            maximum=be16(packet,5)
            current=be16(packet,7)
            if maximum>0 and current<=maximum:
                self.vitals[(serial,typ)]=(current,maximum,t)
                self.vitals_update_count[typ]+=1

class HudRenderer(ArtRenderer):
    def __init__(self, assets:Path, **kwargs):
        super().__init__(assets, **kwargs)
        self.gumps=GumpSource(assets)
        for gid in (0x803,0x805,0x806,5010):
            if self.gumps.get(gid) is None:
                raise ValueError(f'Missing required classic UO UI gump {gid}')
        self.classic_fonts=ClassicFontBank(assets/'fonts.mul') if (assets/'fonts.mul').is_file() else None
        try:self.journal_font=ImageFont.truetype('DejaVuSans.ttf',13)
        except OSError:self.journal_font=ImageFont.load_default()
        self.ui_draws=Counter()

    def draw(self,world:HudWorldState,t_ms:int|None=None):
        im=super().draw(world,t_ms).convert('RGBA')
        if t_ms is None:t_ms=world.time_ms
        # Fixed player status HUD. Placement is an OBS-referenced approximation.
        bar_x=round(self.w*.354)
        bar_y=8
        bar=self.gumps.get(0x803)
        im.alpha_composite(bar, (bar_x,bar_y))
        self.ui_draws['authentic_status_background']+=1
        for typ,row in ((0xa1,0),(0xa2,1),(0xa3,2)):
            x=bar_x+34;y=bar_y+12+13*row
            red=self.gumps.get(0x805)
            blue=self.gumps.get(0x806)
            im.alpha_composite(red,(x,y))
            vital=world.vitals.get((world.player_serial,typ))
            if vital is None and typ==0xa1 and world.player.hits_max>0:
                vital=(world.player.hits,world.player.hits_max,0)
            if vital is not None:
                current,maximum,_=vital
                visible=round(blue.width*max(0,min(1,current/maximum)))
                if visible:im.alpha_composite(blue.crop((0,0,visible,blue.height)),(x,y))
                self.ui_draws['vital_value_from_packets_or_snapshot']+=1
            else:
                self.ui_draws['vital_value_unknown']+=1
        # Classic radar frame. This is genuine artwork. Its underlying walls
        # use a rough map projection, not ClassicUO's full radar map pipeline.
        radar=self.gumps.get(5010)
        rx=round(self.w*.553)
        ry=4
        data=self._approximate_radar(world)
        # The genuine gump deliberately has an opaque dark centre. Composite
        # the provisional radar pixels *after* the frame, but only within its
        # centre opening so they cannot overwrite the decorative metal rim.
        im.alpha_composite(radar,(rx,ry))
        mask=Image.new('L',(200,200),0)
        ImageDraw.Draw(mask).ellipse((35,35,165,165),fill=255)
        data.putalpha(Image.composite(data.getchannel('A'),Image.new('L',(200,200),0),mask))
        im.alpha_composite(data,(rx,ry))
        self.ui_draws['authentic_minimap_frame']+=1
        self._journal(im,world,t_ms)
        return im.convert('RGB')

    def _approximate_radar(self,world:HudWorldState):
        im=Image.new('RGBA',(200,200),(0,0,0,0))
        d=ImageDraw.Draw(im)
        px,py=world.player.x,world.player.y
        # This is intentionally a simplified maze sketch, not copied from OBS.
        objs=list(world.items.values())
        static=self.map.static_area(px-25,py-25,px+25,py+25)
        for obj in [*static,*objs]:
            if getattr(obj,'parent',0):continue
            graphic = obj.art if hasattr(obj,'art') else obj.art_id
            meta=self.tiledata.item(graphic)
            name=meta.name.lower() if meta else ''
            if not ('wall' in name or 'stone' in name or 'stairs' in name): continue
            dx=obj.x-px;dy=obj.y-py
            if abs(dx)>26 or abs(dy)>26:continue
            x=100+round((dx-dy)*2.3)
            y=100+round((dx+dy)*2.3)
            if (x-100)**2+(y-100)**2>70**2:continue
            if 'wall' in name:fill=(104,105,99,255)
            elif 'stairs' in name:fill=(92,94,90,255)
            else:fill=(57,61,55,255)
            d.rectangle((x-2,y-2,x+2,y+2),fill=fill)
        return im

    def _journal(self, im, world, t_ms):
        """Draw recorded speech using original UO ASCII bitmap font when present.

        RPV does not preserve every Razor/client-local journal message; we do
        not copy text from the OBS capture or invent historic chat messages.
        """
        recent=[(time,text) for time,text in world.chat if 0<=t_ms-time<=11000]
        if not recent:return
        # The OBS reference has the in-game journal above the bottom edge,
        # not tucked into the bottommost 20px as in v0.12.
        bottom=round(self.h*.913)
        lines=[]
        font=9
        max_width=round(self.w*.34)
        for _,text in recent[-9:]:
            words=text.split()
            line=''
            for word in words:
                candidate=(line+' '+word).strip()
                if self.classic_fonts:
                    width=self.classic_fonts.text_mask(font,candidate).width
                else:
                    width=len(candidate)*7
                if line and width>max_width:
                    lines.append(line)
                    line=word
                else:
                    line=candidate
            if line:lines.append(line)
        d=ImageDraw.Draw(im)
        for idx,line in enumerate(lines[-7:][::-1]):
            y=bottom-20*idx
            if y<self.h*.69:break
            color=(88,184,71,255) if line.startswith(('System:','Party:')) else (219,215,206,255)
            if self.classic_fonts:
                self.classic_fonts.draw(im,line,5,y,font=font,color=color,shadow=True)
                self.ui_draws['authentic_font_journal_lines']+=1
            else:
                d.text((5,y),line,font=self.journal_font,fill=color,stroke_width=1,stroke_fill=(0,0,0))
                self.ui_draws['fallback_font_journal_lines']+=1


def world_at(info,events,time_ms):
    world=HudWorldState(info['world'])
    for e in events:
        if e['time_ms']>time_ms:break
        o=e['raw_offset'];world.apply(info['raw'][o:o+e['packet_size']],e['time_ms'])
    return world

def execute(args):
    info=inspect(args.rpv)
    if not info['md5_valid']:raise ValueError('RPV MD5 did not verify')
    parsed=parse_events(info)
    if not parsed['complete']:raise ValueError('RPV packet parse incomplete')
    events=parsed['events']
    if getattr(args,'layout_mode','legacy')=='client':
        from rpv_client_canvas import ClientCanvasRenderer
        from rpv_viewport_profiles import resolve_profile
        layout,profile_info=resolve_profile(args.rpv,getattr(args,'layout_profiles',None),
                     getattr(args,'viewport_width',None),getattr(args,'viewport_height',None),
                     args.width,args.height,getattr(args,'layout_config',None))
        args.width=layout.canvas_width
        args.height=layout.canvas_height
        renderer=ClientCanvasRenderer(args.assets,layout=layout,radius=args.radius,
                     camera_offset_x=args.camera_x,camera_offset_y=args.camera_y)
    else:
        args.width=args.width or 960
        args.height=args.height or 720
        renderer=HudRenderer(args.assets,width=args.width,height=args.height,radius=args.radius,
                     camera_offset_x=args.camera_x,camera_offset_y=args.camera_y)
    start_ms=round(args.start*1000)
    if start_ms<0 or start_ms>=info['duration_ms']:raise ValueError('Start timestamp outside recording')
    world=world_at(info,events,start_ms)
    try:
        if args.png:
            args.png.parent.mkdir(parents=True, exist_ok=True)
            renderer.draw(world,start_ms).save(args.png)
        if args.mp4:
            args.mp4.parent.mkdir(parents=True, exist_ok=True)
            end=min(info['duration_ms'],start_ms+round(args.seconds*1000))
            frames=math.ceil((end-start_ms)*args.fps/1000)
            audio_tmp=None
            audio_report=None
            if args.with_sfx:
                audio_tmp=tempfile.TemporaryDirectory(prefix='uo_sfx_')
                audio_path=Path(audio_tmp.name)/'original_uo_effects_only.wav'
                sfx=extract_sound_events(info,parsed,start_ms,end)
                with SoundBank(args.assets) as bank:
                    audio_report=mix_sounds(sfx,bank,audio_path,start_ms,end)
            cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo',
                 '-pix_fmt','rgb24','-s',f'{args.width}x{args.height}','-r',str(args.fps),'-i','-']
            if args.with_sfx:
                cmd+=['-i',str(audio_path)]
            cmd+=['-c:v','libx264','-preset','veryfast','-crf','24','-pix_fmt','yuv420p']
            if args.with_sfx:
                cmd+=['-c:a','aac','-b:a','96k','-map','0:v:0','-map','1:a:0']
            else:
                cmd+=['-an']
            cmd+=['-movflags','+faststart',str(args.mp4)]
            process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stderr=subprocess.PIPE)
            pending=(e for e in events if e['time_ms']>start_ms)
            next_event=next(pending,None)
            try:
                for i in range(frames):
                    t=start_ms+round(i*1000/args.fps)
                    while next_event and next_event['time_ms']<=t:
                        p=next_event['raw_offset']
                        world.apply(info['raw'][p:p+next_event['packet_size']], next_event['time_ms'])
                        next_event=next(pending,None)
                    process.stdin.write(renderer.draw(world,t).tobytes())
                process.stdin.close()
                err=process.stderr.read();code=process.wait()
                if code:raise RuntimeError(f'ffmpeg failed: {err.decode("utf-8","replace")[-1000:]}')
            except BaseException:
                process.kill();process.wait();raise
            finally:
                if audio_tmp is not None:audio_tmp.cleanup()

    finally:
        report={'rpv_md5_valid':info['md5_valid'],'rpv_duration_ms':info['duration_ms'],
                'gumps_loaded':renderer.gumps.loaded,'ui_draw_counts':dict(renderer.ui_draws),
                'authentic_character_draw_events':renderer.sprite_hits,
                'character_marker_fallbacks':renderer.sprite_misses,
                'wearable_draw_events':renderer.equipment_sprite_hits,
                'wearable_missing_events':renderer.equipment_sprite_misses,
                'server_vital_updates':dict(world.vitals_update_count),
                'camera_offset_px':[args.camera_x,args.camera_y],
                'motion_interpolation_ms':0,
                'position_timing_mode':'recorded_packets_no_fabricated_interpolation',
                'layout_mode':getattr(args,'layout_mode','legacy'),
                'viewport_profile':profile_info if getattr(args,'layout_mode','legacy')=='client' else None,
                'layout': __import__('dataclasses').asdict(renderer.layout) if hasattr(renderer,'layout') else None,
                'original_uo_font_loaded':renderer.classic_fonts is not None,
                'authentic_sound_effects':audio_report if args.mp4 and args.with_sfx else None,
                'limitations':['UI layout is OBS-referenced approximation; world camera -28px offset is scene-specific',
                               'radar interior geometry is provisional',
                               'journal is limited to recorded speech packets; original UO ASCII font used when provided',
                               'camera, lighting and occlusion do not yet match historical client',
                               'audio includes only recorded sound effects when --with-sfx is set; timing/attenuation not historically exact']}
        if args.report:
            args.report.parent.mkdir(parents=True,exist_ok=True)
            args.report.write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps(report,indent=2))
        renderer.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Offline RPV authentic UO gump/animation preview')
    p.add_argument('rpv',type=Path)
    p.add_argument('--assets',required=True,type=Path)
    p.add_argument('--start',type=float,default=3)
    p.add_argument('--camera-x',type=int,default=-28, help='OBS-referenced world-only horizontal adjustment')
    p.add_argument('--camera-y',type=int,default=0, help='OBS-referenced world-only vertical adjustment')
    p.add_argument('--with-sfx',action='store_true',help='Include only RPV-triggered UO sound effects; no music')
    p.add_argument('--seconds',type=float,default=3)
    p.add_argument('--fps',type=int,default=8)
    p.add_argument('--width',type=int,help='Optional full client canvas width; auto derived from viewport by default')
    p.add_argument('--height',type=int,help='Optional full client canvas height; auto derived from viewport by default')
    p.add_argument('--layout-mode',choices=['client','legacy'],default='client',help='Client: separate viewport and black UI margins; legacy: HUD over world')
    p.add_argument('--layout-config',type=Path,help='Advanced JSON file overriding gump/viewport coordinates')
    p.add_argument('--layout-profiles',type=Path,help='Per-RPV SHA256 profiles JSON, defaults unknown RPVs to 1024x768')
    p.add_argument('--viewport-width',type=int,help='Override this RPV\'s viewport width')
    p.add_argument('--viewport-height',type=int,help='Override this RPV\'s viewport height')
    p.add_argument('--radius',type=int,default=22)
    p.add_argument('--png',type=Path)
    p.add_argument('--mp4',type=Path)
    p.add_argument('--report',type=Path)
    args=p.parse_args()
    if not (args.png or args.mp4):p.error('Select --png and/or --mp4')
    if (args.width is not None and args.width%2) or (args.height is not None and args.height%2) or not 1<=args.fps<=60:
        p.error('Even dimensions and fps 1–60 required')
    execute(args)
