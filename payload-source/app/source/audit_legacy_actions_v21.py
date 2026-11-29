#!/usr/bin/env python3
"""Report resolved 0x6E groups for user's RPV using local client conversion data.

Maps/group counts follow OrionUO's documented historical-client-compatible
implementation, NOT a verified exact Defiance UO client from 2009-2012.
"""
import argparse, csv, json
from collections import Counter
from pathlib import Path
from rpv_inspector import inspect,parse_events
from offline_rpv import WorldState
from uo_animation import read_body_def
from uo_legacy_actions import LegacyActionResolver
from rpv_historical_animation import decode_animation_command


def audit(rpv:Path,assets:Path,out:Path):
    info=inspect(rpv);parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete']:
        raise ValueError('RPV failed integrity verification')
    resolver=LegacyActionResolver(assets)
    body_def=read_body_def(next((p for p in assets.iterdir() if p.name.lower()=='body.def'),assets/'body.def'))
    world=WorldState(info['world']); rows=[];counts=Counter(); actions=Counter();sources=Counter()
    raw=info['raw']
    for ev in parsed['events']:
        p=raw[ev['raw_offset']:ev['raw_offset']+ev['packet_size']]
        if p[0]!=0x6e:
            world.apply(p,ev['time_ms'])
            continue
        cmd=decode_animation_command(p,ev['time_ms'])
        m=world.mobiles.get(cmd.serial)
        orig_body=m.body if m else None
        effective_body=body_def.get(orig_body,(orig_body,0))[0] if orig_body is not None else None
        if orig_body is None:
            counts['unknown_mobile_body']+=1
            group='';klass='unknown';source='unknown'
        else:
            mapping=resolver.resolve(orig_body,cmd.raw_action,effective_body)
            group=mapping.group;klass=mapping.body_class;source=mapping.source
            counts['model_group_resolved']+=1
            if cmd.raw_action>34:counts['previously_unhandled_high_id_resolved_by_model']+=1
            if mapping.mapped_by_def:counts['used_local_def_replacement']+=1
            else:counts['used_client_modulo_fallback']+=1
            sources[source]+=1
        actions[cmd.raw_action]+=1
        rows.append({'time_ms':ev['time_ms'],'mobile_serial':f'{cmd.serial:08X}',
                     'mobile_name':m.name if m and m.name else '',
                     'raw_action':cmd.raw_action,'raw_hex':f'0x{cmd.raw_action:04X}',
                     'body':orig_body if orig_body is not None else '',
                     'body_after_Body_def':effective_body if effective_body is not None else '',
                     'class':klass,'resolved_group_model':group,'mapping_source':source,
                     'frame_count':cmd.frame_count,'delay':cmd.delay})
        world.apply(p,ev['time_ms'])
    out.mkdir(parents=True,exist_ok=True)
    with (out/'client_group_audit.csv').open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]) if rows else ['time_ms'])
        writer.writeheader();writer.writerows(rows)
    report={'rpv':rpv.name,'events':len(rows),'counts':dict(counts),
            'mapping_sources':dict(sources),'local_def_files_available':{
               'Anim1.def':resolver.files[1] is not None,'Anim2.def':resolver.files[2] is not None},
            'definition_mapping_counts':{'Anim1.def':len(resolver.maps[1]),'Anim2.def':len(resolver.maps[2])},
            'raw_action_frequency':dict(actions.most_common()),
            'interpretation':'The supplied patched-client Anim1.def and Anim2.def override an OrionUO-style 0x6E compatibility model. These are concrete definitions from the supplied modern installation, not proof of the exact Defiance-era client or its animation timing. Unmapped actions use the documented modulo fallback.'}
    (out/'client_group_audit.json').write_text(json.dumps(report,indent=2))
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('rpv',type=Path);p.add_argument('--assets',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();print(json.dumps(audit(a.rpv,a.assets,a.out),indent=2))
