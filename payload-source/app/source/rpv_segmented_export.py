#!/usr/bin/env python3
"""RPV v0.22: resumable client action-group video + continuous SFX.

Outputs only RPV-derived scene and optionally sound effects, with no Razor,
Ultima Online client, desktop capture, or OBS audio. Does NOT reproduce the
historical client perfectly. Original game assets must be supplied separately.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import wave
from rpv_inspector import inspect, parse_events
from uo_sound import RATE, SoundBank, extract_sound_events, mix_sounds

PIPELINE_VERSION = 23


def renderer_source_fingerprint() -> str:
    """Invalidate cached segments if the rendering implementation changes."""
    here = Path(__file__).parent
    files = ('rpv_viewport_profiles.py','rpv_client_canvas.py', 'rpv_hud_preview.py', 'rpv_art_preview.py',
             'offline_rpv.py', 'rpv_historical_animation.py', 'uo_legacy_actions.py', 'uo_animation.py', 'uo_uop_animation.py',
             'uo_assets.py', 'uo_equipment.py', 'uo_fonts.py', 'uo_gumps.py')
    digest = hashlib.sha256()
    for filename in files:
        digest.update(filename.encode('utf-8'))
        digest.update((here / filename).read_bytes())
    return digest.hexdigest()


def segments_for(duration_ms: int, fps: int, chunk_seconds: float):
    return segments_for_range(duration_ms,fps,chunk_seconds,0.0,None)


def segments_for_range(duration_ms: int, fps: int, chunk_seconds: float, start: float, seconds: float | None):
    if not 1 <= fps <= 60 or duration_ms <= 0 or chunk_seconds <= 0 or start < 0:
        raise ValueError('Invalid duration, FPS, chunk duration, or start time')
    total_frames = math.ceil(duration_ms*fps/1000)
    first = round(start*fps)
    if first >= total_frames:
        raise ValueError('Start outside recording')
    if seconds is not None and seconds <= 0:
        raise ValueError('Excerpt duration must be positive')
    last = min(total_frames, math.ceil((start + seconds)*fps)) if seconds is not None else total_frames
    span = max(1, round(chunk_seconds*fps))
    for i, first_frame in enumerate(range(first,last,span)):
        n=min(span,last-first_frame)
        yield {'part':i,'first_frame':first_frame,'frames':n,
               'start':first_frame/fps,'seconds':n/fps}


def probe_video(path: Path, expected_frames: int, width: int, height: int, fps: int, with_audio: bool):
    if not path.is_file() or path.stat().st_size<1000:return False
    cmd=['ffprobe','-v','error','-count_frames','-show_entries','stream=codec_type,codec_name,nb_read_frames,width,height,r_frame_rate',
         '-of','json',str(path)]
    try:
        value=json.loads(subprocess.check_output(cmd,stderr=subprocess.STDOUT,timeout=40))
        video=[s for s in value['streams'] if s.get('codec_type')=='video']
        aud=[s for s in value['streams'] if s.get('codec_type')=='audio']
        if len(video)!=1 or bool(aud)!=with_audio:return False
        v=video[0]
        num,den=map(int,v.get('r_frame_rate','0/1').split('/'))
        rate=num/den
        return (v['codec_name']=='h264' and int(v.get('nb_read_frames',-1))==expected_frames
                and v.get('width')==width and v.get('height')==height and abs(rate-fps)<0.001)
    except (ValueError,KeyError,IndexError,OSError,subprocess.SubprocessError,ZeroDivisionError):
        return False


def asset_signature(folder: Path):
    names=('artLegacyMUL.uop','map0LegacyMUL.uop','hues.mul','tiledata.mul',
           'statics0.mul','staidx0.mul','anim.mul','anim.idx','anim2.mul','anim2.idx',
           'anim3.mul','anim3.idx','anim4.mul','anim4.idx','anim5.mul','anim5.idx',
           'anim6.mul','anim6.idx','gumpartLegacyMUL.uop','soundLegacyMUL.uop',
           'fonts.mul','Anim1.def','Anim2.def','Body.def','Bodyconv.def','Equipconv.def','AnimationSequence.uop')
    out={}
    for name in names:
        p=folder/name
        if p.is_file():
            stat=p.stat();out[name]=[stat.st_size,stat.st_mtime_ns]
    return out


def fingerprint(file: Path):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def verify_wav(path: Path, start_ms:int, end_ms:int):
    if not path.exists():return False
    try:
        with wave.open(str(path),'rb') as f:
            return (f.getnchannels()==1 and f.getsampwidth()==2 and f.getframerate()==RATE
                    and f.getnframes()==math.ceil((end_ms-start_ms)*RATE/1000))
    except (OSError,EOFError,wave.Error):return False


def audio_range(spans:list[dict],fps:int):
    """One continuous WAV aligned to exact *global* video-frame boundaries."""
    if not spans:raise ValueError('No video frames')
    first=spans[0]['first_frame'];last=spans[-1]['first_frame']+spans[-1]['frames']
    return round(first*1000/fps),round(last*1000/fps)


def build_global_sound(info, parsed, assets:Path, spans:list[dict],fps:int,wav:Path,report_path:Path):
    start_ms,end_ms=audio_range(spans,fps)
    if verify_wav(wav,start_ms,end_ms) and report_path.exists():
        return json.loads(report_path.read_text())
    # Include up to four seconds before excerpt starts to preserve sound tails
    # that overlap a slice; mixer must crop pre-start PCM correctly.
    prior=max(0,start_ms-4000)
    events=extract_sound_events(info,parsed,prior,end_ms)
    with SoundBank(assets) as bank:
        report=mix_sounds(events,bank,wav,start_ms,end_ms)
    report['pre_roll_ms']=start_ms-prior
    if not verify_wav(wav,start_ms,end_ms):
        raise RuntimeError('Generated continuous audio failed WAV header verification')
    report_path.write_text(json.dumps(report,indent=2))
    return report


def export(args):
    rpv=args.rpv.resolve();assets=args.assets.resolve()
    if not rpv.is_file():raise FileNotFoundError(rpv)
    if not assets.is_dir():raise FileNotFoundError(assets)
    if not (assets/'artLegacyMUL.uop').is_file() and not (assets/'art.mul').is_file():
        raise FileNotFoundError('Original UO art files are required')
    if args.layout_mode=='client':
        from dataclasses import asdict
        from rpv_viewport_profiles import resolve_profile
        layout, profile_info=resolve_profile(rpv,args.layout_profiles,args.viewport_width,args.viewport_height,
                                            args.width,args.height,args.layout_config)
        args.width=layout.canvas_width
        args.height=layout.canvas_height
        layout_spec=asdict(layout)
    else:
        args.width=args.width or 960
        args.height=args.height or 720
        layout_spec=None
        profile_info=None
    if not (2<=args.width and 2<=args.height and args.width%2==0 and args.height%2==0):
        raise ValueError('Even nonzero width and height required')
    if args.only_first is not None and args.only_first<1:
        raise ValueError('--only-first must be at least 1')
    info=inspect(rpv)
    if not info['md5_valid']:raise ValueError('RPV failed integrity validation')
    parsed=parse_events(info)
    if not parsed['complete']:raise ValueError('RPV packet timeline not complete')
    all_spans=list(segments_for_range(info['duration_ms'],args.fps,args.chunk_seconds,args.start,args.seconds))
    spans=all_spans if args.only_first is None else all_spans[:args.only_first]
    entire_recording=(args.start==0 and args.seconds is None)
    out=args.output.resolve();work=out.parent/(out.stem+'_parts')
    work.mkdir(parents=True,exist_ok=True)
    config={'version':PIPELINE_VERSION,'renderer_source_sha256':renderer_source_fingerprint(),'rpv_sha256':fingerprint(rpv),'rpv_duration_ms':info['duration_ms'],
            'assets_dir':str(assets),'asset_signature':asset_signature(assets),
            'fps':args.fps,'width':args.width,'height':args.height,'radius':args.radius,
            'camera_x':args.camera_x,'camera_y':args.camera_y,'historical_cadence_status':'legacy_0x6e_group_translation_anim1_anim2_def_plus_modulo_tick_provisional_no_interpolation',
            'layout_mode':args.layout_mode,'layout_spec':layout_spec,'profile_info':profile_info,
            'with_sfx':args.with_sfx,'sfx_strategy':'single_continuous_track' if args.with_sfx else 'none',
            'chunk_seconds':args.chunk_seconds,'start':args.start,'seconds':args.seconds,
            'full_part_count':len(all_spans)}
    manifest_path=work/'manifest.json'
    if manifest_path.exists():
        old=json.loads(manifest_path.read_text())
        if old['config']!=config:
            raise ValueError('Existing output parts have different settings. Change the output name or clear its parts folder.')
    else:
        manifest_path.write_text(json.dumps({'config':config,'parts':[]},indent=2))
    # Persist the fully resolved settings. Subprocesses never pick a new
    # default or a changed profile while this resumable job is running.
    if args.layout_mode=='client':
        resolved_path=work/'resolved_layout.json'
        resolved_path.write_text(json.dumps({k:v for k,v in layout_spec.items() if k not in ('canvas_width','canvas_height')},indent=2))
    parts=[];reused=0;generated=0
    for row in spans:
        number=row['part'];part=work/f'part_{number:05d}.mp4'
        # Every segment is video-only. A single audio track is added AFTER joining.
        if probe_video(part,row['frames'],args.width,args.height,args.fps,False):
            reused+=1
        else:
            tmp=work/f'part_{number:05d}.incomplete.mp4'
            if tmp.exists():tmp.unlink()
            cmd=[sys.executable,str(Path(__file__).with_name('rpv_hud_preview.py')),str(rpv),
                 '--assets',str(assets),'--start',f'{row["start"]:.9f}',
                 '--seconds',f'{row["seconds"]:.9f}','--fps',str(args.fps),
                 '--width',str(args.width),'--height',str(args.height),
                 '--radius',str(args.radius),'--camera-x',str(args.camera_x),
                 '--camera-y',str(args.camera_y),'--layout-mode',args.layout_mode,'--mp4',str(tmp)]
            if args.layout_mode=='client':
                cmd += ['--layout-config',str(resolved_path),
                        '--viewport-width',str(layout_spec['viewport_width']),
                        '--viewport-height',str(layout_spec['viewport_height'])]
            t0=time.time()
            proc=subprocess.run(cmd,capture_output=True,text=True)
            if proc.returncode or not probe_video(tmp,row['frames'],args.width,args.height,args.fps,False):
                err=(proc.stderr or proc.stdout)[-3000:]
                raise RuntimeError(f'Segment {number} failed or has bad frame count: {tmp}\n{err}')
            os.replace(tmp,part)
            generated+=1
            print(f'Encoded {part.name}: {row["frames"]} video frames in {time.time()-t0:.1f}s',flush=True)
        parts.append(part)
        manifest_path.write_text(json.dumps({'config':config,'parts':[str(p.name) for p in parts],
                                              'generated_this_run':generated,'reused_this_run':reused},indent=2))
    # Never publish an incomplete movie when running in a test-only mode,
    # even if --only-first exceeds the total number of segments.
    if args.only_first is not None:
        print(f'Partial test mode: {len(parts)} / {len(all_spans)} segments; final MP4 not published.')
        return {'generated':generated,'reused':reused,'complete':False,
                'parts':len(parts),'total_parts':len(all_spans),'manifest':str(manifest_path)}
    lst=work/'parts.txt'
    lst.write_text(''.join("file '"+p.name+"'\n" for p in parts))
    # Stream-copy video once; all components use identical H264 encoding settings.
    video_joined=work/'video_joined.mp4'
    total_frames=sum(p['frames'] for p in spans)
    if not probe_video(video_joined,total_frames,args.width,args.height,args.fps,False):
        tmp=work/'video_joined.incomplete.mp4'
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','concat','-safe','0',
                        '-i',str(lst),'-c','copy','-movflags','+faststart',str(tmp)],cwd=work,check=True)
        if not probe_video(tmp,total_frames,args.width,args.height,args.fps,False):
            raise RuntimeError('Joined video failed decoded-frame verification')
        os.replace(tmp,video_joined)
    pending=out.with_name(out.stem+'.incomplete.mp4')
    audio_report=None
    if args.with_sfx:
        wav=work/'continuous_sfx_only.wav'
        audio_report=build_global_sound(info,parsed,assets,spans,args.fps,wav,work/'audio_mix_report.json')
        # Encode ONE AAC stream, spanning every segment boundary, so effects
        # can continue smoothly from one chunk into the next.
        duration=total_frames/args.fps
        cmd=['ffmpeg','-hide_banner','-loglevel','error','-y','-i',str(video_joined),
             '-i',str(wav),'-map','0:v:0','-map','1:a:0','-c:v','copy',
             '-c:a','aac','-b:a','96k','-af','apad','-t',f'{duration:.9f}',
             '-movflags','+faststart',str(pending)]
        subprocess.run(cmd,check=True)
    else:
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y',
                        '-i',str(video_joined),'-map','0:v:0','-c','copy',
                        '-movflags','+faststart',str(pending)],check=True)
    if not probe_video(pending,total_frames,args.width,args.height,args.fps,args.with_sfx):
        raise RuntimeError('Final MP4 failed decoded-frame count / codec / audio verification')
    os.replace(pending,out)
    return {'generated':generated,'reused':reused,'complete':True,'parts':len(parts),
            'video_frames':total_frames,'output':str(out),'manifest':str(manifest_path),
            'entire_recording':entire_recording,'audio_report':audio_report}


def build_arg_parser():
    p=argparse.ArgumentParser(description='Resumable offline RPV export with continuous RPV-derived sound effects')
    p.add_argument('rpv',type=Path)
    p.add_argument('--assets',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--fps',type=int,default=10)
    p.add_argument('--start',type=float,default=0.0)
    p.add_argument('--seconds',type=float)
    p.add_argument('--width',type=int,help='Optional output canvas width; auto if omitted')
    p.add_argument('--height',type=int,help='Optional output canvas height; auto if omitted')
    p.add_argument('--layout-mode',choices=['client','legacy'],default='client')
    p.add_argument('--layout-config',type=Path,help='Optional advanced playfield/gump placement JSON')
    p.add_argument('--layout-profiles',type=Path,help='JSON of SHA256-keyed RPV-specific viewport settings')
    p.add_argument('--viewport-width',type=int,help='Override viewport width for this RPV')
    p.add_argument('--viewport-height',type=int,help='Override viewport height for this RPV')
    p.add_argument('--radius',type=int,default=22)
    p.add_argument('--chunk-seconds',type=float,default=30)
    p.add_argument('--camera-x',type=int,default=-28)
    p.add_argument('--camera-y',type=int,default=0)
    p.add_argument('--with-sfx',action='store_true')
    p.add_argument('--only-first',type=int,help='Render test segments ONLY, never publish final MP4')
    return p

if __name__=='__main__':
    args=build_arg_parser().parse_args()
    print(json.dumps(export(args),indent=2))
