#!/usr/bin/env python3
"""Experimental Razor RPV -> UO-art landscape/animation/sound preview (NOT finished MP4 exporter).

Needs lawful UO assets. No Razor, OBS, active UO client, or Defiance server required.
Terrain and world statics use game files; mobile markers are still diagnostic.
"""
from __future__ import annotations
import argparse
import math
from pathlib import Path
import subprocess
import tempfile
import json
from typing import Iterable
from functools import lru_cache

from PIL import Image,ImageDraw,ImageFont

from offline_rpv import WorldState,visual_mobile_position
from rpv_inspector import inspect,parse_events
from uo_assets import ArtSource,MapSource
from uo_animation import AnimationSource,facing_to_stored,mirrored_frame
from rpv_historical_animation import select_pose, frame_for_action
from uo_legacy_actions import LegacyActionResolver
from uo_sound import SoundBank,extract_sound_events,mix_sounds
from uo_equipment import TileDataBank,HueBank,equipment_render_plan,BEHIND_BODY

class ArtRenderer:
    def __init__(self,assets:Path,facet:int=0,width:int=960,height:int=720,
                 map_width:int|None=None,map_height:int=4096,radius:int=22,debug_overlays:bool=False,
                 tiledata_format:str="auto", camera_offset_x:int=0, camera_offset_y:int=0):
        self.w=width;self.h=height;self.radius=radius
        self.camera_offset_x=camera_offset_x;self.camera_offset_y=camera_offset_y
        self._terrain_padding=32
        self.debug_overlays=debug_overlays
        self.visual_effect_sprites=0
        self.debug_effect_markers=0
        self.art=ArtSource(assets)
        self.animation=AnimationSource(assets)
        self.action_resolver=LegacyActionResolver(assets)
        self.action_mapped_draws=0
        self.action_high_draws=0
        self.tiledata=TileDataBank(assets,tiledata_format)
        self.hues=HueBank(assets)
        self.equipment_sprite_hits=0
        self.equipment_sprite_misses=0
        self.equipment_metadata_hits=0
        self.sprite_hits=0
        self.sprite_misses=0
        self.animation_error_examples=[]
        self.map=MapSource(assets,facet,map_width,map_height)
        self.missing_ids=set()
        self._terrain_cache_draws=0
        self._static_hue_cache_draws=0
        try:self.font=ImageFont.truetype('DejaVuSans.ttf',12)
        except OSError:self.font=ImageFont.load_default()

    @lru_cache(maxsize=12)
    def _terrain_base(self,px:int,py:int,pz:int)->Image.Image:
        """Cache tile-only imagery. Does not include statics, sprites or mutable UI."""
        self._terrain_cache_draws+=1
        pad=self._terrain_padding
        im=Image.new('RGBA',(self.w+2*pad,self.h+2*pad),(0,0,0,255))
        ox=self.w//2+self.camera_offset_x+pad;oy=self.h//2+self.camera_offset_y+pad
        r=self.radius
        tiles=[]
        for yy in range(max(0,py-r),min(self.map.height-1,py+r)+1):
            for xx in range(max(0,px-r),min(self.map.width-1,px+r)+1):
                if abs(xx-px)+abs(yy-py)>r*2:continue
                sq=self.map.terrain(xx,yy)
                if sq:
                    dx=xx-px;dy=yy-py
                    sx=round(ox+(dx-dy)*22)
                    sy=round(oy+(dx+dy)*22-(sq.z-pz)*4)
                    if -44<=sx<=im.width+44 and -44<=sy<=im.height+44:
                        tiles.append((xx+yy,xx,yy,sq,sx,sy))
        for _,_,_,sq,sx,sy in sorted(tiles):
            sprite=self.art.get(sq.art_id,land=True)
            if sprite:
                _clipped_paste(im,sprite,sx-22,sy-22)
            else:
                self.missing_ids.add(('land',sq.art_id))
        return im

    @lru_cache(maxsize=768)
    def _item_sprite(self,art_id:int,hue:int):
        """Cache immutable client item art, including original hue transforms."""
        self._static_hue_cache_draws+=1
        sprite=self.art.get(art_id,land=False)
        if sprite is None:return None
        return self.hues.apply_hue(sprite,hue) if hue else sprite

    def draw(self,world:WorldState,t_ms:int|None=None)->Image.Image:
        """Game world, without external window title, Windows desktop or OBS music.
        Mobile sprites and provisional worn-equipment layers are loaded where supported.
        """
        if t_ms is None:t_ms=getattr(world,'time_ms',0)
        px,py,pz=world.player.x,world.player.y,world.player.z
        camera_x,camera_y,camera_z=visual_mobile_position(world.player,t_ms)
        # Cached, overscanned terrain follows recorded camera;
        # a padded source avoids black slivers when the camera shifts a tile.
        camera_dx=round(((px-camera_x)-(py-camera_y))*22)
        camera_dy=round(((px-camera_x)+(py-camera_y))*22-(pz-camera_z)*4)
        pad=self._terrain_padding
        im=self._terrain_base(px,py,pz).crop((pad-camera_dx,pad-camera_dy,
                                               pad-camera_dx+self.w,pad-camera_dy+self.h))
        ox=self.w//2+self.camera_offset_x;oy=self.h//2+self.camera_offset_y
        def project(x,y,z):
            dx=x-camera_x;dy=y-camera_y
            return round(ox+(dx-dy)*22),round(oy+(dx+dy)*22-(z-camera_z)*4)
        r=self.radius
        # Mobile sprites now participate in back-to-front sorting with map statics,
        # instead of being drawn on top of every wall and foreground object.
        drawables=[]
        fixed=self.map.static_area(px-r,py-r,px+r,py+r)
        for obj in fixed:
            drawables.append((obj.x+obj.y,obj.z,obj.x,obj.y,'map_static',obj))
        for obj in world.items.values():
            if obj.parent or abs(obj.x-px)>r or abs(obj.y-py)>r:continue
            drawables.append((obj.x+obj.y,obj.z,obj.x,obj.y,'rpv_dynamic',obj))
        for mob in world.mobiles.values():
            if abs(mob.x-px)>r+1 or abs(mob.y-py)>r+1:continue
            vx,vy,vz=visual_mobile_position(mob,t_ms)
            drawables.append((vx+vy,vz,vx,vy,'mobile',mob))
        d=ImageDraw.Draw(im)
        for _,z,x,y,kind,obj in sorted(drawables,key=lambda v:(v[0],v[1],{'map_static':0,'rpv_dynamic':1,'mobile':2}[v[4]])):
            sx,sy=project(x,y,z)
            if not (-300<sx<self.w+300 and -300<sy<self.h+300):continue
            if kind=='mobile':
                mob=obj
                # A single recorded action/frame selection is shared by body
                # and equipment. Unknown high action IDs are not guessed.
                _bank,_body,_hue=self.animation.resolve(getattr(mob,'body',400))
                def map_action(raw):
                    return self.action_resolver.resolve(getattr(mob,'body',400),raw,_body).group
                pose=select_pose(mob,t_ms,action_mapper=map_action)
                if pose.source=='packet_0x6e_client_group':
                    self.action_mapped_draws+=1
                    if pose.raw_action is not None and pose.raw_action>34:
                        self.action_high_draws+=1
                action=pose.action
                direction,mirror=facing_to_stored(getattr(mob,'direction',0))
                try:
                    frames=self.animation.get(getattr(mob,'body',400),action,direction)
                except ValueError as exc:
                    frames=None
                    if len(self.animation_error_examples)<8:
                        self.animation_error_examples.append(f'body={mob.body} action={action}: {exc}')
                # The linked item-animation IDs come from tiledata.mul;
                # raw ground-art IDs from the packet are NOT animation bodies.
                layers=equipment_render_plan(mob,world.items,self.tiledata)
                self.equipment_metadata_hits+=len(layers)
                prepared=[]
                for layer,serial,body_id,hue in layers:
                    try:
                        seq=self.animation.get(self.animation.resolve_equipment_id(mob.body,body_id),action,direction)
                    except ValueError as exc:
                        seq=None
                        if len(self.animation_error_examples)<8:
                            self.animation_error_examples.append(f'equipment body={body_id}: {exc}')
                    if seq:
                        ef=mirrored_frame(seq[frame_for_action(pose,len(seq))],mirror)
                        prepared.append((layer,ef,hue))
                    else:self.equipment_sprite_misses+=1
                def paste_frame(af, hue=0):
                    sprite=self.hues.apply_hue(af.image,hue) if hue else af.image
                    # Shared world-origin positioning; exact ClassicUO pixel
                    # offsets and depth order still require real-asset validation.
                    _clipped_paste(im,sprite,sx-sprite.width//2+af.center_x,sy-sprite.height+af.center_y)
                for layer,af,hue in prepared:
                    if layer in BEHIND_BODY:
                        paste_frame(af,hue)
                        self.equipment_sprite_hits+=1
                if frames:
                    frame=mirrored_frame(frames[frame_for_action(pose,len(frames))],mirror)
                    paste_frame(frame,self.animation.resolve(mob.body)[2] or getattr(mob,"hue",0))
                    self.sprite_hits+=1
                else:
                    self.sprite_misses+=1
                    if not (3<=sx<self.w-3 and 3<=sy<self.h-3):continue
                    me=mob.serial==world.player_serial
                    color=(242,188,73,255) if me else (114,234,170,255)
                    d.ellipse((sx-4,sy-4,sx+4,sy+4),outline=color,width=2)
                for layer,af,hue in prepared:
                    if layer not in BEHIND_BODY:
                        paste_frame(af,hue)
                        self.equipment_sprite_hits+=1
                # Unknown serial numbers are implementation diagnostics, not UO nameplates.
                if mob.name:
                    d.text((sx+5,sy-19),mob.name,font=self.font,fill=(242,188,73,255) if mob.serial==world.player_serial else (114,234,170,255),stroke_width=1,stroke_fill=(0,0,0,255))
                if self.debug_overlays and getattr(mob,"equipment",None):
                    # Diagnostic only: these are NOT the original wearable sprites.
                    n=len(mob.equipment)
                    d.text((sx+5,sy-6),f'{n} worn',font=self.font,fill=(255,223,149,255),stroke_width=1,stroke_fill=(0,0,0,255))
            else:
                art_id = obj.art_id if kind == 'map_static' else obj.art
                # Invisible markers have valid decorative label art in some
                # patched clients, but are not drawn by UO's game scene.
                if art_id in (1, 8601, 8612):
                    continue
                hue = getattr(obj, 'hue', 0)
                sprite = self._item_sprite(art_id, hue)
                if sprite:
                    _clipped_paste(im, sprite, sx-sprite.width//2, sy-sprite.height)
                else:
                    self.missing_ids.add((kind, art_id))
        self._draw_effects(im,world,t_ms,project)
        return im.convert('RGB')

    def _draw_effects(self,im:Image.Image,world:WorldState,t_ms:int,project):
        """Experimental graphical-effect placement: correct packet anchors, approximate lifetime.

        This is intentionally NOT presented as client-equivalent animation timing.
        With debug overlays off, missing effect art produces no synthetic graphics.
        """
        for effect in reversed(getattr(world,"effects",())):
            age=t_ms-effect.start_ms
            if age>3000:break
            if age<0 or age>effect.lifetime_ms:continue
            x,y,z=effect.source_x,effect.source_y,effect.source_z
            if effect.kind==3 and effect.source_serial in world.mobiles:
                m=world.mobiles[effect.source_serial]
                x,y,z=m.x,m.y,m.z
            elif effect.kind==0:
                # Moving projectile: linear interpolation approximates original
                # spell motion; exact per-effect speed rules still need work.
                progress=min(1.,age/effect.lifetime_ms)
                x=round(x+(effect.target_x-x)*progress)
                y=round(y+(effect.target_y-y)*progress)
                z=round(z+(effect.target_z-z)*progress)
            if abs(x-world.player.x)>40 or abs(y-world.player.y)>40:continue
            sx,sy=project(x,y,z)
            if not (-100<=sx<self.w+100 and -100<=sy<self.h+100):continue
            sprite=self.art.get(effect.graphic,land=False)
            if sprite:
                _clipped_paste(im,sprite,sx-sprite.width//2,sy-sprite.height//2)
                self.visual_effect_sprites+=1
            elif self.debug_overlays:
                d=ImageDraw.Draw(im)
                radius=6+((age//70)%5)*2
                d.ellipse((sx-radius,sy-radius,sx+radius,sy+radius),outline=(255,180,35,255),width=2)
                d.text((sx+radius+2,sy-9),f'FX {effect.graphic:04X}',font=self.font,fill=(255,210,100,255),stroke_width=1,stroke_fill=(0,0,0,255))
                self.debug_effect_markers+=1

    def close(self):
        self._terrain_base.cache_clear()
        self._item_sprite.cache_clear()
        self.art.close();self.map.close();self.animation.close()

def _clipped_paste(dest:Image.Image,sprite:Image.Image,x:int,y:int):
    dx0=max(0,x);dy0=max(0,y);dx1=min(dest.width,x+sprite.width);dy1=min(dest.height,y+sprite.height)
    if dx0>=dx1 or dy0>=dy1:return
    crop=sprite.crop((dx0-x,dy0-y,dx1-x,dy1-y))
    dest.alpha_composite(crop,(dx0,dy0))

def make_world(info,events,t:int)->WorldState:
    world=WorldState(info['world'])
    raw=info['raw']
    for event in events:
        if event['time_ms']>t:break
        start=event['raw_offset'];n=event['packet_size']
        world.apply(raw[start:start+n],event['time_ms'])
    return world

def run(args):
    info=inspect(args.rpv)
    if info['format_version']!=4 or not info['md5_valid']:
        raise ValueError('This stage requires an intact Razor RPV v4 file')
    parsed=parse_events(info)
    if not parsed['complete']:raise ValueError('Unable to parse entire packet stream')
    renderer=ArtRenderer(args.assets,args.facet,args.width,args.height,args.map_width,args.map_height,args.radius,args.debug_overlays,args.tiledata_format)
    try:
        at_ms=max(0,round(args.start*1000))
        if at_ms>=info['duration_ms']:raise ValueError('start position beyond RPV duration')
        world=make_world(info,parsed['events'],at_ms)
        if args.png:
            renderer.draw(world,at_ms).save(args.png)
            print('Wrote art-aware preview:',args.png)
        if args.mp4:
            if args.seconds<=0:raise ValueError('seconds must be positive')
            end=min(info['duration_ms'],at_ms+int(args.seconds*1000))
            frames=math.ceil((end-at_ms)*args.fps/1000)
            temp_audio=None
            if args.with_sfx:
                temp_audio=tempfile.TemporaryDirectory(prefix="rpv_audio_")
                audio_path=Path(temp_audio.name)/"sound_effects_only.wav"
                sfx_events=extract_sound_events(info,parsed,at_ms,end)
                with SoundBank(args.sfx_assets or args.assets) as soundbank:
                    audio_report=mix_sounds(sfx_events,soundbank,audio_path,at_ms,end)
                print("Sound-effect-only audio report:",json.dumps(audio_report))
                if audio_report["mixed"]==0:
                    temp_audio.cleanup()
                    raise RuntimeError("No sound effects could be mixed: check your original game sound assets")
            cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo',
                 '-pix_fmt','rgb24','-s',f'{args.width}x{args.height}','-r',str(args.fps),
                 '-i','-']
            if args.with_sfx:
                cmd += ['-i',str(audio_path)]
            cmd += ['-c:v','libx264','-preset','veryfast','-crf','24','-pix_fmt','yuv420p']
            if args.with_sfx:
                cmd += ['-c:a','aac','-b:a','96k','-map','0:v:0','-map','1:a:0']
            else:
                cmd += ['-an']
            cmd += ['-movflags','+faststart',str(args.mp4)]
            proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stderr=subprocess.PIPE)
            future=(e for e in parsed['events'] if e['time_ms']>at_ms)
            next_ev=next(future,None)
            try:
                for i in range(frames):
                    t=at_ms+round(1000*i/args.fps)
                    while next_ev and next_ev['time_ms']<=t:
                        off=next_ev['raw_offset'];n=next_ev['packet_size']
                        world.apply(info['raw'][off:off+n],next_ev['time_ms'])
                        next_ev=next(future,None)
                    proc.stdin.write(renderer.draw(world,t).tobytes())
                proc.stdin.close()
                errors=proc.stderr.read();code=proc.wait()
                if code:raise RuntimeError(errors.decode('utf-8','replace')[-1500:])
            except BaseException:
                proc.kill();proc.wait();raise
            finally:
                if temp_audio is not None:temp_audio.cleanup()
            print('Wrote art-aware preview MP4:',args.mp4)
        print(f'Unresolved art IDs in sampled area: {len(renderer.missing_ids)} (may be expected with incomplete assets)')
        if renderer.missing_ids:print('First missing IDs:',sorted(renderer.missing_ids)[:12])
        print(f'Animation draw hits={renderer.sprite_hits} (MUL groups={renderer.animation.mul_hits}, UOP groups={renderer.animation.uop_hits}), mobile marker fallbacks={renderer.sprite_misses}; per-bank={renderer.animation.hit_by_bank}')
        print(f'Worn equipment: metadata links={renderer.equipment_metadata_hits}; drawn layers={renderer.equipment_sprite_hits}; missing animation groups={renderer.equipment_sprite_misses}')
        print(f'Graphical-effect sprites={renderer.visual_effect_sprites}, diagnostic markers={renderer.debug_effect_markers}')
        if renderer.animation_error_examples:print('Animation decode warnings:',renderer.animation_error_examples)
        print('NOTE: Equipment layers are provisionally composited; per-direction occlusion and accurate ClassicUO animation alignment are NOT validated.')
        if args.with_sfx:print('NOTE: Audio uses approximate distance attenuation, not validated against original UO playback.')
    finally:renderer.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Experimental RPV game art/sound preview; graphics and sound are not yet validated against real client files')
    p.add_argument('rpv',type=Path)
    p.add_argument('--assets',type=Path,required=True,help='Officially obtained UO classic game-data directory')
    p.add_argument('--png',type=Path)
    p.add_argument('--mp4',type=Path)
    p.add_argument('--start',type=float,default=3)
    p.add_argument('--seconds',type=float,default=5)
    p.add_argument('--fps',type=int,default=10)
    p.add_argument('--facet',type=int,default=0)
    p.add_argument('--width',type=int,default=960)
    p.add_argument('--height',type=int,default=720)
    p.add_argument('--map-width',type=int)
    p.add_argument('--map-height',type=int,default=4096)
    p.add_argument('--radius',type=int,default=22)
    p.add_argument('--tiledata-format',choices=['auto','old','new'],default='auto',help='Override ambiguous old/new tiledata.mul layouts')
    p.add_argument('--debug-overlays',action='store_true',help='Diagnostic effects and worn-equipment counts; NOT authentic game graphics')
    p.add_argument('--with-sfx',action='store_true',help='Mux 0x54-triggered effects using client sound data; no background music')
    p.add_argument('--sfx-assets',type=Path,help='Optional separate client sound bank directory (defaults to --assets)')
    opts=p.parse_args()
    if not(opts.png or opts.mp4):p.error('select --png or --mp4')
    if opts.width%2 or opts.height%2 or opts.fps<1 or opts.fps>60:p.error('dimensions must be even; fps 1–60')
    if opts.with_sfx and not opts.mp4:p.error('--with-sfx requires --mp4')
    run(opts)
