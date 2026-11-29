import os, subprocess, tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent/'payload-changes'/'app'))
from external_dotnet import dotnet_host, require_dotnet

class RuntimeTests(unittest.TestCase):
    def test_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError,'Microsoft .NET 10'):
                dotnet_host()
    def test_relative_rejected(self):
        with patch.dict(os.environ, {'ProgramFiles':'relative'}, clear=True):
            with self.assertRaises(RuntimeError):dotnet_host()
    def test_host_exists_and_runtime_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            host=Path(tmp)/'dotnet'/'dotnet.exe';host.parent.mkdir();host.touch()
            with patch.dict(os.environ, {'ProgramW6432':tmp,'DOTNET_ROOT':'wrong'}, clear=True):
                with patch('external_dotnet.subprocess.run',return_value=subprocess.CompletedProcess([],0,'Microsoft.NETCore.App 10.0.15 [x]\n','')) as call:
                    self.assertEqual(require_dotnet(),host)
                    self.assertEqual(call.call_args.kwargs['env']['DOTNET_ROOT'],str(host.parent))
                    self.assertEqual(call.call_args.args[0],[str(host),'--list-runtimes'])
                with patch('external_dotnet.subprocess.run',return_value=subprocess.CompletedProcess([],0,'Microsoft.NETCore.App 9.0.0 [x]\n','')):
                    with self.assertRaises(RuntimeError):require_dotnet()
    def test_failed_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            host=Path(tmp)/'dotnet'/'dotnet.exe';host.parent.mkdir();host.touch()
            with patch.dict(os.environ, {'ProgramFiles':tmp},clear=True),patch('external_dotnet.subprocess.run',side_effect=subprocess.TimeoutExpired('dotnet',20)):
                with self.assertRaisesRegex(RuntimeError,'Cannot query'):require_dotnet()
if __name__=='__main__': unittest.main()
