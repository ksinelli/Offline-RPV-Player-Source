#!/usr/bin/env python3
"""Identify which renderer locomotion poses come from packet data vs guesses.

Simulates the existing v0.32 fallback selection at discrete output frame times.
This is NOT an assertion about original client sprite timing or actual pixels.
"""
from __future__ import annotations
import argparse, collections, csv, hashlib, json
from pathlib import Path
from rpv_inspector import inspect,parse_events
from offline_rpv import WorldState
from rpv_historical_animation import select_pose


def summarize(rpv:Path,fps:int=30,first_ms:int=0,last_ms:int|None=None)->dict:
    if not 1<=fps<=120:raise ValueError('fps must be between 1 and 120')
    info=inspect(rpv);parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']:
        raise ValueError('RPV checksum / packet parsing incomplete')
    end=min(info['duration_ms'],last_ms if last_ms is not None else info['duration_ms'])
    if not 0<=first_ms<=end:raise ValueError('invalid time window')
    world=WorldState(info['world']);events=parsed['events'];ev_idx=0
    pose_sources=collections.Counter();move_provenance=collections.Counter();pose_actions=collections.Counter()
    forced_step_gap_classification=collections.Counter();time_buckets=collections.defaultdict(collections.Counter)
    rendered_samples=0;frame_count=0
    # Frame timing matches deterministic export's round(frame * 1000/fps).
    # Replay ALL earlier packets before the first desired frame.
    total_frames=(end*fps)//1000+1
    for frame in range(total_frames):
        t=round(frame*1000/fps)
        while ev_idx<len(events) and events[ev_idx]['time_ms']<=t:
            e=events[ev_idx];ev_idx+=1
            p=info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]
            world.apply(p,e['time_ms'])
            if p[0]==0x97:
                gap=world.player.last_step_interval_ms
                tag=('unknown_defaults_walk' if gap is None else
                     'gap_under_300ms_guessed_run' if gap<300 else
                     'gap_300_to_800ms_guessed_walk')
                if t>=first_ms:forced_step_gap_classification[tag]+=1
        if t<first_ms:continue
        frame_count+=1
        bucket=(t//60000)*60
        for mob in world.mobiles.values():
            pose=select_pose(mob,t)
            pose_sources[pose.source]+=1;move_provenance[pose.mode_provenance]+=1
            pose_actions[str(pose.action)]+=1
            time_buckets[bucket][pose.mode_provenance]+=1
            rendered_samples+=1
    return {
        'source_rpv':str(rpv.name),'rpv_sha256':hashlib.sha256(rpv.read_bytes()).hexdigest(),
        'recording_duration_ms':info['duration_ms'],'packet_count':len(events),
        'sampling':{'fps':fps,'first_ms':first_ms,'last_ms':end,'sampled_frames':frame_count,
                    'mobile_pose_samples':rendered_samples,
                    'definition':'Samples all visible mobiles at each modeled output frame; NOT measured pixels or original UO client render frames.'},
        'pose_source_sample_counts':dict(sorted(pose_sources.items())),
        'movement_mode_provenance_sample_counts':dict(sorted(move_provenance.items())),
        'pose_action_sample_counts':dict(sorted(pose_actions.items())),
        'forced_0x97_step_classification_counts':dict(sorted(forced_step_gap_classification.items())),
        'minute_buckets':[{ 'minute_start_seconds':key,'provenance_counts':dict(sorted(counts.items())) }
                          for key,counts in sorted(time_buckets.items())],
        'warnings':['This quantifies exposure to the CURRENT renderer heuristic, not historical walking speed.',
                    'The 300ms threshold for 0x97 run guessing has no independent client verification.',
                    'The fallback 100ms sprite tick and 200/400ms visibility windows are provisional.',
                    'The original client may depend on interactive/queue state not stored in RPV.',
                    'No movement interpolation or video rendering is used.']}


def save_report(a:dict,out:Path):
    out.mkdir(parents=True,exist_ok=True)
    (out/'pose_provenance_v33.json').write_text(json.dumps(a,indent=2)+'\n',encoding='utf-8')
    with (out/'pose_provenance_by_minute_v33.csv').open('w',newline='',encoding='utf-8') as f:
        provenance=sorted({k for row in a['minute_buckets'] for k in row['provenance_counts']})
        writer=csv.DictWriter(f,fieldnames=['minute_start_seconds',*provenance]);writer.writeheader()
        for row in a['minute_buckets']:
            writer.writerow({'minute_start_seconds':row['minute_start_seconds'],**row['provenance_counts']})
    counts=a['movement_mode_provenance_sample_counts'];forced=a['forced_0x97_step_classification_counts']
    lines=['# v0.33 — Animation-mode provenance, not a historical frame-rate claim','',
           f"Recording: `{a['source_rpv']}`; {a['packet_count']:,} packets; "+
           f"{a['sampling']['sampled_frames']:,} modeled output frames at {a['sampling']['fps']} FPS.",'',
           '## Per-visible-mobile pose samples','',
           '| Pose provenance | Samples |','|---|---:|',
           *[f'| `{k}` | {v:,} |' for k,v in counts.items()],
           '', '## What the current renderer does with packet `0x97`','',
           '| Mode selection | Steps |','|---|---:|',
           *[f'| `{k}` | {v:,} |' for k,v in forced.items()],
           '', 'Each sampled pose is one character at one modeled frame, **not** a separate packet or unique sprite image.',
           'For `0x97`, the archived packet does not independently authenticate run state. '+
           'The step-gap classifier is a provisional renderer heuristic; the client has a stateful movement queue.',
           'Do not treat these counts or the 300ms heuristic as original UO sprite timing.',
           '', '## Uncertainties','',*[f'- {x}' for x in a['warnings']],'']
    (out/'pose_provenance_v33.md').write_text('\n'.join(lines),encoding='utf-8')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('rpv',type=Path);p.add_argument('--fps',type=int,default=30)
    p.add_argument('--first-ms',type=int,default=0);p.add_argument('--last-ms',type=int)
    p.add_argument('--out',type=Path,default=Path('analysis/pose_provenance_v33'))
    args=p.parse_args(argv)
    d=summarize(args.rpv,args.fps,args.first_ms,args.last_ms)
    save_report(d,args.out)
    print(json.dumps({k:v for k,v in d.items() if k not in ('minute_buckets','pose_action_sample_counts')},indent=2))
if __name__=='__main__':main()
