"""Recording-scoped position candidates, derived from remote slope observations and the ghost wall gap.
Original clip remains immutable; infer only the six slope steps and nine pre-wall acknowledgments.
"""
import collections, json, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
CLIP_SHA='55233a7048b36b3eb87c3b2a1a4b9084e3c2c3e49b932b83cbb0a20b632c1371'
PLAYER=523245
SLOPE=(9888,9907,9922,9936,9955,9973)
GHOST=(12085,12093,12102,12114,12130,12141,12148,12162,12171)
START_GHOST=11853
WALL=(12260,12261)
def hue(m,friend=0x44):
    return friend if (m.get('name'),m.get('type'),m.get('serial'))==('Party',1,0xffffffff) else m['hue']
def derive(clip,timeline):
    es=clip['events']; q={r['index']:r for r in timeline}; witness=collections.defaultdict(list)
    for e in es:
        for m in e['mobiles_upsert']:
            if m['serial']!=PLAYER and m['body'] in (400,401,402,403) and 5912<=m['x']<=5915 and 463<=m['y']<=477:
                witness[m['y']].append((m['x'],m['z'],m['serial'],e['index']))
    out=[]
    for i in SLOPE:
        r=q[i];x,y,z=r['xyz'];ws=witness[y];zs={w[1] for w in ws};assert len(zs)==1 and len({w[0] for w in ws})>=2 and len({w[2] for w in ws})>=2
        m=next(m for m in es[i]['mobiles_upsert'] if m['serial']==PLAYER);assert [m[k] for k in 'xyz']==r['xyz'] and es[i]['recorded_packet_id']==151
        new=[x,y,next(iter(zs))];assert new!=r['xyz'];out.append(dict(index=i,time_ms=r['time_ms'],body=400,direction=r['direction'],before=r['xyz'],xyz=new,kind='slope_witness',witnesses=ws))
    # Start at the last raw anchor, use the ACK turn/step distinction, not modern pathfinder.
    prev=q[START_GHOST]['xyz'];assert q[START_GHOST]['source']=='absolute_packet' and q[START_GHOST]['body']==402
    for i in GHOST:
        r=q[i];assert r['interval']=='ctf_respawn_return' and es[i]['packet_id']==151
        out.append(dict(index=i,time_ms=r['time_ms'],body=402,direction=r['direction'],before=prev,xyz=r['xyz'],kind='wall_gap_candidate'));prev=r['xyz']
    wall=[next(m for m in es[i]['items_upsert'] if m['art']==128 and m['parent']==0) for i in WALL]
    assert [(m['x'],m['y'],m['z']) for m in wall]==[(5912,445,0),(5913,445,0)] and prev==[5914,445,0]
    assert not any(q[i]['source']=='absolute_packet' for i in q if GHOST[-1]<i<=WALL[-1])
    # Ghost must remain stationary until next directional or absolute event.
    next_ghost=min(i for i in q if i>GHOST[-1]);assert next_ghost==12503
    party=[e['index'] for e in es if (m:=e.get('recorded_message')) and hue(m)!=m['hue']]
    return dict(clip_sha256=CLIP_SHA,corrections=out,wall_indices=list(WALL),wall_time_ms=es[WALL[0]]['time_ms'],wall_xyz=[[m[k] for k in 'xyz'] for m in wall],ghost_stationary_until_index=next_ghost,party_message_indices=party,limitations=['Slope values corroborated across other players and lanes; not local absolute packets.','Ghost path predicted from ACKs and corroborated by the absent third wall tile and user footage; individual steps remain inferred.','Only exact supported recording; no extra moves or altered item packets.'])
def native_rows(report):
    rows=[]
    for r in report['corrections']:
        x,y,z=r['before'];a,b,c=r['xyz'];rows.append(f'            [{r["index"]}] = new({r["time_ms"]}, {r["body"]}, {r["direction"]}, {x}, {y}, {z}, {a}, {b}, {c}, {str(r["kind"]=="wall_gap_candidate").lower()}),')
    return '\n'.join(rows)
def adjust_track(track, report):
    by={r['index']:r for r in report['corrections'] if r['kind']=='slope_witness'};n=0
    for r in track['rows']:
        if r['index'] in by:
            q=by[r['index']];assert r['xyz']==q['before'];r['xyz']=q['xyz'];n+=1
    return n
def adjust_monitor(track,entries,report):
    by={r['index']:r for r in report['corrections']};count=0
    for i,q in enumerate(entries):
        if q['index'] in by:
            row=by[q['index']];track.rows[i]=(tuple(row['xyz']),row['kind'],q['index']);count+=1
    assert count==len(by)
    return track
if __name__=='__main__':
    clip=ROOT/'analysis/movement_reconstruction_v108/clip_status_text.json';assert hashlib.sha256(clip.read_bytes()).hexdigest()==CLIP_SHA
    timeline=json.loads((ROOT/'analysis/movement_reconstruction_v85/position_timeline.json').read_bytes());report=derive(json.loads(clip.read_bytes()),timeline)
    out=ROOT/'analysis/movement_reconstruction_v120';out.mkdir(exist_ok=True)
    running=json.loads((ROOT/'analysis/movement_reconstruction_v115/local_terminal_track.json').read_bytes());report['adjusted_running_rows']=adjust_track(running,report)
    (out/'local_terminal_track.json').write_text(json.dumps(running,separators=(',',':'),sort_keys=True)+'\n'); report['running_sha256']=hashlib.sha256((out/'local_terminal_track.json').read_bytes()).hexdigest()
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n');print('corrections',[(r['index'],r['before'],r['xyz']) for r in report['corrections']]);print('party',len(report['party_message_indices']),'running rows',report['adjusted_running_rows'],report['running_sha256'])
