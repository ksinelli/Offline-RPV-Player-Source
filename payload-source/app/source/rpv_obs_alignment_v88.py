"""Locate title clock changes (pixel differences, no OCR) and validate fixed-time camera predictions.
Diagnostic only; no video-derived positions or timing enter playback.
"""
import argparse,bisect,json,hashlib
from pathlib import Path
import cv2,numpy as np
from rpv_obs_validation_v87 import WINDOWS
from rpv_obs_validation_v85 import project


def changes(video,start,end):
    cap=cv2.VideoCapture(str(video));cap.set(cv2.CAP_PROP_POS_MSEC,start*1000);prev=None;out=[]
    try:
        while True:
            t=cap.get(cv2.CAP_PROP_POS_MSEC);ok,f=cap.read()
            if not ok or t>(end*1000+40):break
            im=cv2.cvtColor(f[4:22,250:342],cv2.COLOR_BGR2GRAY).astype(np.int16)
            if prev is not None:out.append((t,float(np.abs(im-prev).mean())))
            prev=im
    finally:cap.release()
    return out


def label_ticks(diff,samples,threshold=.7):
    """Accept a pair of sampled title readings only when all intervening
    changes agree with the observed count. Unverified spans are not bridged."""
    ticks={};bad=[];accepted=[]
    for (a,x),(b,y) in zip(samples,samples[1:]):
        # v87 uses nearest frame to whole-second sample: <=17ms rounding.
        found=[(t,v) for t,v in diff if a*1000+17<t<=b*1000+17 and v>=threshold]
        if len(found)!=y-x or y<x or y-x>3:
            bad.append(dict(obs_start=a,obs_end=b,expected=y-x,detected=len(found)));continue
        accepted.append((a,b))
        for i,(t,v) in enumerate(found):ticks[x+i+1]=(t,v)
    return ticks,bad,accepted


def estimated_time(t,ticks,accepted=None):
    """Interpolate clock alignment only between verified adjacent ticks;
    this is NOT interpolation of gameplay movement or an animation rule."""
    ordered=sorted((v[0],s) for s,v in ticks.items());times=[v[0] for v in ordered];i=bisect.bisect_right(times,t)-1
    if i<0 or i+1>=len(ordered):return None
    a,x=ordered[i];b,y=ordered[i+1]
    if y!=x+1 or not 350<=b-a<=1700:return None
    if accepted is not None and any((k,k+1) not in accepted for k in range(int((a-17)//1000),int((b-17)//1000)+1)):return None
    return x*1000+(t-a)/(b-a)*1000


def evaluate(camera,timeline,ticks,tolerance=150,accepted=None):
    ts=[q['time_ms'] for q in timeline];groups={}
    for row in camera:
        t=estimated_time(row[0],ticks,accepted)
        if t is not None:groups.setdefault(int(row[4]),[]).append((row,t))
    results=[]
    for seg,rows in groups.items():
        if len(rows)<12:continue
        # Fixed origin offset estimated from initial quarter (at least 6 frames).
        # No per-frame path selection on calibration; score remaining frames.
        n=max(6,len(rows)//4)
        def predict(t):return timeline[max(0,bisect.bisect_right(ts,t)-1)]
        offsets=np.array([r[1:3]-project(predict(t)['xyz']) for r,t in rows[:n]])
        origin=np.median(offsets,axis=0)
        # Robust calibration: select the largest 4px consensus using only calibration frames.
        consensus=np.linalg.norm(offsets[:,None,:]-offsets[None,:,:],axis=2)<=4
        best=int(np.argmax(consensus.sum(axis=1)))
        robust=np.median(offsets[consensus[best]],axis=0)
        for r,t in rows[n:]:
            q=predict(t);e=float(np.linalg.norm(project(q['xyz'])+origin-r[1:3]));lo=max(0,bisect.bisect_right(ts,t-tolerance)-1);hi=bisect.bisect_right(ts,t+tolerance)
            candidates=timeline[lo:max(lo+1,hi)];nearest=min(float(np.linalg.norm(project(p['xyz'])+origin-r[1:3])) for p in candidates)
            robust_error=float(np.linalg.norm(project(q['xyz'])+robust-r[1:3]));robust_nearest=min(float(np.linalg.norm(project(p['xyz'])+robust-r[1:3])) for p in candidates)
            results.append(dict(robust_error=robust_error,robust_tolerance_error=robust_nearest,obs_ms=float(r[0]),estimated_rpv_ms=t,segment=seg,event_index=q['index'],interval=q.get('interval'),error=e,within_tolerance_error=nearest))
    return results


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('video',type=Path);p.add_argument('timeline',type=Path);p.add_argument('tracks',type=Path);p.add_argument('output',type=Path);a=p.parse_args();a.output.mkdir(exist_ok=True,parents=True);timeline=json.loads(a.timeline.read_text());windows=[]
    for start,labels in WINDOWS.items():
        diff=changes(a.video,start,start+8);ticks,bad,accepted=label_ticks(diff,list(zip(range(start,start+9),labels)));camera=np.loadtxt(a.tracks/f'camera_{start}.csv',delimiter=',');rows=evaluate(camera,timeline,ticks,accepted=accepted)
        w=dict(start=start,ticks=ticks,rejected=bad,accepted=accepted,scored=len(rows),exact_le4=sum(r['error']<=4 for r in rows),tolerance_le4=sum(r['within_tolerance_error']<=4 for r in rows),robust_le4=sum(r['robust_error']<=4 for r in rows),robust_tolerance_le4=sum(r['robust_tolerance_error']<=4 for r in rows),rows=rows);windows.append(w);print({k:v for k,v in w.items() if k not in ('ticks','rows','accepted','rejected')},'ticks',len(ticks),'rejected',len(bad),flush=True)
    rows=[r for w in windows for r in w['rows']];report=dict(video_sha256=hashlib.sha256(a.video.read_bytes()).hexdigest(),timeline_sha256=hashlib.sha256(a.timeline.read_bytes()).hexdigest(),windows=windows,scored=len(rows),exact_le4=sum(r['error']<=4 for r in rows),tolerance_le4=sum(r['within_tolerance_error']<=4 for r in rows),robust_le4=sum(r['robust_error']<=4 for r in rows),robust_tolerance_le4=sum(r['robust_tolerance_error']<=4 for r in rows),median_error=float(np.median([r['error'] for r in rows])),median_tolerance_error=float(np.median([r['within_tolerance_error'] for r in rows])),limitations=['Title-change count agreement is necessary, not sufficient for exact timing. Variable recorder clock, queued animation, and compression can affect timing.','Offset calibrated on first quarter of each continuous segment. Remaining frames are scored without refitting.','150ms sensitivity window is diagnostic only; no playback changes. Frames correlated and selected windows not representative.']);(a.output/'alignment_report.json').write_text(json.dumps(report,indent=2)+'\n');print({k:v for k,v in report.items() if k!='windows'})
if __name__=='__main__':main()
