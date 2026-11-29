"""Independent multi-window camera validation; never modifies movement paths.
Title seconds below were manually read from the original video at the sample
frames. A camera cut or weak flow starts a new independently scored segment.
"""
import argparse,bisect,hashlib,json
from pathlib import Path
import cv2,numpy as np
from rpv_obs_validation_v85 import project

WINDOWS={93:[93,94,95,96,97,98,99,100,101],183:[191,192,193,194,195,196,197,198,198],303:[316,317,318,319,320,321,322,323,324],363:[378,379,380,381,382,383,384,385,386],423:[443,444,445,446,447,449,449,451,452],483:[504,505,506,507,508,510,511,512,513],503:[528,529,530,531,532,533,534,535,537],523:[550,551,553,554,555,556,557,558,559]}

def track_segments(video,start,end):
    cv2.setNumThreads(2);c=cv2.VideoCapture(str(video));c.set(cv2.CAP_PROP_POS_MSEC,start);prev=None;cum=np.zeros(2);out=[];segment=0;breaks=[]
    try:
        while True:
            t=c.get(cv2.CAP_PROP_POS_MSEC);ok,f=c.read()
            if not ok or t>end+35:break
            g=cv2.cvtColor(f[35:680,290:1210],cv2.COLOR_BGR2GRAY);count=0
            if prev is not None:
                pts=cv2.goodFeaturesToTrack(prev,600,.015,8,blockSize=7);v=np.empty((0,2))
                if pts is not None:
                    nxt,st,err=cv2.calcOpticalFlowPyrLK(prev,g,pts,None,winSize=(31,31),maxLevel=3,criteria=(3,20,.02))
                    if nxt is not None:
                        delta=(nxt-pts).reshape(-1,2);v=delta[(st.ravel()==1)&(err.ravel()<18)]
                        if len(v):v=v[np.linalg.norm(v-np.median(v,axis=0),axis=1)<1.8]
                count=len(v)
                # A weak consensus or excessive displacement is not reliable; no bridging.
                if count<20 or np.linalg.norm(np.median(v,axis=0))>70:
                    segment+=1;cum=np.zeros(2);breaks.append(dict(time_ms=t,consensus=count))
                else:cum+=np.median(v,axis=0)
            out.append([t,*cum,count,segment]);prev=g
    finally:c.release()
    return np.array(out),breaks

def states_in_second(timeline,ts,sec):
    i=max(0,bisect.bisect_right(ts,sec*1000)-1);j=bisect.bisect_left(ts,(sec+1)*1000)
    return timeline[i:max(i+1,j)]

def score(camera,timeline,samples):
    """Single origin per continuous group, monotonic packet order. No fitted path
    in playback; compare all candidate original packet states in whole seconds.
    A nearest whole-second result is not precise timing or unique XYZ proof."""
    ts=[q['time_ms'] for q in timeline];groups={};missing=[]
    for video_sec,rpv_sec in samples:
        i=int(np.argmin(abs(camera[:,0]-video_sec*1000)))
        if abs(camera[i,0]-video_sec*1000)>40:missing.append(video_sec);continue
        groups.setdefault(int(camera[i,4]),[]).append((video_sec,rpv_sec,camera[i,1:3],states_in_second(timeline,ts,rpv_sec)))
    result=[]
    for seg,rows in groups.items():
        if len(rows)<2:continue
        # One free discrete starting state; DP minimises sum squared errors with monotone order.
        best=None
        for origin in rows[0][3]:
            base=project(origin['xyz']);cost={origin['index']:(0.,[])}
            for vid,sec,xy,candidates in rows[1:]:
                dev=xy-rows[0][2];new={}
                for q in candidates:
                    prev=[(v[0],v[1]) for i,v in cost.items() if i<=q['index']]
                    if not prev:continue
                    val,hist=min(prev,key=lambda v:v[0]);d=float(np.linalg.norm(project(q['xyz'])-base-dev))
                    new[q['index']]=(val+d*d,hist+[dict(obs_second=vid,title_rpv_second=sec,error_pixels=d,event_index=q['index'],xyz=q['xyz'],interval=q.get('interval'),source=q['source'])])
                cost=new
                if not cost:break
            if cost:
                val,hist=min(cost.values(),key=lambda v:v[0]);candidate=(val,hist,origin)
                if best is None or val<best[0]:best=candidate
        if best is None:continue
        result.append(dict(segment=seg,origin_obs_second=rows[0][0],origin_rpv_second=rows[0][1],origin_xyz=best[2]['xyz'],origin_event_index=best[2]['index'],samples=best[1]))
    return result,missing

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('video',type=Path);p.add_argument('timeline',type=Path);p.add_argument('output',type=Path);p.add_argument('--reuse-tracks',action='store_true');a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);timeline=json.loads(a.timeline.read_text());reports=[]
    for start,titles in WINDOWS.items():
        path=a.output/f'camera_{start}.csv'
        loaded=np.loadtxt(path,delimiter=',') if a.reuse_tracks and path.exists() else None
        if loaded is not None and loaded.ndim==2 and loaded.shape[1]==5 and loaded[-1,0]>=(start+8)*1000-40:
            camera=loaded;breaks=[dict(time_ms=float(camera[i,0]),consensus=int(camera[i,3])) for i in range(1,len(camera)) if camera[i,4]!=camera[i-1,4]]
        else:
            camera,breaks=track_segments(a.video,start*1000,(start+8)*1000);np.savetxt(path,camera,delimiter=',',fmt='%.6f')
        segments,missing=score(camera,timeline,list(zip(range(start,start+9),titles)));samples=[q for g in segments for q in g['samples']];reports.append(dict(start_obs_second=start,frames=len(camera),breaks=breaks,segments=segments,missing_samples=missing,scored=len(samples),within_four_pixels=sum(q['error_pixels']<=4 for q in samples)));print(start,len(camera),len(breaks),len(samples),reports[-1]['within_four_pixels'],flush=True)
    rows=[q for r in reports for g in r['segments'] for q in g['samples']];d=[q['error_pixels'] for q in rows];rep=dict(video_sha256=hashlib.sha256(a.video.read_bytes()).hexdigest(),timeline_sha256=hashlib.sha256(a.timeline.read_bytes()).hexdigest(),windows=reports,frames=sum(r['frames'] for r in reports),samples=len(d),within_four_pixels=sum(x<=4 for x in d),median_error_pixels=float(np.median(d)),max_error_pixels=max(d),limitations=['Manual whole-second title labels; one fitted discrete origin per tracked segment; monotonic event order.','Camera displacement only, not absolute XYZ or animation timing; projection is non-injective.','Failed tracking continuity splits segments; singleton segments unscored; no interpolation across breaks.','These windows were not used to select the generalized v84 path. No playback changes.']);(a.output/'obs_validation.json').write_text(json.dumps(rep,indent=2)+'\n');print({k:v for k,v in rep.items() if k!='windows'})
if __name__=='__main__':main()
