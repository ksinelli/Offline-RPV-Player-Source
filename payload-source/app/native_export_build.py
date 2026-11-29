"""Incremental upgrade of the verified v149 native source. No edits to original build."""
import re,hashlib,json,shutil,subprocess,os,tempfile,uuid,traceback
from pathlib import Path

def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def replace_once(s,old,new):
    if s.count(old)!=1:raise ValueError('Unexpected native source anchor: '+old[:120])
    return s.replace(old,new,1)

def ensure(s,old,new):
    if s.count(new)==1:return s
    return replace_once(s,old,new)

def patch_transport(s):
    for old,new in [
        ('public bool Playing => _playing;', 'public bool Playing => _seeking ? _resumeAfterSeek : _playing;'),
        ('public void RequestSeek(long target) => Seek(target);','public void RequestSeek(long target) => Seek(target, true);'),
        ('private void Seek(long requested, bool resume = false)','private void Seek(long requested, bool resume = true)'),
        ('_resumeAfterSeek = resume;','_resumeAfterSeek = resume && target < _end;'),
        ('if (_failed || _seeking) return;\n            if (_position >= _end) { Seek(_start, true); return; }','if (_failed) return;\n            if (_seeking) { _resumeAfterSeek = _seekTarget < _end && !_resumeAfterSeek; _lastTitle = -1; return; }\n            if (_position >= _end) { Seek(_start, true); return; }'),
        ('if (IntegratedControls || string.IsNullOrEmpty(_controlPath) || Environment.TickCount64 - _lastStatusWrite < 100) return;', 'if (_seeking || _failed || string.IsNullOrEmpty(_controlPath) || Environment.TickCount64 - _lastStatusWrite < (IntegratedControls ? 1000 : 100)) return;'),
        ('public bool Tick(double elapsedMs)\n        {\n            PollControls();', '''private bool _resumeCheckedV152;
        public bool Tick(double elapsedMs)
        {
            if (!_resumeCheckedV152)
            {
                _resumeCheckedV152 = true;
                if (IntegratedControls && long.TryParse(Environment.GetEnvironmentVariable("CUO_RPV_RESUME_MS"), out long resumeMs) && resumeMs > _start && resumeMs < _end)
                    Seek(resumeMs, true);
            }
            PollControls();''')]:
        s=ensure(s,old,new)
    return s

def patch_skills(s):
    guard='if (ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled && World.SkillsGroupManager.Groups.Count == 0)'
    if s.count(guard)==1:return s
    s,n=re.subn(r'(_checkCaps\.ValueChanged\s*\+=\s*UpdateSkillsValues;)(\s*)(LoadSkills\(\);)',lambda m:m[1]+m[2]+guard+'\n                World.SkillsGroupManager.MakeDefault();\n\n            '+m[3],s)
    if n!=1:raise ValueError('Unexpected native skills constructor initialization')
    return s

def source_build(project,config):
    expected=config['renderer_manifest']['cuo.dll'];matches=[]
    for d in project.glob('classicuo_build_v149*'):
        try:
            fork=d/'ClassicUO_RPV_experimental';r=json.loads((d/'patch_v149_report.json').read_text(encoding='utf-8-sig'))
            if r.get('compiled') is not True or r.get('product_hotfix')!=149 or r.get('release')!='v149':continue
            dll=fork/'bin/Debug/net10.0/cuo.dll'
            if digest(dll)!=expected:continue
            sm=r['source_manifest'];om=r['output_manifest']
            prefix='src/ClassicUO.Client/'
            if not {prefix+'Game/OfflineReplay/OfflineClipPlayerV62.cs',prefix+'Game/UI/Gumps/StandardSkillsGump.cs',prefix+'Game/OfflineReplay/OfflineReplayMode.cs'}<=sm.keys():continue
            if set(om)!={'bin/Debug/net10.0/'+n for n in ('cuo.dll','cuo.runtimeconfig.json','cuo.deps.json')}:continue
            for rel,h in (sm|om).items():
                p=fork/rel
                if not p.resolve().is_relative_to(fork.resolve()) or digest(p)!=h:raise ValueError('Source manifest mismatch')
            matches.append(fork)
        except (OSError,ValueError,KeyError,TypeError):continue
    if not matches:raise ValueError('No verified v149 source build matching the currently installed renderer was found in '+str(project)+'. Keep the original development folder and select the root containing classicuo_build_v149.')
    return max(matches,key=lambda p:p.stat().st_mtime)

def verified_base_config(root,config):
    # v152 deliberately retained the original renderer and the old config.
    # Do not compare a rebuilt DLL against the hash of a v149 source build.
    required={"cuo.dll","cuo.runtimeconfig.json","cuo.deps.json"}
    candidates=[]
    if config.get('renderer_slot','renderer')=='renderer':candidates.append(config)
    for p in sorted(root.glob('backup-v152-*/installed.json')):
        try:candidates.append(json.loads(p.read_text(encoding='utf-8-sig')))
        except (OSError,ValueError):continue
    for c in candidates:
        m=c.get('renderer_manifest',{})
        if c.get('renderer_slot','renderer')!='renderer' or set(m)!=required:continue
        try:
            if all(digest(root/'renderer'/n)==h for n,h in m.items()):return c
        except OSError:continue
    raise ValueError('The retained original v149 renderer or its verified v152 backup manifest is missing. Normal playback remains unchanged.')

def project_candidates(folder):
    folder=Path(folder).resolve()
    yield folder
    # Recognize the user's original extracted project nested under Desktop.
    for pattern in ('RPV_Offline_Player_v59','Offline_RPV_Player_v59*/RPV_Offline_Player_v59','*/RPV_Offline_Player_v59'):
        yield from sorted(folder.glob(pattern))

def locate_project(folder,root,config):
    base=verified_base_config(root,config)
    for project in dict.fromkeys(project_candidates(folder)):
        if not project.is_dir():continue
        try:return project,source_build(project,base)
        except ValueError:continue
    raise ValueError('No verified original v149 source was found. Select the folder RPV_Offline_Player_v59 containing classicuo_build_v149 (not just Desktop).')

def patch_worldsave(s):
    a='public void ResetSnapshot(string path)\n        {'
    b='public void ApplyDelta(JsonElement delta)\n        {'
    s=replace_once(s,a,a+'\n            OfflineWorldSaveV158.Reset();')
    # Apply only after the existing time/order check, for both playback and seeking.
    c='if (t < CurrentReplayTimeMs) throw new InvalidDataException("Non-monotonic replay time");'
    if s.count(b)!=1:raise ValueError('Unexpected delta importer')
    return replace_once(s,c,c+'\n            OfflineWorldSaveV158.Apply(_world, delta);')

def build_renderer(project,root,config,progress,log,capture=True):
    log=Path(log)
    log.parent.mkdir(parents=True,exist_ok=True)
    log.write_text('v159 export hotfix 1 — build diagnostics\n',encoding='utf-8')
    project,original=locate_project(project,root,config)
    with log.open('a',encoding='utf-8') as f:f.write('Verified source: '+str(original)+'\n')
    dotnet=shutil.which('dotnet')
    if not dotnet:raise RuntimeError('The original .NET SDK is required for this one-time automatic renderer upgrade.')
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('DOTNET_') and not k.upper().startswith('CORECLR_')}
    env['DOTNET_CLI_TELEMETRY_OPTOUT']='1'
    sdk=subprocess.check_output([dotnet,'--list-sdks'],env=env,text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if not any(l.startswith('10.') for l in sdk.splitlines()):raise RuntimeError('.NET 10 SDK required for this one-time upgrade.')
    scratch=Path(tempfile.mkdtemp(prefix='rpv-v159-build-',dir=project));stage=root/(('renderer-export-v159-' if capture else 'renderer-v158-')+uuid.uuid4().hex)
    try:
        progress('Copying verified native source; previous builds remain intact…');fork=scratch/'ClassicUO_RPV_experimental'
        shutil.copytree(original,fork,ignore=shutil.ignore_patterns('.git','bin','obj','.vs'))
        src=fork/'src/ClassicUO.Client';transport=src/'Game/OfflineReplay/OfflineClipPlayerV62.cs';skills=src/'Game/UI/Gumps/StandardSkillsGump.cs'
        for p,fn in [(transport,patch_transport),(skills,patch_skills)]:p.write_text(fn(p.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n')
        importer=src/'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs'
        importer.write_text(patch_worldsave(importer.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n')
        shutil.copy2(Path(__file__).with_name('OfflineWorldSaveV158.cs'),src/'Game/OfflineReplay/OfflineWorldSaveV158.cs')
        if capture:
            controller=src/'GameController.cs'
            original_controller=controller.read_text(encoding='utf-8-sig')
            try:patched_controller=patch_controller(original_controller)
            except ValueError:
                with log.open('a',encoding='utf-8') as f:
                    f.write('\nGameController.cs source-anchor diagnostics:\n')
                    for token in ('Time.Delta', '_offlineClip.Tick', '_suppressedDraw = false', '_totalElapsed > x', 'base.Draw(gameTime)', 'UO.GameCursor?.Draw', 'base.OnExiting'):
                        pos=original_controller.find(token)
                        f.write('\n'+token+':\n'+(original_controller[max(0,pos-200):pos+450] if pos>=0 else '[not found]')+'\n')
                raise
            controller.write_text(patched_controller,encoding='utf-8',newline='\n')
            shutil.copy2(Path(__file__).with_name('OfflineVideoExportV157.cs'),src/'Game/OfflineReplay/OfflineVideoExportV157.cs')
        progress('Compiling '+('separate export' if capture else 'world-save playback')+' renderer automatically…')
        with log.open('a',encoding='utf-8') as f:
            f.write(sdk+'\n');f.flush()
            subprocess.run([dotnet,'build','-c','Debug',str(src/'ClassicUO.Client.csproj'),'--nologo','-v','minimal','-p:RestoreIgnoreFailedSources=true'],cwd=fork,env=env,stdout=f,stderr=subprocess.STDOUT,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        out=fork/'bin/Debug/net10.0';required=('cuo.dll','cuo.runtimeconfig.json','cuo.deps.json')
        if not all((out/n).is_file() for n in required):raise RuntimeError('Compiled renderer files missing.')
        # The bundled runtime must be compatible with the new output.
        previous=root/'renderer'/'cuo.runtimeconfig.json'
        if json.loads((out/'cuo.runtimeconfig.json').read_text())!=json.loads(previous.read_text()):raise RuntimeError('Renderer requests a different runtime; old installation retained.')
        progress('Staging upgraded renderer…')
        shutil.copytree(out,stage,ignore=shutil.ignore_patterns('settings.json','profiles','Profiles','*.log','*.rpv','*.dmp','crashlogs','sessions','rpv_sessions','*.pdb'))
        manifest={n:digest(stage/n) for n in required}
        return stage,manifest
    except BaseException:
        with log.open('a',encoding='utf-8') as f:f.write('\n'+traceback.format_exc()+'\n')
        shutil.rmtree(stage,ignore_errors=True);raise
    finally:shutil.rmtree(scratch,ignore_errors=True)


def patch_controller(s):
    # Pinned ClassicUO Draw ends after the final composite has reached the backbuffer.
    a='base.Draw(gameTime);'
    if s.count(a)!=1 or s.count('_renderTargets.Draw(_uoSpriteBatch);')!=1 or s.index(a)<s.index('_renderTargets.Draw(_uoSpriteBatch);'):
        raise ValueError('Unexpected native drawing pipeline; export hook withheld.')
    g='ClassicUO.Game.OfflineReplay.OfflineVideoExportV157'
    s=replace_once(s,a,a+'\n            if ('+g+'.Capture(GraphicsDevice, _offlineClip)) Exit();')
    # Override the export renderer's simulation clock, not the source packet timestamps.
    clock='Time.Delta = (float)gameTime.ElapsedGameTime.TotalSeconds;'
    s=replace_once(s,clock,clock+'\n            if ('+g+'.Advance(_offlineClip, Time.Ticks, out uint exportTicks, out float exportDelta)) { Time.Ticks = exportTicks; Time.Delta = exportDelta; }')
    s=replace_once(s,'_offlineClip.Tick(gameTime.ElapsedGameTime.TotalMilliseconds)', '_offlineClip.Tick('+g+'.ReplayDelta(gameTime.ElapsedGameTime.TotalMilliseconds))')
    # The actual pinned source can contain a blank line, CRLF or different
    # indentation here. Match the two statements, not their formatting. Keep
    # the original threshold expression and its entire if/else body intact.
    draw = re.compile(r'(?<![\w.])(?P<reset>_suppressedDraw\s*=\s*false\s*;)(?P<gap>\s+)(?P<cond>if\s*\(\s*_totalElapsed\s*>\s*x\s*\))(?=\s*\{)')
    matches = list(draw.finditer(s))
    if len(matches) != 1:
        raise ValueError('Unexpected native draw-throttle block (expected one match, found '+str(len(matches))+'). See export-v159-build.log for the actual source excerpt.')
    m = matches[0]
    indent = re.search(r'(?:^|\n)([ \t]*)$', m['gap'])
    indent = indent[1] if indent else '            '
    hook = ('if ('+g+'.ClockActive) { _suppressedDraw = !'+g+'.DrawDue; if (_suppressedDraw) SuppressDraw(); }\n'+indent+'else ')
    s = s[:m.start('cond')] + hook + s[m.start('cond'):]

    s=replace_once(s,'UO.GameCursor?.Draw(_uoSpriteBatch);','if (!'+g+'.Enabled) UO.GameCursor?.Draw(_uoSpriteBatch);')
    s=replace_once(s,'base.OnExiting(sender, args);',g+'.Cancel();\n            base.OnExiting(sender, args);')
    return s
