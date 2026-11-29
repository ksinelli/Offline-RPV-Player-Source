# Third-party licensing and source locations

Original project contributions: GPL-3.0-only. Third-party licenses are not overridden by the project license. Original notices are retained under `payload-source/renderer/licenses/` and `payload-source/ffmpeg/licenses/`. The pinned source archives and hashes are under `upstream-source/`.

| Component | Source and treatment |
|---|---|
| ClassicUO | BSD 2-Clause, pinned [revision ee79d7e](https://github.com/ClassicUO/ClassicUO/tree/ee79d7ebc1cc0e53ff84fe6cae17d389e2737f93). The reconstruction kit includes historical modifications. A Windows-focused reconstructed source snapshot is included; a fresh complete upstream checkout may also be reconstructed by the kit. |
| FNA and managed bindings | Original licenses and exact submodule revisions in `payload-source/renderer/licenses/notice-evidence.json`. Source reconstruction retrieves them recursively. |
| MP3Sharp | LGPLv3; pinned [e64af84](https://github.com/andreakarasho/MP3Sharp/tree/e64af846c430b38936727de8a52f573ccf3f13fe). `upstream-source/MP3Sharp-library-source.zip` contains all library code, build project/props, readme and license from the verified upstream archive. Excludes unrelated sample media and sample/test applications. |
| FFmpeg and x264 | GPL-3.0-or-later encoder configuration. The archived source includes exact revisions, original build recipe and logs. No network functionality was configured in this encoder. |
| zlib | Patched source archive, zlib license, patch and evidence. The source archive is the patched tree, not the unmodified upstream base. |
| Go | Go 1.23.2 standard toolchain; license and patent notice preserved. |
| OrionUO | Historical behavioral reference; [MIT license](https://github.com/Hotride/OrionUO/blob/master/LICENSE) preserved. |
| RunUO and Razor | Historical behavior/format references, not bundled server code. The two archived-Razor elevation research tools with uncertain provenance were excluded. Review remaining adapted material and preserve applicable original notices. |
| Python, .NET, NumPy, Pillow, FAudio, FNA3D, SDL3 | Not redistributed in setup. Obtain separately as described in the installation instructions. Native download URLs and checksums are in `payload-source/native-dependencies.json`. |

## LGPL library replacement

MP3Sharp is shipped as a separate, replaceable DLL. Users may modify it and reverse engineer the combined work for debugging those modifications. With a .NET SDK, extract the library source, build `dotnet build MP3Sharp/MP3Sharp.csproj -c Debug -f netstandard2.0`, close all player processes, back up the installed `renderer/MP3Sharp.dll` and substitute a compatible modified assembly (same assembly identity and API). The launcher checks only the primary renderer and two configuration files, not MP3Sharp. A replacement build was not runtime-tested. Both GPLv3 and LGPLv3 texts are included. The installed notice gives the same replacement rights.

## Encoder rebuild

The previous video-only encoder is deliberately absent. The AAC-enabled recipe, exact source archives, licenses, configuration evidence and Windows smoke report are included in `encoder-corresponding-source.zip`. The build artifact and its source contents were checked by `finalize_encoder.py`. The companion offline build recipe has been syntax-checked, not independently compiled.

## Remaining review

The Windows-focused v229 snapshot omits unrelated sample/test media and precompiled non-Windows binaries. Required upstream embedded icons, background, font atlases and shader resources are retained under the repository notices; independent asset-origin verification is incomplete. See source-review.json. The renderer source archive was independently reconstructed from the verified v225 upload and audio/range overlays, not extracted from the original v229 build folder. The owner accepted beta.4 on the existing Windows environment. The 1.0.0 version-specific packaging and clean-machine installation/uninstallation require separate Windows validation. This inventory is not a legal opinion or public distribution approval.
