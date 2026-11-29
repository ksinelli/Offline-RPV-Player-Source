"""Apply the experimental audio sidecar integration to a beta.2 source copy."""
from pathlib import Path
from native_audio_capture_v226 import replace_once
import shutil

def apply(replay):
    replay=Path(replay);path=replay/'export_launch_v203.py';s=path.read_text(encoding='utf-8')
    s=replace_once(s,"    try:return configure_v202(env,session,settings,(spec,staging/'video.mp4',ffmpeg)),staging",'''    try:
        revised=configure_v202(env,session,settings,(spec,staging/'video.mp4',ffmpeg))
        revised.pop('CUO_RPV_EXPORT_NATIVE_PCM',None)
        if env.get('RPV_NATIVE_AUDIO_TEST')=='1':
            muxer=env.get('RPV_AUDIO_MUX_FFMPEG','')
            if not muxer or not Path(muxer).is_file():raise ValueError('Native audio lab requires a separate full FFmpeg executable with AAC support')
            revised['CUO_RPV_EXPORT_NATIVE_PCM']=str(staging/'native-mix.f32')
            revised['RPV_AUDIO_MUX_FFMPEG']=str(Path(muxer).resolve())
        return revised,staging''')
    s=replace_once(s,'        publish_video(stage,request)','''        if env.get('CUO_RPV_EXPORT_NATIVE_PCM'):
            from mux_native_audio import mux
            report('Adding captured native audio (no video re-encoding)…')
            stage=mux(stage,Path(env['CUO_RPV_EXPORT_NATIVE_PCM']),staging/'audio-video.mp4',env['RPV_AUDIO_MUX_FFMPEG'])
            if cancel.is_set():raise Cancelled()
        publish_video(stage,request)''')
    path.write_text(s,encoding='utf-8');shutil.copyfile(Path(__file__).with_name('mux_native_audio.py'),replay/'mux_native_audio.py')
