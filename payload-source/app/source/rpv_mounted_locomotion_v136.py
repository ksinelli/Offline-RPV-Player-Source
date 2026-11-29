"""Bounded mounted locomotion evidence; does not alter positions or packet times.
Remote mode is recorded; local fast-cadence mode is an explicitly conditional hypothesis.
"""
import collections, copy, hashlib, json
from pathlib import Path
DIRS=((0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1))

def compile_windows(clip, bootstrap, audit):
    world=bootstrap['world']; player=world['player_serial']; mobiles={m['serial']:m for m in world['mobiles']}
    items={it['serial']:it for it in world['items']}; mounts={it['parent']:it for it in items.values() if it['layer']==25 and it['parent'] in mobiles}
    local={r['index']:r for r in audit['rows']}; pending={}; rows=[]; counts=collections.Counter(); seen=set()
    def barrier(s):pending.pop(s,None)
    def mount_id(s):
        it=mounts.get(s);return (it['serial'],it['art']) if it and it['art']!=0x3e96 else None
    def step(s,e,xy,d,run,body,compatible):
        mid=mount_id(s)
        if not mid or body not in (400,401):barrier(s);return
        seen.add(s);counts['local_steps' if s==player else 'remote_steps']+=1
        t=e['time_ms'];i=e['index'];p=pending.get(s); gap=t-p['start'] if p else 0
        if p and p['mount']==mid and p['body']==body and 0<gap<=500 and (xy[0]-p['xy'][0],xy[1]-p['xy'][1])==DIRS[d]:
            # Local run bit absent: require two successive short non-batched gaps.
            # Timing cannot prove mode; no automatic walking claim for slower data.
            inferred=s==player and 50<=gap<=150 and 50<=p['prior_gap']<=150
            if (s!=player and p['run'] is not None and p['run']==run) or inferred:
                rows.append(dict(serial=s,start_ms=p['start'],end_ms=t,index=p['index'],next_index=i,xy=list(p['xy']),direction=p['direction'],body=body,mount_serial=mid[0],mount_art=mid[1],run=True if inferred else p['run'],provenance='local_fast_cadence_hypothesis' if inferred else 'remote_recorded_mode',endpoint_compatible=p['compatible']))
            prior_gap=gap
        else:prior_gap=0
        pending[s]=dict(start=t,index=i,xy=xy,direction=d,body=body,mount=mid,run=run,prior_gap=prior_gap,compatible=compatible)
    for e in clip['events']:
        op=e['packet_id'];i=e['index']
        # Equipment changes are barriers even when a serial is removed and reused.
        for s in e['mobiles_remove']:
            barrier(s);mobiles.pop(s,None);mounts.pop(s,None)
        for k in e['items_remove']:
            old=items.pop(k,None)
            if old and old['layer']==25:
                s=old['parent'];barrier(s)
                if mounts.get(s,{}).get('serial')==k:mounts.pop(s,None)
        for it in e['items_upsert']:
            k=it['serial'];old=items.get(k);items[k]=it
            if old and old['layer']==25 and (old['parent'],old['layer'],old['art'])!=(it['parent'],it['layer'],it['art']):
                s=old['parent'];barrier(s)
                if mounts.get(s,{}).get('serial')==k:mounts.pop(s,None)
            if it['layer']==25 and it['parent']:
                s=it['parent'];prior=mount_id(s);mounts[s]=it
                if mount_id(s)!=prior:barrier(s)
        anim=e.get('recorded_animation')
        if anim:barrier(anim['serial'])
        for m in e['mobiles_upsert']:
            s=m['serial'];old=mobiles.get(s);mobiles[s]=m
            if old is None or old['body']!=m['body'] or op in (0x20,0x78):barrier(s);continue
            if s==player:
                if op==0x77:barrier(s)
                continue
            if op==0x77:
                dx=m['x']-old['x'];dy=m['y']-old['y'];d=m['direction']&7
                if (dx,dy)==DIRS[d] and m.get('movement_run_flag_known'):
                    step(s,e,(m['x'],m['y']),d,bool(m['direction']&128),m['body'],True)
                else:barrier(s)
            elif (m['x'],m['y'],m['direction'])!=(old['x'],old['y'],old['direction']):barrier(s)
        if op==0x97:
            r=local[i];m=mobiles[player]
            if r['action']=='step':step(player,e,tuple(r['after_xy']),r['direction']&7,None,m['body'],r.get('endpoint_compatible',False))
            else:barrier(player)
    by_index={e['index']:e for e in clip['events']}
    out=copy.deepcopy(clip);target={e['index']:e for e in out['events']}
    for row in rows:
        if 'mounted_locomotion' in by_index[row['index']]:raise ValueError('already annotated')
        target[row['index']].setdefault('mounted_locomotion',[]).append(row)
    counts.update(windows=len(rows),local_windows=sum(r['serial']==player for r in rows),remote_run_windows=sum(r['serial']!=player and r['run'] for r in rows),remote_walk_windows=sum(r['serial']!=player and not r['run'] for r in rows),mounted_step_actors=len(seen),window_actors=len({r['serial'] for r in rows}),local_endpoint_compatible_windows=sum(r['serial']==player and r['endpoint_compatible'] for r in rows))
    return out,dict(counts)

def strip(clip):
    out=copy.deepcopy(clip)
    for e in out['events']:e.pop('mounted_locomotion',None)
    return out

def main():
    root=Path(__file__).resolve().parents[1];a=root/'analysis';p=a/'movement_reconstruction_v135/pink';dest=a/'movement_reconstruction_v136';dest.mkdir(exist_ok=True)
    clip=json.loads((p/'clip_housing_ack.json').read_bytes());boot=json.loads((p/'bootstrap.json').read_bytes());audit=json.loads((a/'movement_reconstruction_v134/pink.json').read_bytes());out,report=compile_windows(clip,boot,audit);assert strip(out)==clip
    f=dest/'clip_housing_ack_mounts.json';f.write_text(json.dumps(out,separators=(',',':'))+'\n');report['clip_sha256']=hashlib.sha256(f.read_bytes()).hexdigest();report['events']=len(out['events']);(dest/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(report)
if __name__=='__main__':main()
