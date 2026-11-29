"""Opt-in native mix capture lab. Applies to the reconstructed v225 tree only."""
from pathlib import Path
import shutil

def replace_once(s, a, b):
    if s.count(a)!=1: raise ValueError(f'Unexpected source anchor count {s.count(a)}: {a[:100]}')
    return s.replace(a,b,1)

def apply(root):
    root=Path(root)
    fna=root/'external/FNA'
    sf=fna/'src/Audio/SoundEffect.cs'
    cs=fna/'FNA.Core.csproj'
    exp=root/'src/ClassicUO.Client/Game/OfflineReplay/OfflineNativeExportV202.cs'
    ctrl=root/'src/ClassicUO.Client/GameController.cs'
    changes={}
    s=sf.read_text(encoding='utf-8-sig')
    s=replace_once(s,'\t\t\t\tif (FAudio.FAudio_CreateMasteringVoice(', '\t\t\t\tNativeMixCapture.Register(Handle);\n\t\t\t\tif (FAudio.FAudio_CreateMasteringVoice(')
    s=replace_once(s,'\t\t\t\tCurveDistanceScaler = 1.0f;', '\t\t\t\tNativeMixCapture.Bind(Handle, MasterVoice, DeviceDetails.OutputFormat.Format.nChannels);\n\t\t\t\tCurveDistanceScaler = 1.0f;')
    changes[sf]=s
    s=cs.read_text(encoding='utf-8-sig')
    s=replace_once(s,'<Compile Include="src\\Audio\\SoundEffect.cs" />','<Compile Include="src\\Audio\\SoundEffect.cs" />\n\t\t<Compile Include="src\\Audio\\NativeMixCapture.cs" />')
    changes[cs]=s
    s=exp.read_text(encoding='utf-8-sig')
    s=replace_once(s,'using Microsoft.Xna.Framework.Graphics;','using Microsoft.Xna.Framework.Graphics;\nusing Microsoft.Xna.Framework.Audio;')
    s=replace_once(s,'            _steps = Steps().GetEnumerator();','            _steps = Steps().GetEnumerator();')
    # Tail updates after the final captured frame, ending at the requested half-open range.
    a='''                    sample += 1000;
                }
            }
        }
        public void ValidateClip'''
    b='''                    sample += 1000;
                }
            }
            if (NativeMixCapture.Enabled)
            {
                long end = _end * _fps;
                while (grid < end) { yield return (grid, false, -1); grid += 4L * _fps; }
                yield return (end, false, -1);
            }
        }
        public void ValidateClip'''
    s=replace_once(s,a,b)
    s=replace_once(s,'                throw new InvalidDataException("Export requires the complete recording from its initial snapshot");','                throw new InvalidDataException("Export requires the complete recording from its initial snapshot");\n            if (NativeMixCapture.Enabled) NativeMixCapture.Begin(_start, _end);')
    s=replace_once(s,'            if (!_steps.MoveNext()) throw new InvalidDataException("Export schedule ended prematurely");','''            if (!_steps.MoveNext())
            {
                if (!NativeMixCapture.Enabled || _written != _count) throw new InvalidDataException("Export schedule ended prematurely");
                NativeMixCapture.Finish(_end);
                FinalizeOutput();
                return false;
            }''')
    s=replace_once(s,'            TargetMs = step.numerator / _fps;','            if (NativeMixCapture.Enabled) NativeMixCapture.AdvanceTo(ticks);\n            TargetMs = step.numerator / _fps;')
    s=replace_once(s,'            if (_written == _count)\n            {\n                long finalizeStart','            if (_written == _count && !NativeMixCapture.Enabled) FinalizeOutput();\n        }\n        private void FinalizeOutput()\n        {\n                long finalizeStart')
    s=replace_once(s,'                Console.WriteLine($"RPV EXPORT202 COMPLETE frames={_written} file={_output}");\n            }\n        }','                Console.WriteLine($"RPV EXPORT202 COMPLETE frames={_written} file={_output}");\n        }')
    s=replace_once(s,'            _steps.Dispose();','            _steps.Dispose();\n            if (NativeMixCapture.Enabled) NativeMixCapture.Abort();')
    changes[exp]=s
    # Check all anchors before writing anything. The ordinary interactive code is unchanged.
    for p, data in changes.items(): p.write_text(data,encoding='utf-8')
    shutil.copyfile(Path(__file__).with_name('NativeMixCapture.cs'),fna/'src/Audio/NativeMixCapture.cs')
    return {'native_mixer_capture_opt_in':True,'audio_advance_before_packet_dispatch':True,'tail_updates_until_requested_end':True,'normal_export_unchanged':True,'normal_playback_unchanged':True,'native_compiled':False}
