# Offline RPV Player

An unofficial, open-source Windows player for historical Ultima Online Razor packet video (`.rpv`) recordings. Revisit old gameplay without connecting to a game server, or export a selected portion as an MP4 with native game audio.

**Version:** 1.0.0 (renderer v229). **License:** GPL-3.0-only for original contributions; third-party components retain their own licenses. **Status:** initial release; Windows x64.

## Features

- Offline, server-free RPV playback using a modified ClassicUO renderer and your own legally obtained Ultima Online client assets.
- Pause, seek, movable gameplay/UI windows, minimap and replayed game state.
- Historical behavior reconstruction with particular attention to Defiance UOR recordings; not a guarantee of compatibility with every shard or client version.
- H.264 MP4 export with native game audio, selectable quality and custom time ranges. Earlier game state is reconstructed without rendering most preceding frames; a progress dialog reports preparation and encoding.
- No additional FFmpeg installation is required.

## Getting started

1. Obtain the matching setup executable and source package from the [release page](https://github.com/ksinelli/Offline-RPV-Player-Source/releases). The installer is unsigned; verify its SHA-256 before running it.
2. Have a standard x64 CPython 3.13, 3.14 or 3.15 installation (including Tcl/Tk and pip) and the [Microsoft .NET 10 x64 Runtime](https://dotnet.microsoft.com/download/dotnet/10.0). You only need one supported Python version. [Python downloads](https://www.python.org/downloads/windows/).
3. Run setup and follow its prompts. It detects an existing compatible Python installation and, with your permission, automatically prepares pinned Python wheels and three hash-verified native dependencies, then launches the player. Internet access is needed for this preparation. No manual batch commands are required.
4. Choose your own local Ultima Online client data and an RPV recording. Use the desktop or Start menu shortcut for subsequent launches. Playback is designed to work offline after preparation.

## Source and development

The Python application, Windows installer and renderer patch chain are in `payload-source/`, `installer/` and `renderer-build/`. The matching renderer source, encoder sources and other third-party source materials are in `upstream-source/`. See [BUILD.md](BUILD.md) for exact assembly, source reconstruction and test instructions; [THIRD_PARTY.md](THIRD_PARTY.md) for notices; and `validation.json` for the scope of testing.

The project is an AI-assisted software engineering and preservation project: requirements definition, analysis of historical packet formats, reproducible experiments, regression tests, Windows acceptance testing and release packaging. Human visual and audio review guided the historical reconstruction. It is not an official Ultima Online, Razor or ClassicUO product. No original game data or private recordings are intentionally distributed.

## Known limitations

- Compatibility varies across recordings, client versions and shards; missing original packet information may require reconstruction.
- Exporting a late range requires earlier simulation and audio preparation, which can take time. One owner test exported a 76-second 1080p Full Color clip in about 39 seconds, including preparation. Hardware and recordings vary.
- AAC is lossy. Native game audio capture was accepted by the owner, but exhaustive sample/visual parity comparisons have not been performed.
- The installer is unsigned. The owner tested beta.4 on an existing Windows environment; the owner also successfully used the final 1.0.0 setup to repair an existing installation, launch the player and view a real RPV. Fresh-machine setup/uninstall, all supported Python versions, and final-package export have not been independently validated.

## Credits

Built on [ClassicUO](https://github.com/ClassicUO/ClassicUO), FNA, FFmpeg/x264 and other open-source components. Original upstream license notices and source revisions are retained. See [THIRD_PARTY.md](THIRD_PARTY.md).
