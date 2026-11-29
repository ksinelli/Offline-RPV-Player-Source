"""Resolve a separately installed Microsoft .NET 10 x64 runtime."""
import os
import subprocess
from pathlib import Path

def dotnet_host():
    root = os.environ.get('ProgramW6432') or os.environ.get('ProgramFiles')
    if not root or not Path(root).is_absolute():
        raise RuntimeError('Microsoft .NET 10 x64 Runtime is required. Install it from https://dotnet.microsoft.com/en-us/download/dotnet/10.0')
    host = Path(root) / 'dotnet' / 'dotnet.exe'
    if not host.is_file():
        raise RuntimeError('Microsoft .NET 10 x64 Runtime is required. Install it from https://dotnet.microsoft.com/en-us/download/dotnet/10.0')
    return host

def require_dotnet():
    host = dotnet_host()
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('DOTNET_', 'CORECLR_'))}
    env.update(DOTNET_ROOT=str(host.parent), DOTNET_CLI_TELEMETRY_OPTOUT='1')
    try:
        r = subprocess.run([str(host), '--list-runtimes'], env=env, capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError('Cannot query the installed Microsoft .NET 10 x64 Runtime.') from exc
    if not any(line.startswith('Microsoft.NETCore.App 10.') for line in r.stdout.splitlines()):
        raise RuntimeError('Microsoft .NET 10 x64 Runtime is required. Install it from https://dotnet.microsoft.com/en-us/download/dotnet/10.0')
    return host
