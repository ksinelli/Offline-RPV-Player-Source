"""Apply the compile-tested offline-only plugin isolation patch to the temporary source fork."""
import re
from pathlib import Path

def apply(fork):
    client=fork/'src/ClassicUO.Client'
    plugin=client/'Network/Plugin.cs'
    text=plugin.read_text('utf-8-sig')
    if 'using CUO_API;' not in text or 'PluginHeader header = new PluginHeader' not in text:
        raise ValueError('Unexpected original plugin')
    project=client/'ClassicUO.Client.csproj'
    s=project.read_text('utf-8-sig')
    s,n=re.subn(r'\s*<ItemGroup>\s*<Reference Include="cuoapi">\s*<HintPath>[^<]*cuoapi\.dll</HintPath>\s*</Reference>\s*</ItemGroup>','',s)
    if n!=1:raise ValueError('Unexpected project reference count')
    controller=client/'GameController.cs'
    t=controller.read_text('utf-8-sig')
    anchor='            PluginHost = pluginHost;'
    if t.count(anchor)!=1:raise ValueError('Unexpected plugin host assignment')
    t=t.replace(anchor,'            if (!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled || pluginHost != null)\n                throw new System.NotSupportedException("Experimental offline-only renderer requires offline mode and no plugin host");\n            PluginHost = null;')
    plugin.write_text((Path(__file__).resolve().parent/'OfflinePluginDisabled.cs').read_text('utf-8'),encoding='utf-8')
    project.write_text(s,encoding='utf-8')
    controller.write_text(t,encoding='utf-8')
    # Fail closed if other active client source depends on the external ABI.
    for p in client.rglob('*.cs'):
        # Match ASCII identifiers in raw source, regardless of legacy code page.
        # Also inspect UTF-16/32 sources when a BOM or NUL bytes indicate wide text.
        raw=p.read_bytes()
        if raw.startswith((b'\xff\xfe\x00\x00',b'\x00\x00\xfe\xff')):
            raw=raw.decode('utf-32').encode('utf-8')
        elif raw.startswith((b'\xff\xfe',b'\xfe\xff')):
            raw=raw.decode('utf-16').encode('utf-8')
        elif b'\x00' in raw:
            raise ValueError('Unexpected encoding in source audit: '+str(p.relative_to(client)))
        if re.search(rb'\bCUO_API(?:NetPipes)?\b',raw):
            raise ValueError('Remaining external API source reference: '+str(p.relative_to(client)))
    return {'external_plugins_disabled':True,'cuoapi_reference_removed':True}
