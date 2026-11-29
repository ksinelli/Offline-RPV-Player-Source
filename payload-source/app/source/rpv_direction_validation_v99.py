"""Independent held-out shroud matches; no video pose or timing enters playback."""
import argparse,bisect,json
from collections import Counter
from pathlib import Path
import cv2,numpy as np
from uo_animation import AnimationSource,facing_to_stored
from rpv_shroud_recognition_v98 import candidates,rank,summarize
from rpv_obs_alignment_v88 import changes,label_ticks,estimated_time
from rpv_asset_pose_v96 import asset_identity,sha
WINDOWS={119:[120,121,122,123,124],203:[209,210,211,212,213,214,215,215,216]}
def previous_mapping(d):
    n=(4-(d&7))%8
    return (n,False) if n<=4 else (8-n,True)
def compare(row):
    d=row['packet_direction']; b=row['best']; actual=(b['stored_direction'],b['mirror'])
    return dict(old=previous_mapping(d)==actual,new=facing_to_stored(d)==actual)
def summary(rows):
    high=[r for r in rows if r['best']['score']>=.8 and r['direction_margin']>=.05]
    return dict(n=len(rows),high_confidence=len(high),old=sum(compare(r)['old'] for r in rows),new=sum(compare(r)['new'] for r in rows),high_old=sum(compare(r)['old'] for r in high),high_new=sum(compare(r)['new'] for r in high),packet_directions=dict(Counter(r['packet_direction'] for r in rows)),high_packet_directions=dict(Counter(r['packet_direction'] for r in high)),anchors=dict(Counter(str(r['best']['anchor']) for r in rows)))
def run(video,assets,evidence,prior):
    if sha(video)!=prior['video_sha256'] or asset_identity(assets)!=prior['asset_identity'] or evidence['recording_sha256']!=prior['recording_sha256']:raise ValueError('input identity mismatch')
    s=AnimationSource(assets)
    try:bank=candidates(s)
    finally:s.close()
    rows=evidence['rows'];times=[r['time_ms'] for r in rows];windows=[]
    for start,labels in WINDOWS.items():
        end=start+len(labels)-1;ticks,bad,accepted=label_ticks(changes(video,start,end),list(zip(range(start,end+1),labels)));cap=cv2.VideoCapture(str(video));cap.set(cv2.CAP_PROP_POS_MSEC,start*1000);out=[]
        try:
            while True:
                t=cap.get(cv2.CAP_PROP_POS_MSEC);ok,f=cap.read()
                if not ok or t>=end*1000:break
                if round(t*30/1000)%3:continue
                rt=estimated_time(t,ticks,accepted)
                if rt is None:continue
                q=rows[bisect.bisect_right(times,rt)-1]
                if q['body'] not in (402,403) or not any(e['graphic']==8270 for e in q['equipment']):continue
                gray=cv2.cvtColor(f,cv2.COLOR_BGR2GRAY).astype(np.float32)
                match=summarize(rank(gray[300:410,640:800],bank,(710,378,731,397),(640,300)))
                control=summarize(rank(gray[300:410,840:1000],bank,(910,378,931,397),(840,300)))
                out.append(dict(obs_ms=t,estimated_rpv_ms=rt,packet_index=q['index'],packet_direction=q['direction']&7,**match,control_score=control['best']['score']))
        finally:cap.release()
        windows.append(dict(start=start,labels=labels,ticks=ticks,rejected=bad,accepted=accepted,rows=out,summary=summary(out)))
    return dict(schema='offline-rpv-direction-validation/1',recording_sha256=evidence['recording_sha256'],asset_identity=prior['asset_identity'],video_sha256=prior['video_sha256'],mapping=[facing_to_stored(d) for d in range(8)],previous=summary(prior['rows']),held_out=summary([r for w in windows for r in w['rows']]),windows=windows,limitations=['Same calibrated anchor rectangle, new video intervals, no parameter tuning on these intervals.','High confidence requires score >= .8 and direction margin >= .05; not a probability.','Packet and render clock can differ, including unresolved movement.'])
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('video',type=Path);p.add_argument('assets',type=Path);p.add_argument('evidence',type=Path);p.add_argument('prior',type=Path);p.add_argument('out',type=Path);a=p.parse_args();r=run(a.video,a.assets,json.loads(a.evidence.read_text()),json.loads(a.prior.read_text()));a.out.write_text(json.dumps(r,indent=2)+'\n');print(r['previous'],r['held_out'],flush=True)
