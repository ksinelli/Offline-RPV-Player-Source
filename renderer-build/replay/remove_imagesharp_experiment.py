"""Private experiment: remove the one known ImageSharp consumer in pinned ClassicUO."""
from pathlib import Path
import shutil

def once(s,old,new):
    if s.count(old)!=1:raise ValueError('World-map source changed: '+old[:100])
    return s.replace(old,new,1)

def apply(fork):
    root=Path(fork)
    project=root/'src/ClassicUO.Utility/ClassicUO.Utility.csproj'
    text=project.read_text(encoding='utf-8-sig')
    text=once(text,'    <PackageReference Include="SixLabors.ImageSharp" Version="3.1.11" />\n','')
    gump=root/'src/ClassicUO.Client/Game/UI/Gumps/WorldMapGump.cs'
    s=gump.read_text(encoding='utf-8-sig')
    for u in ('using SixLabors.ImageSharp.Formats.Png;\n','using SixLabors.ImageSharp.PixelFormats;\n'):
        s=once(s,u,'')
    s=once(s,'$"map{mapIndex}_{hash}.png"','$"map{mapIndex}_{hash}_rgba_v1.png"')
    s=once(s,'var size = (realWidth + OFFSET_PIX) * (realHeight + OFFSET_PIX);','var size = OfflineMapPng.CheckedPixelCount(checked(realWidth + OFFSET_PIX), checked(realHeight + OFFSET_PIX));')
    start=s.index('                        using var img = new SixLabors.ImageSharp.Image<Byte4>')
    end=s.index('                        var huesLoader',start)
    s=s[:start]+'                        var imgSpan = new uint[size];\n\n'+s[end:]
    if s.count('imgSpan[block].PackedValue')!=2 or s.count('cc.PackedValue')!=6:
        raise ValueError('Unexpected pixel assignments')
    s=s.replace('imgSpan[block].PackedValue','imgSpan[block]').replace('cc.PackedValue','cc')
    start=s.index('                        var imageEncoder = new PngEncoder')
    end=s.index('                        img.Save(stream2, imageEncoder);',start)+len('                        img.Save(stream2, imageEncoder);')
    s=s[:start]+'''                        Directory.CreateDirectory(_mapsCachePath);
                        OfflineMapPng.WriteAtomic(fileMapPath, realWidth + OFFSET_PIX, realHeight + OFFSET_PIX, imgSpan);'''+s[end:]
    # Check known source tree before editing. Compilation is the additional guard.
    for p in (root/'src').rglob('*.cs'):
        if p!=gump and 'SixLabors.ImageSharp' in p.read_text(encoding='utf-8-sig',errors='replace'):
            raise ValueError('Additional ImageSharp reference: '+str(p.relative_to(root)))
    if 'SixLabors.ImageSharp' in s:raise ValueError('Remaining world map reference')
    gump.write_text(s,encoding='utf-8')
    project.write_text(text,encoding='utf-8')
    shutil.copyfile(Path(__file__).with_name('OfflineMapPng.cs'),gump.with_name('OfflineMapPng.cs'))
