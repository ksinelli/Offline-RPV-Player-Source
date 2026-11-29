# v229 — fast range with visible progress (private)

1. Extract. Run Build_Renderer.cmd; then Start_Fast_Range_Test.cmd.
2. Export 5:14–6:30 at 1920×1080, 30 FPS, Full Color. Confirm the desktop stays visible, a small cancelable progress dialog shows Recreating world state, and the native preview starts at the selected range. Check the MP4, including audio.
3. Close the app and upload Progress_Build_Output.zip and Progress_Profile_fast.json.

The v228 fast scheduler, native mixer and encoder are unchanged. The isolated worker initially keeps its SDL3 window hidden and attempts to reveal it after the first selected composition is captured; the progress dialog is raised before launching the worker. Interactive playback retains normal window registration. The actual hidden-window GPU/readback behavior and visibility on Windows are untested. If a GPU/backend cannot render while hidden, the export will fail instead of producing an unverified output; send the diagnostic. This is a private candidate, not a release installer. Beta.3 remains untouched.
