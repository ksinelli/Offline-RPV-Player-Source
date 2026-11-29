"""Conservative opt-in sprite-only compatibility experiment; no XYZ or feed changes.
Only remote, unarmed, nonwar legacy humans with consecutive observed adjacent
same-mode steps. The 62ms minimum original-client frame gate is a hypothetical
schedule for testing the renderer, not a recovered animation clock.
"""
import collections, hashlib, json
from pathlib import Path
from rpv_presentation_v109 import CLIP_SHA
ROOT=Path(__file__).resolve().parents[1]
DIRS=((0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1))
SCHEMA='offline-rpv-remote-sprite-experiment/1'
PROVENANCE='recorded_remote_mode_conditional_62ms_sprite_clock_not_historical'
MAX_GAP=500

def xyz(m):return tuple(m[k] for k in 'xyz')
def profile(m):return (m['body'],m['direction'],m['flags'],tuple(sorted(m['equipment'].items())))
def eligible(m):return m['body'] in (400,401) and not m['flags'] & 0x40 and not set(m['equipment']) & {'1','2','25'} and m.get('movement_run_flag_known',False)

def compile_track(clip,snap):
    player=snap['world']['player_serial']; state={m['serial']:m for m in snap['world']['mobiles']}; pending={}; rows=[]; stats=collections.Counter()
    for e in clip['events']:
        t,i=e['time_ms'],e['index']
        for s in e['mobiles_remove']: state.pop(s,None);pending.pop(s,None)
        # Explicit animations have priority; do not bridge a combat trigger.
        a=e.get('recorded_animation')
        if a:pending.pop(a['serial'],None)
        for m in e['mobiles_upsert']:
            s=m['serial']; old=state.get(s);state[s]=m
            if s==player:continue
            if e['packet_id']!=0x77 or old is None or not eligible(m) or not eligible(old):
                if old is None or profile(old)!=profile(m) or xyz(old)!=xyz(m) or e['packet_id'] in (0x20,0x78):pending.pop(s,None)
                continue
            x,y,z=xyz(m);ox,oy,oz=xyz(old);d=m['direction']&7
            if (x-ox,y-oy)!=DIRS[d] or old['direction']&7!=d or m['body']!=old['body'] or profile(old)!=profile(m):
                pending.pop(s,None);continue
            stats['qualifying_steps']+=1
            p=pending.get(s)
            origin=t
            if p and p['xyz']==xyz(old) and p['profile']==profile(m) and 0<t-p['start_ms']<=MAX_GAP:
                origin=p['origin_ms'];rows.append(dict(serial=s,start_ms=p['start_ms'],end_ms=t,index=p['index'],next_index=i,origin_ms=origin,xyz=list(p['xyz']),body=m['body'],direction=d,run=bool(m['direction']&128)))
            pending[s]=dict(start_ms=t,index=i,xyz=xyz(m),profile=profile(m),origin_ms=origin)
    rows.sort(key=lambda r:(r['serial'],r['start_ms']))
    for a,b in zip(rows,rows[1:]):
        if a['serial']==b['serial'] and a['end_ms']>b['start_ms']:raise ValueError('overlap')
    return rows,dict(stats)

def sample(row,t,applied,body,direction,position,*,explicit=False):
    if explicit or not row['start_ms']<=t<row['end_ms'] or not row['index']<=applied<row['next_index'] or body!=row['body'] or direction!=row['direction'] or list(position)!=row['xyz']:return None
    return (2 if row['run'] else 0, (t-row['origin_ms'])//62%10)

def main():
    a=ROOT/'analysis';p=a/'movement_reconstruction_v108/clip_status_text.json';raw=p.read_bytes();assert hashlib.sha256(raw).hexdigest()==CLIP_SHA
    clip=json.loads(raw);snap=json.loads((a/'classicuo_full_v66/bootstrap.json').read_bytes());rows,stats=compile_track(clip,snap)
    track=dict(schema=SCHEMA,provenance=PROVENANCE,clip_sha256=CLIP_SHA,duration_ms=clip['end_ms'],player_serial=snap['world']['player_serial'],rows=rows)
    d=a/'movement_reconstruction_v110';d.mkdir(exist_ok=True);f=d/'remote_sprite_track.json';f.write_text(json.dumps(track,separators=(',',':'))+'\n')
    report=dict(**stats,windows=len(rows),run_windows=sum(r['run'] for r in rows),walk_windows=sum(not r['run'] for r in rows),actors=len({r['serial'] for r in rows}),actor_ms=sum(r['end_ms']-r['start_ms'] for r in rows),track_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),limitations=['62ms is a minimum gate, not a demonstrated period','500ms is a diagnostic grouping cap, not an original idle threshold','Local walk/run unknown; no local animation override','No change to XYZ, camera offsets, packet times or normal playback','Only unarmed nonwar legacy humans; native runtime unverified'])
    (d/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
if __name__=='__main__':main()
