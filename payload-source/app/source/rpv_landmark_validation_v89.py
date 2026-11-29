"""Direct, independent reference-frame landmark registration. Diagnostic only.
No camera offset fitting on holdout frames, no playback changes. Coordinates
of reference frame are conditional on an explicit packet and estimated clock.
"""
import argparse,bisect,hashlib,json
from pathlib import Path
import cv2,numpy as np
from rpv_obs_alignment_v88 import estimated_time
from rpv_obs_validation_v85 import project

# Hand-selected persistent features in original OBS frame at 188733ms.
# Each rectangle uses half-open image coordinates (x1,y1,x2,y2).
REFERENCE_MS=188733
ANCHOR_INDEX=10558
BOXES={'bulletin_board':(1010,95,1067,185),'wall_corner':(1060,385,1178,510),'wall_torch':(678,90,716,135)}
VIEW=(258,36,1185,737)

def match_patch(gray,template,box,view,min_score=.90,min_margin=.035):
    x,y,xx,yy=box;left,top,right,bottom=view
    search=gray[top:bottom,left:right]
    if min(template.shape)<2 or template.std()<2 or any(a>b for a,b in zip(template.shape,search.shape)):return None
    m=cv2.matchTemplate(search,template,cv2.TM_CCOEFF_NORMED)
    _,value,_,(px,py)=cv2.minMaxLoc(m)
    # Distinct peak, not adjacent integer pixels of the same match.
    m[max(0,py-4):py+5,max(0,px-4):px+5]=-1
    other=float(m.max())
    if value<min_score or value-other<min_margin:return None
    return dict(shift=[px+left-x,py+top-y],score=float(value),margin=float(value-other))

def consensus(matches,tolerance=1):
    """At least two independently registered patches; conflicting accepted
    patches are not silently outvoted. Return median pixel displacement."""
    if len(matches)<2:return None
    coords=np.array([m['shift'] for m in matches.values()],dtype=float)
    if np.max(np.linalg.norm(coords[:,None]-coords[None,:],axis=2))>tolerance:return None
    return np.median(coords,axis=0)

def get_frame(cap,ms):
    cap.set(cv2.CAP_PROP_POS_MSEC,ms);t=cap.get(cv2.CAP_PROP_POS_MSEC);ok,f=cap.read()
    if not ok or abs(t-ms)>35:raise ValueError(f'Frame unavailable at {ms}, got {t}')
    return t,cv2.cvtColor(f,cv2.COLOR_BGR2GRAY)

def midpoint_matches(timeline,times,origin,shift,t,window=150,tolerance=4):
    """Evidence for intermediate camera phases, not an animation scheduler.
    Only adjacent acknowledged moves in endpoint-compatible intervals qualify.
    Never interpret a turn, relocation, or absolute synchronization as a step."""
    result=[]
    for i in range(max(1,bisect.bisect_left(times,t-window)),bisect.bisect_right(times,t+window)):
        a,b=timeline[i-1:i+1];dx,dy,dz=np.subtract(b['xyz'],a['xyz'])
        if b['source']!='ack_prediction' or b.get('interval')!='position_endpoint' or max(abs(dx),abs(dy))!=1 or abs(dz)>5:continue
        half=(project(a['xyz'])+project(b['xyz']))/2-origin
        error=float(np.linalg.norm(shift-half))
        if error<=tolerance:result.append(dict(event_index=b['index'],event_ms=b['time_ms'],source_xyz=a['xyz'],destination_xyz=b['xyz'],midpoint_shift=half.tolist(),error=error,estimated_time_minus_event_ms=t-b['time_ms']))
    return result

def evaluate(video,timeline,window):
    cv2.setNumThreads(2);ticks={int(k):v for k,v in window['ticks'].items()};accepted=[tuple(x) for x in window['accepted']]
    times=[q['time_ms'] for q in timeline];anchor=next(q for q in timeline if q['index']==ANCHOR_INDEX)
    if anchor['source']!='absolute_packet':raise ValueError('Reference must be a recorded absolute coordinate')
    cap=cv2.VideoCapture(str(video));rows=[]
    try:
        ref_t,ref=get_frame(cap,REFERENCE_MS);ref_et=estimated_time(ref_t,ticks,accepted)
        if ref_et is None or timeline[bisect.bisect_right(times,ref_et)-1]['index']!=ANCHOR_INDEX:raise ValueError('Reference not in recorded absolute position interval')
        patches={k:ref[y:yy,x:xx].copy() for k,(x,y,xx,yy) in BOXES.items()};origin=project(anchor['xyz'])
        for prev in window['rows']:
            t=prev['obs_ms'];actual,g=get_frame(cap,t);matches={k:v for k,p in patches.items() if (v:=match_patch(g,p,BOXES[k],VIEW)) is not None};shift=consensus(matches)
            et=estimated_time(actual,ticks,accepted);q=timeline[bisect.bisect_right(times,et)-1] if et is not None else None
            row=dict(obs_ms=t,actual_video_ms=actual,estimated_rpv_ms=et,reference_frame=abs(actual-ref_t)<1,matches=matches,shift=shift.tolist() if shift is not None else None,old_robust_error=prev['robust_error'])
            if q is not None and shift is not None:
                exact=project(q['xyz'])-origin;lo=max(0,bisect.bisect_right(times,et-150)-1);hi=bisect.bisect_right(times,et+150)
                row.update(event_index=q['index'],predicted_xyz=q['xyz'],predicted_shift=exact.tolist(),error=float(np.linalg.norm(shift-exact)),tolerance_error=min(float(np.linalg.norm(shift-(project(p['xyz'])-origin))) for p in timeline[lo:max(lo+1,hi)]))
                if row['tolerance_error']>4:row['midpoint_candidates']=midpoint_matches(timeline,times,origin,shift,et)
            rows.append(row)
    finally:cap.release()
    scored=[r for r in rows if 'error' in r and not r['reference_frame']];same=[r for r in scored if r['event_index'] in (10458,10507,10558)]
    return dict(reference_obs_ms=ref_t,reference_estimated_rpv_ms=ref_et,reference_packet=anchor,patch_boxes=BOXES,prior_frames=len(rows),scored=len(scored),unscored=sum('error' not in r for r in rows),reference_excluded=sum(r['reference_frame'] for r in rows),fixed_le4=sum(r['error']<=4 for r in scored),tolerance_le4=sum(r['tolerance_error']<=4 for r in scored),prior_fixed_le4_same_frames=sum(r['old_robust_error']<=4 for r in scored),midpoint_explained=sum(bool(r.get('midpoint_candidates')) for r in scored),unexplained_after_midpoint=sum(r['tolerance_error']>4 and not r.get('midpoint_candidates') for r in scored),stationary_scored=len(same),stationary_le4=sum(r['error']<=4 for r in same),median_error=float(np.median([r['error'] for r in scored])),rows=rows,limitations=['Reference frame associated with recorded packet by estimated clock; not independent absolute world XYZ registration.','Hand-selected static landmark templates; reference frame excluded; this is a targeted diagnostic on a previously analyzed section.','Ambiguous or conflicting matches unscored. Nearest +/-150ms packet-state tolerance is diagnostic only.','Midpoints are diagnostic candidates only; no animation timing inferred, no position interpolation.','No change to movement predictions, original timestamps, or native playback.'])

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('video',type=Path);p.add_argument('timeline',type=Path);p.add_argument('alignment',type=Path);p.add_argument('output',type=Path);a=p.parse_args();t=json.loads(a.timeline.read_text());w=next(w for w in json.loads(a.alignment.read_text())['windows'] if w['start']==183);out=evaluate(a.video,t,w);out.update(video_sha256=hashlib.sha256(a.video.read_bytes()).hexdigest(),timeline_sha256=hashlib.sha256(a.timeline.read_bytes()).hexdigest());a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(out,indent=2)+'\n');print(json.dumps({k:v for k,v in out.items() if k!='rows'},indent=2))
if __name__=='__main__':main()
