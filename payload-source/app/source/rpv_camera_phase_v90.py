"""Measure discrete camera translations in OBS footage. Diagnostic only."""
import argparse,collections,hashlib,json
from pathlib import Path
import cv2,numpy as np
from rpv_obs_alignment_v88 import estimated_time
from rpv_obs_validation_v85 import project
from rpv_landmark_validation_v89 import VIEW
WINDOWS=(183,363,423,503,523)

def register(a,b,view=VIEW,radius=52,patch=64,min_score=.94,min_margin=.035,min_votes=4):
    l,t,r,d=view; coords=[]
    for y in range(t+radius,d-radius-patch+1,120):
        for x in range(l+radius,r-radius-patch+1,135):
            q=a[y:y+patch,x:x+patch]
            if q.std()<9:continue
            search=b[y-radius:y+patch+radius,x-radius:x+patch+radius]
            m=cv2.matchTemplate(search,q,cv2.TM_CCOEFF_NORMED)
            _,score,_,(u,v)=cv2.minMaxLoc(m)
            m[max(0,v-3):v+4,max(0,u-3):u+4]=-1
            if score<min_score or score-float(m.max())<min_margin:continue
            coords.append((u-radius,v-radius,x,y))
    if len(coords)<min_votes:return None
    p=np.array(coords);delta=p[:,:2];votes=np.linalg.norm(delta[:,None]-delta[None,:],axis=2)<=1
    idx=int(np.argmax(votes.sum(axis=1)));grp=p[votes[idx]]
    if len(grp)<min_votes or len(grp)<.65*len(p) or np.ptp(grp[:,2])<120 or np.ptp(grp[:,3])<100:return None
    return dict(shift=np.median(grp[:,:2],axis=0).tolist(),votes=len(grp),total=len(p))

def classify(rows,steps,window=200,tolerance=1.5):
    """Two consecutive equal nonzero jumps, compatible with exactly one step.
    No bridging missing frames or reusing jumps or steps. Not a scheduler."""
    pairs=[];prev=None
    for i,r in enumerate(rows):
        if r.get('shift') is None or r.get('rpv_ms') is None:
            prev=None;continue
        if i and r['obs_ms']-rows[i-1]['obs_ms']>40:prev=None
        v=np.array(r['shift'])
        if np.linalg.norm(v)<=.5:continue
        if prev is not None:
            j=prev;a=rows[j];u=np.array(a['shift']);dt=r['obs_ms']-a['obs_ms'];t0=a['rpv_ms'];t1=r['rpv_ms']
            if 20<=dt<=250 and 0<t1-t0<=350 and np.linalg.norm(u-v)<=tolerance:
                candidates=[]
                for s in steps:
                    if not t0-window<=s['time_ms']<=t1+window:continue
                    e=project(s['endpoint_xyz'])-project(s['from_xyz'])
                    if np.linalg.norm(e-u-v)<=tolerance and np.linalg.norm(e/2-u)<=tolerance and np.linalg.norm(e/2-v)<=tolerance:candidates.append(s)
                if len(candidates)==1:
                    s=candidates[0];dx,dy,dz=np.subtract(s['endpoint_xyz'],s['from_xyz'])
                    pairs.append(dict(first_row=j,second_row=i,event_index=s['index'],event_ms=s['time_ms'],direction=s['direction'],diagonal=bool(dx and dy),dz=int(dz),first_shift=u.tolist(),second_shift=v.tolist(),first_obs_ms=a['obs_ms'],second_obs_ms=r['obs_ms'],first_rpv_ms=t0,second_rpv_ms=t1,observed_midpoint_hold_ms=dt,frames=i-j))
        prev=i
    counts=collections.Counter(p['event_index'] for p in pairs);uses=collections.Counter(i for p in pairs for i in (p['first_row'],p['second_row']))
    return [p for p in pairs if counts[p['event_index']]==1 and uses[p['first_row']]==uses[p['second_row']]==1]

def measure(video,w,steps):
    ticks={int(k):v for k,v in w['ticks'].items()};accepted=[tuple(x) for x in w['accepted']];cap=cv2.VideoCapture(str(video));cap.set(cv2.CAP_PROP_POS_MSEC,w['start']*1000);prev=None;rows=[]
    try:
        while True:
            t=cap.get(cv2.CAP_PROP_POS_MSEC);ok,f=cap.read()
            if not ok or t>(w['start']+8)*1000:break
            g=cv2.cvtColor(f,cv2.COLOR_BGR2GRAY);et=estimated_time(t,ticks,accepted);row=dict(obs_ms=t,rpv_ms=et,shift=None)
            if prev is not None and et is not None and rows[-1]['rpv_ms'] is not None:
                q=register(prev,g)
                if q:
                    rev=register(g,prev)
                    if rev and np.linalg.norm(np.array(q['shift'])+rev['shift'])<=1:row.update(q,reverse_votes=rev['votes'])
            rows.append(row);prev=g
    finally:cap.release()
    pair=classify(rows,steps)
    return dict(start=w['start'],frames=len(rows),clock_aligned=sum(r['rpv_ms'] is not None for r in rows),registered=sum(r['shift'] is not None for r in rows),nonzero=int(sum(r['shift'] is not None and np.linalg.norm(r['shift'])>.5 for r in rows)),pairs=pair,rows=rows)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('video',type=Path);p.add_argument('intents',type=Path);p.add_argument('alignment',type=Path);p.add_argument('output',type=Path);a=p.parse_args();cv2.setNumThreads(2)
    steps=[s for s in json.loads(a.intents.read_text())['events'] if s['action']=='step'];windows=[]
    for w in json.loads(a.alignment.read_text())['windows']:
        if w['start'] not in WINDOWS:continue
        q=measure(a.video,w,steps);windows.append(q);print({k:v for k,v in q.items() if k not in ('rows','pairs')},'pairs',len(q['pairs']),flush=True)
    pairs=[p for w in windows for p in w['pairs']];out=dict(video_sha256=hashlib.sha256(a.video.read_bytes()).hexdigest(),intents_sha256=hashlib.sha256(a.intents.read_bytes()).hexdigest(),windows=windows,pairs=pairs,limitations=['Frame-pair translation is not absolute world registration. Local patch consensus can still be wrong.','Unique match is conditional on reconstructed steps and estimated clock; selection biases toward matching motion.','Intermediate hold measured on sampled video frames, not exact client phase start/end. No universal schedule or playback change.','Unregistered samples, simultaneous jumps, ambiguous or non-half motion excluded. No overall accuracy inference.']);a.output.parent.mkdir(exist_ok=True,parents=True);a.output.write_text(json.dumps(out,indent=2)+'\n');print('pairs',len(pairs),'diagonal',sum(p['diagonal'] for p in pairs),'elevation',sum(p['dz']!=0 for p in pairs))
if __name__=='__main__':main()
