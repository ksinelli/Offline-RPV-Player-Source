"""Diagnostic masked grayscale matching, not historical frame identification."""
from pathlib import Path
import argparse,bisect,json,hashlib
from collections import Counter
import cv2
import numpy as np
from uo_animation import AnimationSource,facing_to_stored,mirrored_frame
from rpv_obs_alignment_v88 import estimated_time
from rpv_asset_pose_v96 import asset_identity
GROUPS=(0,1,2,3,4,7,8,25)
def template(frame):
    rgba=np.asarray(frame.image);return cv2.cvtColor(rgba[:,:,:3],cv2.COLOR_RGB2GRAY).astype(np.float32),(rgba[:,:,3]>0).astype(np.float32)
def masked_zncc(image,v,m):
    n=float(m.sum())
    if n<8 or image.shape[0]<v.shape[0] or image.shape[1]<v.shape[1]:return None
    q=(v-float((v*m).sum())/n)*m;energy=float((q*q).sum())
    if energy<1e-6:return None
    a=cv2.matchTemplate(image,m,cv2.TM_CCORR);b=cv2.matchTemplate(image*image,m,cv2.TM_CCORR);num=cv2.matchTemplate(image,q,cv2.TM_CCORR);den=np.sqrt(np.maximum(b-a*a/n,0)*energy)
    return np.clip(np.divide(num,den,out=np.full_like(num,-1),where=den>1e-3),-1,1)
def candidates(source):
    out=[]
    for d in range(8):
        stored,flip=facing_to_stored(d)
        for g in GROUPS:
            for i,f in enumerate(source.get(970,g,stored) or ()):
                f=mirrored_frame(f,flip);v,m=template(f);out.append((d,g,i,f.center_x,f.center_y,v,m))
    return out
def rank(image,bank,anchor,origin):
    """Inclusive anchor bounds in full-frame pixels, no scaling or rotation."""
    x0,y0,x1,y1=anchor;ox,oy=origin;out=[]
    for d,g,i,cx,cy,v,m in bank:
        scores=masked_zncc(image,v,m)
        if scores is None:continue
        h,w=v.shape;l=max(0,x0-ox-cx);r=min(scores.shape[1],x1-ox-cx+1);t=max(0,y0-oy-h-cy);b=min(scores.shape[0],y1-oy-h-cy+1)
        if r<=l or b<=t:continue
        _,score,_,(x,y)=cv2.minMaxLoc(scores[t:b,l:r]);stored,mirror=facing_to_stored(d);out.append(dict(direction=d,stored_direction=stored,mirror=mirror,group=g,frame=i,score=round(score,6),anchor=[x+l+ox+cx,y+t+oy+h+cy]))
    return sorted(out,key=lambda q:(-q['score'],q['direction'],q['group'],q['frame']))
def summarize(ranked):
    if not ranked:return None
    a=ranked[0];other=next((r for r in ranked if r['group']!=a['group']),None);direction=next((r for r in ranked if r['direction']!=a['direction']),None)
    return dict(best=a,top=ranked[:5],margin=round(a['score']-ranked[1]['score'],6) if len(ranked)>1 else None,group_margin=round(a['score']-other['score'],6) if other else None,direction_margin=round(a['score']-direction['score'],6) if direction else None)
def main():
    p=argparse.ArgumentParser();p.add_argument('video',type=Path);p.add_argument('assets',type=Path);p.add_argument('alignment',type=Path);p.add_argument('evidence',type=Path);p.add_argument('out',type=Path);a=p.parse_args();s=AnimationSource(a.assets)
    try:bank=candidates(s)
    finally:s.close()
    evidence=json.loads(a.evidence.read_text());rows=evidence['rows'];times=[r['time_ms'] for r in rows];w=next(w for w in json.loads(a.alignment.read_text())['windows'] if w['start']==303);ticks={int(k):v for k,v in w['ticks'].items()};accept=[tuple(x) for x in w['accepted']]
    cap=cv2.VideoCapture(str(a.video));out=[];controls=[];cap.set(cv2.CAP_PROP_POS_MSEC,303000)
    try:
        while True:
            t=cap.get(cv2.CAP_PROP_POS_MSEC);ok,f=cap.read()
            if not ok or t>=309000:break
            if round(t*30/1000)%3:continue
            rt=estimated_time(t,ticks,accept)
            if rt is None:continue
            q=rows[bisect.bisect_right(times,rt)-1]
            if q['body'] not in (402,403) or not any(e['graphic']==8270 for e in q['equipment']):continue
            gray=cv2.cvtColor(f,cv2.COLOR_BGR2GRAY).astype(np.float32)
            score=summarize(rank(gray[300:410,640:800],bank,(710,378,731,397),(640,300)))
            control=summarize(rank(gray[300:410,840:1000],bank,(910,378,931,397),(840,300)))
            out.append(dict(obs_ms=t,estimated_rpv_ms=rt,packet_index=q['index'],packet_direction=q['direction']&7,packet_action=q['action'],**score));controls.append(dict(obs_ms=t,**control))
    finally:cap.release()
    report=dict(schema='offline-rpv-shroud-recognition/1',video_sha256=hashlib.sha256(a.video.read_bytes()).hexdigest(),asset_identity=asset_identity(a.assets),recording_sha256=evidence['recording_sha256'],template_count=len(bank),groups=GROUPS,rows=out,controls=controls,summary=dict(samples=len(out),best_groups=dict(Counter(r['best']['group'] for r in out)),best_direction_matches=sum(r['best']['direction']==r['packet_direction'] for r in out),score_ge_08=sum(r['best']['score']>=.8 for r in out),score_ge_098=sum(r['best']['score']>=.98 for r in out),anchor_counts=dict(Counter(str(r['best']['anchor']) for r in out)),control_ge_08=sum(r['best']['score']>=.8 for r in controls),group_margin_ge_005=sum(r['group_margin']>=.05 for r in out),target_beats_control=sum(r['best']['score']>c['best']['score'] for r,c in zip(out,controls))),limitations=['Selected window and calibrated anchor, not blinded or representative.','Gray opaque-pixel correlation ignores background silhouette, hue and layer occlusion; other characters and effects can rank highly. Shifted controls are not certified empty.','Only candidate groups 0–4,7,8,25 and supplied legacy shroud; no historical frame identity or clock asserted. Packet facing can differ from rendered facing.','No video-derived sprite selection enters playback.']);a.out.write_text(json.dumps(report,indent=2)+'\n');print(report['summary'])
if __name__=='__main__':main()
