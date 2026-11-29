"""Fixed-anchor outer robe matching, diagnostic only: no timing or mode override."""
import argparse,bisect,collections,json
from pathlib import Path
import cv2,numpy as np
from uo_animation import AnimationSource,facing_to_stored,mirrored_frame
from rpv_asset_pose_v96 import sha,asset_identity
from rpv_obs_alignment_v88 import estimated_time
from rpv_shroud_recognition_v98 import template
GROUPS=(0,1,2,3,4,7,8,25)
ANCHOR=(721,384);CONTROL=(921,384)
def bank(source):
    out=[]
    for d in range(8):
        stored,flip=facing_to_stored(d)
        for g in GROUPS:
            for i,f in enumerate(source.get(469,g,stored) or ()):
                f=mirrored_frame(f,flip);v,m=template(f);ys,xs=np.where(m>0);vals=v[ys,xs].astype(np.float64);vals-=vals.mean();norm=np.linalg.norm(vals)
                if len(xs)>=8 and norm>1e-6:out.append((d,g,i,xs-f.center_x,ys-f.center_y-v.shape[0],vals/norm))
    return out

def score(image,candidate,anchor):
    d,g,i,x,y,ref=candidate;ax,ay=anchor;x=x+ax;y=y+ay
    if x.min()<0 or y.min()<0 or x.max()>=image.shape[1] or y.max()>=image.shape[0]:return None
    vals=image[y,x].astype(np.float64);vals-=vals.mean();norm=np.linalg.norm(vals)
    return float(np.clip(np.dot(vals,ref)/norm,-1,1)) if norm>1e-6 else -1.

def rank(image,bank,anchor):
    rows=[]
    for c in bank:
        s=score(image,c,anchor)
        if s is not None:rows.append(dict(direction=c[0],group=c[1],frame=c[2],score=round(s,6)))
    return sorted(rows,key=lambda r:(-r['score'],r['direction'],r['group'],r['frame']))

def summary_rank(rows):
    b=rows[0];other=next(r for r in rows if r['group']!=b['group']);d=next(r for r in rows if r['direction']!=b['direction']);return dict(best=b,group_margin=round(b['score']-other['score'],6),direction_margin=round(b['score']-d['score'],6),frame_margin=round(b['score']-rows[1]['score'],6),group_best={str(g):next(r for r in rows if r['group']==g) for g in sorted({r['group'] for r in rows})})

def qualify(r):
    return (r['best']['score']>=.8 and r['direction_margin']>=.05 and r['group_margin']>=.05 and r['best']['direction']==r['packet_direction'] and r['best']['score']-r['control_score']>=.1)

def summarize(rows):
    q=[r for r in rows if qualify(r)]
    return dict(samples=len(rows),score_ge_08=sum(r['best']['score']>=.8 for r in rows),direction_matches=sum(r['best']['direction']==r['packet_direction'] for r in rows),target_beats_control=sum(r['best']['score']>r['control_score'] for r in rows),controls_ge_08=sum(r['control_score']>=.8 for r in rows),qualifying=len(q),best_groups=dict(collections.Counter(r['best']['group'] for r in rows)),qualified_groups=dict(collections.Counter(r['best']['group'] for r in q)),qualifying_unarmed_walk=sum(r['best']['group']==0 for r in q),qualifying_unarmed_run=sum(r['best']['group']==2 for r in q))

def run(video,assets,evidence,alignment,*,dense=False):
    if sha(video)!=alignment['video_sha256']:raise ValueError('video identity mismatch')
    source=AnimationSource(assets)
    try:templates=bank(source)
    finally:source.close()
    if not templates:raise ValueError('no robe assets')
    rows=evidence['rows'];times=[r['time_ms'] for r in rows];windows=[]
    for w in alignment['windows']:
        start=w['start'];
        if dense and start not in (183,483,503):continue
        ticks={int(k):v for k,v in w['ticks'].items()};accepted=[tuple(x) for x in w['accepted']];cap=cv2.VideoCapture(str(video));cap.set(cv2.CAP_PROP_POS_MSEC,start*1000);out=[]
        try:
            while True:
                t=cap.get(cv2.CAP_PROP_POS_MSEC);ok,f=cap.read()
                if not ok or t>=(start+8)*1000:break
                if not dense and round(t*30/1000)%6:continue
                rt=estimated_time(t,ticks,accepted)
                if rt is None:continue
                q=rows[bisect.bisect_right(times,rt)-1]
                if q['body']!=400 or not any(e['layer']==22 and e['graphic']==7939 for e in q['equipment']):continue
                gray=cv2.cvtColor(f,cv2.COLOR_BGR2GRAY)
                match=summary_rank(rank(gray,templates,ANCHOR));control=rank(gray,templates,CONTROL)[0]
                out.append(dict(obs_ms=t,estimated_rpv_ms=rt,packet_index=q['index'],packet_direction=q['direction']&7,packet_action=q['action'],**match,control_score=control['score']))
        finally:cap.release()
        windows.append(dict(start=start,summary=summarize(out),rows=out));print(start,windows[-1]['summary'],flush=True)
    allrows=[r for w in windows for r in w['rows']]
    return dict(schema='offline-rpv-local-robe-recognition/1',recording_sha256=evidence['recording_sha256'],manifest_sha256=evidence['manifest_sha256'],video_sha256=alignment['video_sha256'],asset_identity=asset_identity(assets),anchor=ANCHOR,control=CONTROL,template_count=len(templates),windows=windows,summary=summarize(allrows),limitations=['Fixed anchor transferred from v99 ghost recognition; assumes same anchor for living robe, ignores hue transformation and occluded pixels.','No composite body/equipment match; competing groups may have identical or similar pixels. Shifted control not certified empty.','Clock estimate may differ from rendered facing. Thresholds are diagnostic, not calibrated probabilities.','No video-derived group or timing enters playback.'])
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('video',type=Path);p.add_argument('assets',type=Path);p.add_argument('evidence',type=Path);p.add_argument('alignment',type=Path);p.add_argument('out',type=Path);p.add_argument('--dense',action='store_true');a=p.parse_args();r=run(a.video,a.assets,json.loads(a.evidence.read_text()),json.loads(a.alignment.read_text()),dense=a.dense);a.out.write_text(json.dumps(r,indent=2)+'\n');print(r['summary'],flush=True)
