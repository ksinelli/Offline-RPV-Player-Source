Offline RPV Player 1.0.0-beta.4 (v229; native audio and fast range export) — unsigned Windows x64 release candidate

1. Use an existing standard Windows x64 CPython 3.13, 3.14 or 3.15 (Tcl/Tk, pip and preferably the py launcher). Install only if needed: https://www.python.org/downloads/windows/
2. Install the Microsoft .NET 10 x64 Runtime (not SDK): https://dotnet.microsoft.com/download/dotnet/10.0
3. Run the setup executable. It installs to a separate 1.0.0-beta.4 slot under LocalAppData; previous installations are not replaced.
4. Run Prepare_Runtime.cmd from the installed folder. This explicitly downloads pinned Python wheels from PyPI and three hash-verified native libraries from the pinned ClassicUO revision. No network downloads are intended during playback.
5. Launch Offline RPV Player, choose your own local Ultima Online assets and RPV.

Uninstallation retains game files, recordings, separate runtime/data and unknown or modified files. The installer is unsigned; only use a verified copy from the project owner. See SOURCE_NOTICE.txt and the corresponding source archive for licensing and build instructions.

MP4 export uses native game audio capture and the bundled AAC-enabled FFmpeg; no separate FFmpeg installation is needed.

Selected-range exports recreate world state with a visible progress dialog before encoding selected frames.
