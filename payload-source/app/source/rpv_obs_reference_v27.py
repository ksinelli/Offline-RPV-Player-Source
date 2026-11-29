#!/usr/bin/env python3
"""Create conservative, visually auditable OBS↔RPV reference windows.

The source OBS video is NOT a synchronized recording of the RPV's file clock:
Razor playback speed changed during capture. Human readings from the Razor
window title are approximate. Linear *local* interpolation is for locating a
rough comparison window ONLY; never use it to set animation frame timing.

This tool never changes the offline renderer's animation clock or output video.
Requires Pillow and FFmpeg for images; --dry-run needs only the Python stdlib.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict, dataclass
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

from rpv_animation_command_census_v26 import profile_file

@dataclass(frozen=True)
class Anchor:
    obs_seconds: float
    rpv_seconds: float


def load_anchors(path: Path) -> list[Anchor]:
    with Path(path).open(newline='', encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) < 2:
        raise ValueError('At least two OBS/RPV timing anchors required')
    anchors = []
    for row in rows:
        anchor = Anchor(float(row['obs_seconds']), float(row['razor_title_rpv_seconds']))
        if anchor.obs_seconds < 0 or anchor.rpv_seconds < 0:
            raise ValueError('Negative timestamps are invalid')
        if anchors and (anchor.obs_seconds <= anchors[-1].obs_seconds or anchor.rpv_seconds <= anchors[-1].rpv_seconds):
            raise ValueError('Anchor timestamps must increase strictly in both timelines')
        anchors.append(anchor)
    return anchors


def approximate_obs_seconds(anchors: list[Anchor], rpv_seconds: float) -> dict[str, Any]:
    """Piecewise linear *locating* estimate; no extrapolation outside anchors."""
    if not anchors or len(anchors) < 2:
        raise ValueError('At least two anchors required')
    if rpv_seconds < anchors[0].rpv_seconds or rpv_seconds > anchors[-1].rpv_seconds:
        raise ValueError('Requested RPV time lies outside measured OBS anchor coverage')
    for lower, upper in zip(anchors, anchors[1:]):
        if lower.rpv_seconds <= rpv_seconds <= upper.rpv_seconds:
            fraction = ((rpv_seconds - lower.rpv_seconds) /
                        (upper.rpv_seconds - lower.rpv_seconds))
            return {
                'obs_seconds_estimate':lower.obs_seconds + fraction * (upper.obs_seconds-lower.obs_seconds),
                'lower_anchor':asdict(lower),
                'upper_anchor':asdict(upper),
                'anchor_replay_speed_rpv_s_per_obs_s':(
                    (upper.rpv_seconds-lower.rpv_seconds)/(upper.obs_seconds-lower.obs_seconds)),
                'status':'APPROXIMATE_TITLE_BAR_INTERPOLATION_NOT_FRAME_SYNCHRONIZED',
            }
    raise AssertionError('Unreachable bracketing failure')


def find_nearest_animation(report:dict, time_ms:int, serial_hex:str|None=None)->dict:
    rows=report['events']
    if serial_hex:
        wanted=int(serial_hex,0)
        rows=[r for r in rows if int(r['serial_hex'],0)==wanted]
    if not rows:
        raise ValueError('No matching 0x6E animation commands')
    return min(rows,key=lambda row:(abs(row['time_ms']-time_ms),row['time_ms']))


def ffmpeg_probe(path:Path)->dict:
    if not shutil.which('ffprobe'):
        raise FileNotFoundError('FFprobe is required to inspect the OBS recording')
    c=['ffprobe','-v','error','-select_streams','v:0','-show_entries',
       'stream=width,height,avg_frame_rate:format=duration','-of','json',str(path)]
    info=json.loads(subprocess.check_output(c,stderr=subprocess.STDOUT))
    if not info.get('streams'):
        raise ValueError('The OBS file has no video stream')
    return {'width':info['streams'][0]['width'],'height':info['streams'][0]['height'],
            'duration_seconds':float(info['format']['duration']),
            'avg_frame_rate':info['streams'][0].get('avg_frame_rate')}


def generate_window(video: Path, output:Path, estimated_obs_s: float, video_info: dict,
                    *, radius_s:float=1.5, sample_fps:int=8, crop:tuple[int,int,int,int]|None=None) -> dict:
    """Only the OBS material is extracted, with its UI window chrome excluded."""
    if not shutil.which('ffmpeg'):
        raise FileNotFoundError('FFmpeg is required for OBS frame extraction')
    if not 1<=sample_fps<=30 or not .1<=radius_s<=10:
        raise ValueError('Sample FPS/radius out of supported range')
    if radius_s * sample_fps * 2 > 80:
        raise ValueError('Reference window would create >80 frames; reduce --radius-s or --fps')
    if not 0<=estimated_obs_s<=video_info['duration_seconds']:
        raise ValueError('Estimated OBS time lies outside video')
    start=max(0,estimated_obs_s-radius_s)
    stop=min(video_info['duration_seconds'], estimated_obs_s+radius_s)
    if stop<=start:
        raise ValueError('Empty reference window')
    output.mkdir(parents=True,exist_ok=True)
    width=video_info['width'];height=video_info['height']
    # Default legacy OBS layout has a 24px title at the top and 26px taskbar at bottom.
    # The rest contains the rope-bordered client plus surrounding black canvas.
    left,top,crop_w,crop_h = crop if crop else (0,24,width,height-50)
    if min(left,top)<0 or min(crop_w,crop_h)<1 or left+crop_w>width or top+crop_h>height:
        raise ValueError('Client-canvas crop extends outside video')
    # Prevent stale frames from earlier runs with different capture settings.
    for old in output.glob('obs_*.png'):
        old.unlink()
    filt=f'fps={sample_fps},crop={crop_w}:{crop_h}:{left}:{top}'
    # Use a single FFmpeg process so the requested window is consistent and fast.
    cmd=['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-ss',f'{start:.3f}',
         '-i',str(video),'-t',f'{stop-start:.3f}','-an','-vf',filt,'-y',str(output/'obs_%03d.png')]
    subprocess.run(cmd,check=True)
    filenames=sorted(output.glob('obs_*.png'))
    if not filenames:
        raise RuntimeError('FFmpeg produced no OBS frames')
    return {'window_start_obs_s_approx':start,'window_end_obs_s_approx':stop,
            'requested_samples_per_second':sample_fps,'video_frames_exported':len(filenames),
            'cropped_client_canvas':{'left':left,'top':top,'width':crop_w,'height':crop_h},
            'frame_names':[f.name for f in filenames]}


def make_sheet(frame_dir:Path, title:str, destination:Path, sample_fps:int=8,
               max_columns:int=4)->None:
    from PIL import Image,ImageDraw
    frames=sorted(frame_dir.glob('obs_*.png'))
    if not frames:raise ValueError('No OBS frames to visualize')
    thumb_w=450
    first=Image.open(frames[0]);thumb_h=round(thumb_w*first.height/first.width)
    cell_h=thumb_h+41
    cols=min(max_columns,len(frames));nrows=(len(frames)+cols-1)//cols
    bg=Image.new('RGB',(cols*thumb_w,nrows*cell_h+46),(18,21,27))
    pen=ImageDraw.Draw(bg)
    pen.text((12,8),title[:190],fill=(240,240,235))
    pen.text((12,25),'OBS frames only. Mapping to RPV is approximate, NOT frame-synchronized.',fill=(250,181,129))
    for i,path in enumerate(frames):
        with Image.open(path) as im:
            thumb=im.convert('RGB').resize((thumb_w,thumb_h),Image.Resampling.LANCZOS)
        x=(i%cols)*thumb_w;y=46+(i//cols)*cell_h
        bg.paste(thumb,(x,y+22))
        pen.text((x+7,y+4),f'OBS sample {i+1} (approx +{i/sample_fps:.3f}s)',fill=(235,235,235))
    destination.parent.mkdir(parents=True,exist_ok=True)
    bg.save(destination,optimize=True)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path)
    p.add_argument('--anchors',type=Path,required=True,help='CSV with OBS and Razor title bar time pairs')
    p.add_argument('--obs',type=Path,help='Original recorded OBS/FLV video')
    p.add_argument('--time-ms',type=int,nargs='+',default=[9021,11205],help='RPV times near animation events')
    p.add_argument('--serial',help='Optional character serial, e.g. 0x0007FBED')
    p.add_argument('--radius-s',type=float,default=1.5)
    p.add_argument('--fps',type=int,default=8,help='OBS reference extraction FPS (not export FPS)')
    p.add_argument('--crop',type=int,nargs=4,metavar=('LEFT','TOP','WIDTH','HEIGHT'))
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--dry-run',action='store_true',help='Only report alignment estimates; no FFmpeg/Pillow needed')
    args=p.parse_args(argv)
    anchors=load_anchors(args.anchors)
    data=profile_file(args.rpv)
    source_hash=data['source']['sha256']
    obs_info=None
    if not args.dry_run:
        if args.obs is None: p.error('--obs is required unless --dry-run is specified')
        obs_info=ffmpeg_probe(args.obs)
    results=[]
    for wanted in args.time_ms:
        row=find_nearest_animation(data,wanted,args.serial)
        mapping=approximate_obs_seconds(anchors,row['time_ms']/1000)
        result={'requested_rpv_time_ms':wanted,'recorded_animation':row,'alignment':mapping}
        if not args.dry_run:
            directory=args.out / f'rpv_{row["time_ms"]}ms_serial_{row["serial_hex"]}'
            visual=generate_window(args.obs,directory,mapping['obs_seconds_estimate'],obs_info,
                                   radius_s=args.radius_s,sample_fps=args.fps,
                                   crop=tuple(args.crop) if args.crop else None)
            sheet=directory/'obs_reference_sheet.png'
            make_sheet(directory, f'RPV {row["time_ms"]}ms 0x6E action={row["raw_action"]} delay={row["delay_field"]}',
                       sheet,args.fps)
            result['extracted_obs']=visual
            result['contact_sheet']=str(sheet.relative_to(args.out))
        results.append(result)
    report={'source_rpv':args.rpv.name,'source_rpv_sha256':source_hash,
            'obs_file':args.obs.name if args.obs else None,'obs_metadata':obs_info,
            'anchors': [asdict(a) for a in anchors],
            'events':results,'interpretation':(
                'Razor title bar progress readings were transcribed approximately from an OBS recording. '
                'The recording-to-replay clock ratio varies over time; our linear interpolant is NOT '
                'ground truth synchronization. The resulting OBS windows are for human inspection only; '
                'no per-sprite animation period is measured or updated.')}
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/'obs_rpv_reference_v27.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'source_rpv':args.rpv.name,'windows':[{'rpv_ms':x['recorded_animation']['time_ms'],
             'obs_estimated_s':round(x['alignment']['obs_seconds_estimate'],3),
             'command_delay':x['recorded_animation']['delay_field']} for x in results],
             'note':report['interpretation']},indent=2))
    return 0

if __name__=='__main__':raise SystemExit(main())
