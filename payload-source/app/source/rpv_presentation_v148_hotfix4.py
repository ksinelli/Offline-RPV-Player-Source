"""Recording-local presentation evidence: no changes to original coordinates or packet times."""
import bisect, collections, math
from offline_rpv import DIRECTIONS

# Exact spell-field artwork orientations (not broad ranges of static art).
FIELDS={0x80:'wall',0x3915:'poison',0x3922:'poison',0x398c:'fire',0x3996:'fire',0x3967:'paralyze',0x3979:'paralyze',0x3946:'energy',0x3956:'energy'}

def retire_fields(boot, clip):
    active={}; closed=collections.defaultdict(list); born_groups=collections.defaultdict(set)
    def key(it):
        return (it['art'],it['x'],it['y'],it['z']) if it['parent']==0 and it['hue']==0 and it['art'] in FIELDS else None
    for it in boot['world']['items']:
        if (k:=key(it)):active[it['serial']]=(k,None,None)
    for e in clip['events']:
        t=e['time_ms']
        for s in e['items_remove']:
            r=active.pop(s,None)
            if r and r[1] is not None:
                family=FIELDS[r[0][0]];closed[family].append(t-r[1]);born_groups[family].add(r[1])
        for it in e['items_upsert']:
            s=it['serial']; k=key(it); r=active.get(s)
            if k is None:active.pop(s,None)
            elif r and r[0]==k:active[s]=(k,r[1],t)
            else:active[s]=(k,t,t)
    bounds={};stats={}
    for family,ages in closed.items():
        # Locate dominant half-second/one-second lifetime cluster, rather than
        # requiring early dispels and anomalous old deletions to match it.
        ordered=sorted(ages); best=[];right=0
        for left,a in enumerate(ordered):
            if a<1000:continue
            right=max(right,left)
            while right<len(ordered) and ordered[right]<=a+1000:right+=1
            if right-left>len(best):best=ordered[left:right]
        row=stats[family]={'explicit_removals':len(ages),'cluster_count':len(best),'inferred_removals':0}
        if len(best)>=15 and len(born_groups[family])>=5 and len(best)>=.6*len(ages):
            bounds[family]=math.ceil(max(best)/100)*100+100;row['bound_ms']=bounds[family]
    es=clip['events'];times=[e['time_ms'] for e in es]
    for s,(k,born,last) in active.items():
        f=FIELDS[k[0]];bound=bounds.get(f)
        if bound is None or born is None or last>=born+bound:continue
        idx=bisect.bisect_left(times,born+bound)
        if idx>=len(es):continue
        # These are terminal unclosed lifecycles only, and have no future refresh
        # at or after the deadline. Original removals are never moved or shortened.
        e=es[idx]
        if s in e['items_remove'] or any(i['serial']==s for i in e['items_upsert']):continue
        e['items_remove'].append(s);stats[f]['inferred_removals']+=1
    return clip,stats


def gait_windows(clip,boot,audit):
    """Use native frame selection. Windows bound movement mode only, not frames."""
    world=boot['world'];player=world['player_serial'];mob={m['serial']:m for m in world['mobiles']};items={i['serial']:i for i in world['items']}
    mount={i['parent']:(i['serial'],i['art']) for i in items.values() if i['layer']==25}; local={r['index']:r for r in audit['rows']}; pending={};prior={};stats=collections.Counter();events=clip['events']
    def finish(s,e):
        p=pending.pop(s,None)
        if p is None:return
        gap=e['time_ms']-p['time_ms']; length=min(gap,500)
        if length<=0:return
        if s==player:
            # Use observed step cadence, not the stripped running flag.
            sample=gap if gap<=500 and e.get('_step_actor')==s else prior.get(s)
            if sample is None:sample=400 if not p['mount_serial'] else 200
            p['run']=sample<=(150 if p['mount_serial'] else 250)
        p['start_ms']=p.pop('time_ms');p['end_ms']=p['start_ms']+length;p['next_index']=e['index'];p.pop('_unused',None)
        events[p['index']]['replay_gait']=[*events[p['index']].get('replay_gait',[]),p];stats['windows']+=1;stats['local' if s==player else 'remote']+=1;stats['mounted' if p['mount_serial'] else 'unmounted']+=1
    def step(s,e,m,xy,d,run):
        if m['body'] not in (400,401):finish(s,e);return
        old=pending.get(s);gap=e['time_ms']-old['time_ms'] if old else 0;end=dict(e,_step_actor=s);finish(s,end)
        if 0<gap<=500:prior[s]=gap
        ms,ma=mount.get(s,(0,0));pending[s]=dict(serial=s,index=e['index'],time_ms=e['time_ms'],xy=list(xy),direction=d,body=m['body'],mount_serial=ms,mount_art=ma,run=run,provenance='local_cadence_hypothesis' if s==player else 'remote_recorded_mode')
    # finish() consumes a row; preserve start time before it mutates the row.
    for e in events:
        op=e['packet_id']
        for s in e['mobiles_remove']:finish(s,e);mob.pop(s,None);mount.pop(s,None);prior.pop(s,None)
        for k in e['items_remove']:
            prev=items.pop(k,None)
            if prev and prev['layer']==25:finish(prev['parent'],e);mount.pop(prev['parent'],None);prior.pop(prev['parent'],None)
        for it in e['items_upsert']:
            prev=items.get(it['serial']);items[it['serial']]=it
            if prev and prev['layer']==25 and (it['parent'],it['layer'],it['art'])!=(prev['parent'],prev['layer'],prev['art']):finish(prev['parent'],e);mount.pop(prev['parent'],None);prior.pop(prev['parent'],None)
            if it['layer']==25 and it['parent'] and mount.get(it['parent'])!=(it['serial'],it['art']):finish(it['parent'],e);mount[it['parent']]=(it['serial'],it['art']);prior.pop(it['parent'],None)
        a=e.get('recorded_animation')
        if a:finish(a['serial'],e);prior.pop(a['serial'],None)
        for m in e['mobiles_upsert']:
            s=m['serial'];old=mob.get(s);mob[s]=m
            if s==player:
                if op in (0x20,0x77,0x78):finish(s,e);prior.pop(s,None)
                continue
            d=m['direction']&7
            if op==0x77 and old and old['body']==m['body'] and m.get('movement_run_flag_known') and (m['x']-old['x'],m['y']-old['y'])==DIRECTIONS[d]:step(s,e,m,(m['x'],m['y']),d,bool(m['direction']&128))
            elif old is None or op in (0x20,0x77,0x78) or any(old[k]!=m[k] for k in ('x','y','z','body','direction')):finish(s,e)
        if op==0x97:
            r=local[e['index']];m=mob[player]
            if r['action']=='step':step(player,e,m,r['after_xy'],r['direction']&7,False)
            else:finish(player,e)
    for s in list(pending):finish(s,dict(index=len(events),time_ms=clip['end_ms']))
    return clip,dict(stats)


def legacy_status(info,parsed):
    # Conservative early-legacy recording profile. Do not assign the
    # ambiguous 0x04 flag to later recordings without supporting evidence.
    return info['date_utc'][:10]<'2009-01-01' and not any(info['raw'][r['raw_offset']]==0x17 for r in parsed['events'])
