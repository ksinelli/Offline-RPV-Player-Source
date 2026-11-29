# Offline RPV Player — 1.0.0 | Windows x64

This source tree corresponds to the assembled 1.0.0 installer (derived from the beta.4 release-review package). The owner accepted beta.2 installation and playback under Python 3.15, visual MP4 export, and the separate v226 real-RPV audio export. The beta.3 integration defaults to the v226 native mixer capture during export and uses a single AAC-enabled encoder for both video and final audio mux. The bundled custom Windows encoder passed eight synthetic Windows encode/mux/readback scenarios. Do not substitute the previous video-only encoder. Interactive playback does not enable native mix capture.

## Staged source and binary inputs

- `payload-source/`: exact installer payload source, notices, and configuration.
- `installer/`: Windows setup, launcher and uninstaller sources, with a separate 1.0.0 install slot.
- `renderer-build/`: original 194-file verified v229 reconstruction kit, including v225 seek fixes, v226 audio overlay, and v227–229 fast range/progress overlays. The kit retains the historical lab instructions and probe.
- `upstream-source/v229-windows-renderer-source.zip`: exact collected v225 source with the v226–229 overlays reapplied and a fresh source manifest. It is a reconstruction, not independent proof of the exact compiled tree. Unrelated sample/test media and non-Windows binaries are omitted; required Windows build resources and upstream notices are retained. See source-review.json.
- `accepted-renderer-sha256.json`: original hashes for the primary and FNA assemblies tested by the owner; release-metadata-sanitization.json maps these to the repackaged release DLLs, and their two configuration files.
- `upstream-source/`: MP3Sharp and zlib source archives. The exact new FFmpeg/x264 source build artifact and report are included.
- `encoder-reference-source-entries.json.gz`: per-file hashes from the previously verified pinned FFmpeg/x264 archives, for comparing the new build's source without depending on tar metadata.

## Encoder provenance and installer assembly

GitHub PR #4 and Actions run 46308414842 built the custom Windows encoder and passed the Windows smoke tests. The binary hash and report were verified, all 11,321 pinned upstream source files matched, and the earlier beta.3 installer passed independent reassembly. `upstream-source/encoder-corresponding-source.zip` contains the actual build recipe, source tarballs, license notices, toolchain/configuration evidence and smoke report. For offline rebuilding, extract this archive under `upstream-source/` and run `bash tools/build_encoder_audio_offline.sh /absolute/new/output`. The offline recipe passed shell syntax checking; the GitHub network-fetch build, not this offline variant, was compiled.

Run `python assemble.py PATH_TO_BINARY_INPUTS OUTPUT.exe` with Go and Python installed and the exact binary inputs specified in `assembly-inputs.json`. The reconstruction kit can rebuild the renderer using .NET and pinned upstream source; build paths and compiler versions may cause hash differences. The matching input binaries, except separately provisioned runtime dependencies, can be extracted from the published self-extracting installer as a ZIP. This is not a claim that every dependency is bit-reproducible from source.

## Tests

- `python test_integrated_audio.py`: local synthetic all-quality and custom-range H.264/AAC mux tests, video packet integrity, pixel format, range refusal and cancellation. These use the host FFmpeg, not the Windows executable; the Windows-specific report is included.
- `python test_provision.py`: simulated native retrieval and Python version selection tests.
- In `installer/`: `go test install_safety.go install_safety_test.go -v`.
- In `renderer-build/replay/`: `python -m unittest test_native_seek_ui_v222 test_native_seek_gumps_v223 test_native_seek_inventory_v224 test_native_seek_pose_sound_v225 test_audio_lab -v`.
- `python renderer-build/rebuild_renderer.py --preflight`: reconstruction manifest check.

The owner accepted beta.3 custom-range export, v228 speed and v229 progress presentation in isolated labs. The v229 test exported 76 seconds at 1080p/30 FPS Full Color in 39.04 seconds, with 9360 pre-range draws skipped. The owner reported successful beta.4 Windows smoke testing. The privacy repack changed only two CodeView PDB paths and the integrity manifests. The 1.0.0 package also changes version-specific wrappers, paths and notices; the final one-click setup adds automatic runtime preparation and a tightly scoped metadata repair. The owner confirmed successful repair, launch and Pink Wizard playback. The exact final installer has not been tested on a clean machine or used for an independently reported export test. Real audio/visual parity against full pre-roll and clean-machine install/uninstall remain outstanding. AAC encoding is lossy. The exact native audio mix is captured at the audio device format and native mixer block granularity; this does not imply exact sample-for-sample reproduction of an arbitrary interactive run.

## Distribution

Original contributions are GPL-3.0-only; preserve applicable original third-party licenses. See THIRD_PARTY.md and the installed SOURCE_NOTICE.txt. This source package is not a legal clearance; independent upstream asset provenance review remains incomplete. Do not include proprietary game assets, private recordings or logs in a public release.

## Privacy-preserving release metadata

The owner-tested cuo.dll and FNA.dll contained absolute local build paths in the CodeView debug entries. The release-review package changes only their null-terminated PDB pathname fields to relative names, leaving all other bytes and file lengths unchanged. Use `python sanitize_pe_debug_path.py PATH_TO_CUO_DLL PATH_TO_FNA_DLL` on unsigned rebuilt copies before packaging. See release-metadata-sanitization.json for exact original/repackaged hash mapping. Build hashes can vary; exact assembly expects the listed binary inputs.

The source snapshot also replaces two absolute local paths in the historical `RPV_OFFLINE_PATCH_STATUS.json` record with relative directory labels. Its manifest and source archive digest are updated; no source code or resource bytes were changed.

## One-click setup

The setup build includes `automatic_runtime.go` and `repair_manifest.go`. The older manual `Prepare_Runtime.cmd` remains a fallback; the installed README describes that fallback, not a required step. The renderer gate retains its legacy expected revision token and separately records renderer version v229. The test `repair_manifest_test.go` uses an extracted prior 1.0.0 package as `installer/fixture`, and the current release manifest and renderer manifest as `installer/new-manifest.json` and `installer/new-renderer.json`; with those fixtures run `go test install_safety.go install_safety_test.go repair_manifest.go repair_manifest_test.go -v` in installer/. The earlier erroneous installer is superseded, not distributed.
