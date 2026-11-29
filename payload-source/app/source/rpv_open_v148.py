"""Prepare a complete, independent replay package from a supported original RPV.
No filename-, shard-, or game-mode-based knowledge is used."""
import hashlib,json,copy,collections,sys
from pathlib import Path
from rpv_inspector import inspect,parse_events,parse_world_snapshot
from rpv_classicuo_full_v148 import export_full, MAX_CLIP_BYTES
from rpv_classicuo_feed_v55 import encode_line
from rpv_portable_movement_v129 import extract
from rpv_portable_evidence_v132 import audit as portable_audit
from rpv_native_reconstruction_v133 import annotate_clip
from rpv_ack_fallback_v134 import audit_local
import rpv_native_sound_v101 as sound
import rpv_native_effects_v102 as effects
import rpv_native_animations_v103 as animations
import rpv_native_deaths_v104 as deaths
import rpv_corpse_lifecycle_v105 as corpses
import rpv_status_text_v108 as text
import rpv_housing_v135 as housing
import rpv_house_integrity_v141 as houses
import rpv_mounted_locomotion_v136 as mounts
import rpv_wall_retirement_v138 as walls
import rpv_visibility_evidence_v139 as visibility
import rpv_visibility_preview_v146 as visible
import rpv_inventory_v117 as inventory
import rpv_presentation_v148_hotfix4 as presentation

def digest(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_bytes())
def write(p,data):p.write_bytes(encode_line(data))

def check_inventory(boot,clip,track):
    # Match native importer's ownership expectation at every recorded cursor.
    scene={i['serial']:i for i in boot['world']['items']}; states=track['states']; k=0
    if not states or states[0]['cursor']!=0:raise ValueError('Missing inventory bootstrap')
    for cursor in range(len(clip['events'])+1):
        if cursor:
            e=clip['events'][cursor-1]
            for serial in e['items_remove']:scene.pop(serial,None)
            for it in e['items_upsert']:scene[it['serial']]=it
        while k+1<len(states) and states[k+1]['cursor']<=cursor:k+=1
        state=states[k];root=state['backpack']
        if not root:continue
        native=scene.get(root['serial'])
        if not native or native['parent']!=track['player'] or native['layer']!=21 or native['art']!=root['art']:
            return f'Backpack identity conflict at packet cursor {cursor}'
        known={root['serial']}
        for row in state['items']:
            if row['serial'] in scene or row['serial'] in known or row['parent'] not in known or row['layer']!=0:
                return f'Inventory ownership conflict at packet cursor {cursor}'
            known.add(row['serial'])
    return None

def prepare(path,out,progress=print):
    path=Path(path).resolve();out=Path(out).resolve();out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):raise ValueError('Preparation requires an empty output folder; no existing files overwritten.')
    # Copy input bytes once to avoid the original changing during multi-pass analysis.
    source=out/'source.rpv'; raw=path.read_bytes(); source.write_bytes(raw); sha=digest(raw)
    info=inspect(source)
    if info['format_version']!=4:raise ValueError(f'Unsupported RPV storage format {info["format_version"]}; this release supports v4.')
    if not info['md5_valid']:raise ValueError('RPV checksum failed.')
    parsed=parse_events(info)
    if not parsed['complete'] or parsed['error']:raise ValueError('Unsupported or incomplete packet stream: '+str(parsed['error']))
    declared=info['declared_duration_ms']; effective=info['duration_ms']
    recovery=info.get('timing_recovery')
    if recovery:
        progress(f'RPV clock recovery: {len(recovery["anomalies"])} backward-clock boundary/boundaries; preserving packet order and every other delay. Exact timing at affected boundaries is unknown.')
    if effective!=declared:
        progress(f'RPV timing metadata: header {declared} ms, last packet {parsed["total_ms"]} ms; using {effective} ms.' + ('' if recovery else ' No recorded timestamps changed.'))
    snapshot=parse_world_snapshot(info); facet=snapshot['player_start']['facet']
    if not 0<=facet<=5:raise ValueError(f'Unsupported initial map facet {facet}')
    # The local movement extractor rejects unsupported session/movement/facet transitions.
    local,*_=extract(info)
    progress('Exporting original packet timeline and verifying world-state checkpoints…')
    base_report=export_full(source,out,map_index=facet); boot=read(out/'bootstrap.json');base=read(out/'clip.json');clip=copy.deepcopy(base)
    warnings=[]; summary={}
    if recovery: warnings.append('Backward recording-clock anomaly recovered with zero delay at affected boundary; exact historical timing there is unknown.')
    def optional(name,fn):
        nonlocal clip
        candidate=copy.deepcopy(clip)
        try:
            candidate,details=fn(candidate)
        except (ValueError,KeyError,IndexError,AssertionError,TypeError,OverflowError) as exc:
            warnings.append(f'{name} unavailable: {exc}');progress(warnings[-1]);return
        clip=candidate;summary[name]=details
    def bind(fn,*args):
        def action(c):
            r=fn(c,*args);return c,len(r) if isinstance(r,list) else {k:len(v) if isinstance(v,list) else v for k,v in r.items()}
        return action
    progress('Adding packet-backed sound, effects, animation, messages and housing…')
    for name,handler in [('sound',sound),('effects',effects),('animations',animations),('messages',text)]:
        optional(name,bind(handler.bind,info,parsed))
    optional('deaths',bind(deaths.bind,boot,info,parsed));optional('corpse_layers',bind(corpses.bind,boot))
    optional('housing',bind(housing.bind,boot,info,parsed))
    optional('house_cache',lambda c:(houses.annotate(c,(r:=houses.audit(source))),len(r['restorations'])))
    progress('Reconstructing movement and mounted animation evidence…')
    def ack(c):
        t,_=portable_audit(source);result,stats,_=annotate_clip(c,boot,local,t);return result,stats
    optional('acknowledged_movement',ack)
    optional('mounted_locomotion',lambda c:mounts.compile_windows(c,boot,audit_local(local)))
    optional('generic_gait',lambda c:presentation.gait_windows(c,boot,audit_local(local)))
    def wall_pass(c):
        return presentation.retire_fields(boot,c)
    optional('wall_retirement',wall_pass)
    def visibility_pass(c):
        result,r=visible.annotate(c,visibility.audit(source));return result,{'spans':len(r['spans']),'events':r['annotated_events']}
    optional('visibility',visibility_pass)
    # Verify original event identity, time and all base deltas; only known housing tags
    # and append-only conditional wall retirement may alter existing fields.
    if base['end_ms']!=effective or clip['end_ms']!=effective:raise ValueError('Effective duration mismatch')
    if len(clip['events'])!=len(parsed['events']) or len(base['events'])!=len(clip['events']):raise ValueError('Event coverage incomplete')
    for i,(a,b,p) in enumerate(zip(base['events'],clip['events'],parsed['events'])):
        if (b['index'],b['time_ms'],b['packet_id'])!=(i,p['time_ms'],info['raw'][p['raw_offset']]):raise ValueError('Original event identity changed')
        for k,v in a.items():
            if k=='items_remove':
                if b[k][:len(v)]!=v:raise ValueError('Original removal changed')
            elif k=='items_upsert':
                if [{k0:v0 for k0,v0 in row.items() if k0!='legacy_multi'} for row in b[k]]!=v:raise ValueError('Original item update changed')
            elif b[k]!=v:raise ValueError('Original delta changed: '+k)
    progress('Preparing the recorded backpack and equipment…')
    track=inventory.generate(source); track_sha=None
    if track['recording_sha256']!=sha or track['player']!=boot['world']['player_serial'] or track['packet_count']!=len(clip['events']):raise ValueError('Inventory identity mismatch')
    if track['duration_ms']!=effective:raise ValueError('Inventory duration mismatch')
    conflict=check_inventory(boot,clip,track)
    if conflict:
        # Preserve paperdoll/item inspection and normal scene; withhold only the
        # ambiguous overlay rather than causing a native inventory exception.
        warning=conflict+'; backpack-content overlay withheld for this recording.'
        warnings.append(warning);progress(warning)
        track=dict(track,states=[dict(cursor=0,time_ms=0,backpack=None,contents_observed=False,open_packets=0,gump_id=None,items=[],observed_containers=[],worn=[])])
    data=encode_line(track)
    if len(data)>8*1024*1024:raise ValueError('Inventory exceeds native 8 MiB limit')
    (out/'inventory.json').write_bytes(data);track_sha=digest(data)
    clip_data=encode_line(clip)
    if len(clip_data)>MAX_CLIP_BYTES:raise ValueError('Prepared feed exceeds native 128 MiB limit; long recordings are not supported yet.')
    (out/'clip.json').write_bytes(clip_data)
    report=dict(schema='offline-rpv-open/1',recording_sha256=sha,player_name=info['player'],shard=info['shard'],storage_version=4,map_index=facet,duration_ms=info['duration_ms'],declared_duration_ms=declared,last_packet_time_ms=parsed['total_ms'],duration_extended=effective!=declared,packet_count=len(parsed['events']),bootstrap_sha256=digest((out/'bootstrap.json').read_bytes()),clip_sha256=digest(clip_data),inventory_sha256=track_sha,inventory_states=len(track['states']),checkpoint_parity=base_report['normalized_checkpoint_parity'],features=summary,warnings=warnings)
    report['legacy_poison']=presentation.legacy_status(info,parsed)
    report['initial_skills']=snapshot['player_start_skills'] if all(r['lock']<=2 for r in snapshot['player_start_skills']) else []
    report['skill_update_packets']=sum(info['raw'][p['raw_offset']]==0x3a for p in parsed['events'])
    if recovery: report['timing_recovery']=recovery
    write(out/'prepared.json',report); source.unlink();return report

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('output',type=Path);a=p.parse_args();print(json.dumps(prepare(a.rpv,a.output),indent=2))
