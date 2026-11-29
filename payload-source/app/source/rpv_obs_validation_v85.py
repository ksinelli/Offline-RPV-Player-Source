"""Relative camera translation from previously unused OBS clip; diagnostic only.
No frame registration is used to choose packet paths. Requires OpenCV/NumPy.
"""
import argparse,bisect,hashlib,json
from pathlib import Path
import cv2,numpy as np

def project(xyz):
    x,y,z=xyz;return np.array([22*(y-x),-22*(x+y)+4*z],dtype=float)

def track(video,start,end):
    cv2.setNumThreads(2);c=cv2.VideoCapture(str(video));c.set(cv2.CAP_PROP_POS_MSEC,start);prev=None;cum=np.zeros(2);out=[]
    while True:
        t=c.get(cv2.CAP_PROP_POS_MSEC);ok,f=c.read()
        if not ok or t>end:break
        g=cv2.cvtColor(f[35:680,290:1210],cv2.COLOR_BGR2GRAY)
        if prev is not None:
            pts=cv2.goodFeaturesToTrack(prev,600,.015,8,blockSize=7)
            if pts is None: raise ValueError('No tracking features')
            nxt,st,err=cv2.calcOpticalFlowPyrLK(prev,g,pts,None,winSize=(31,31),maxLevel=3,criteria=(3,20,.02));delta=(nxt-pts).reshape(-1,2);good=(st.ravel()==1)&(err.ravel()<18);v=delta[good];med=np.median(v,axis=0);v=v[np.linalg.norm(v-med,axis=1)<1.8]
            if len(v)<20:raise ValueError(f'Insufficient consensus at {t}')
            cum+=np.median(v,axis=0);count=len(v)
        else:count=0
        out.append([t,*cum,count]);prev=g
    c.release();return np.array(out)

def score_samples(camera,timeline,title_samples,origin):
    """Compare against every packet-state position in displayed whole second.
    This avoids guessing sub-second synchronization; nearest projection is not
    proof of exact time or unique XYZ (isometric projection is non-injective).
    """
    ts=[q['time_ms'] for q in timeline];base=project(origin);rows=[]
    for obs_sec,rpv_sec in title_samples:
        i=int(np.argmin(np.abs(camera[:,0]-obs_sec*1000)));a,b=rpv_sec*1000,(rpv_sec+1)*1000
        j=max(0,bisect.bisect_right(ts,a)-1);seq=timeline[j:bisect.bisect_left(ts,b)]
        if not seq:raise ValueError('Empty title interval')
        offsets=np.array([project(q['xyz'])-base for q in seq]);v=camera[i,1:3];ds=np.linalg.norm(offsets-v,axis=1);k=int(np.argmin(ds))
        rows.append(dict(obs_ms=float(camera[i,0]),title_rpv_second=rpv_sec,measured_displacement=v.tolist(),nearest_predicted_displacement=offsets[k].tolist(),nearest_predicted_xyz=seq[k]['xyz'],nearest_predicted_event_index=seq[k]['index'],distance_pixels=float(ds[k]),candidate_state_count=len(seq)))
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('video',type=Path);p.add_argument('output',type=Path);p.add_argument('--start',type=int,default=54000);p.add_argument('--end',type=int,default=60000);p.add_argument('--timeline',type=Path);p.add_argument('--score',type=Path);a=p.parse_args();out=track(a.video,a.start,a.end);np.savetxt(a.output,out,delimiter=',',fmt='%.3f');print(len(out),out[0],out[-1])
    if a.timeline and a.score:
        if (a.start,a.end)!=(52000,60000):raise ValueError('Known title observations apply only to this exact clip')
        # Read manually from the reference title bar at each whole OBS second.
        samples=[(52,49),(53,50),(54,51),(55,52),(56,53),(57,54),(58,55),(59,56),(60,58)]
        timeline=json.loads(a.timeline.read_text());ts=[q['time_ms'] for q in timeline];origin=timeline[bisect.bisect_right(ts,49000)-1]['xyz']
        initial=[q['xyz'] for q in timeline if 49000<=q['time_ms']<50000];assert all(q==origin for q in initial)
        rows=score_samples(out,timeline,samples,origin);d=[q['distance_pixels'] for q in rows[1:]]
        report=dict(video_sha256=hashlib.sha256(a.video.read_bytes()).hexdigest(),origin_xyz=origin,frame_count=len(out),sample_count_excluding_origin=len(d),within_four_pixels=sum(x<=4 for x in d),max_error_pixels=max(d),median_error_pixels=float(np.median(d)),samples=rows,limitations=['Whole-second title observations, no sub-second alignment; nearest candidate in second.','Relative camera displacement, not unique world XYZ; projection and optical-flow assumptions.','One short clip only. Not used to choose paths.','Starting position selected from a stationary predicted interval, not independent absolute coordinate.'])
        a.score.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='samples'},indent=2))
if __name__=='__main__':main()
