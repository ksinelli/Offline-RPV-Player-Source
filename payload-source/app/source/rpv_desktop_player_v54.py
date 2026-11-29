#!/usr/bin/env python3
"""RPV desktop player v0.54: supervised out-of-process offline rendering.

Tk/Pillow app. No server, Razor, or installed UO client required, only game assets.
This is a stepping stone toward a ClassicUO-based rendering frontend, NOT
an implementation of the ClassicUO client or a universal RPV decoder.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from queue import Empty, Queue
from tempfile import NamedTemporaryFile
import argparse
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk
from rpv_player_core_v53 import (load_layout, save_layout, recorded_layout,
                                  move_gump, resize_viewport, grow_canvas_for_viewport)
from rpv_player_worker_v54 import (IsolatedReplayWorker, ReplayMetadata,
                                   WorkerUnavailable, RemotePlaybackError)


class PlayerWindow:
    PREVIEW_MS = 120  # UI preview cadence; video export has independent FPS

    def __init__(self, root: tk.Tk, *, rpv: Path | None = None, assets: Path | None = None,
                 layout: Path | None = None):
        self.root = root
        self.root.title('Offline RPV Player — v0.54 isolated prototype')
        self.root.geometry('1260x840')
        self.root.minsize(820, 550)
        self.root.configure(bg='#1d232e')
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='rpv-render')
        self.session: ReplayMetadata | None = None
        self.engine: IsolatedReplayWorker | None = None
        self._opening_engine: IsolatedReplayWorker | None = None
        self.open_future = None
        self.rpv = Path(rpv) if rpv else None
        self.assets = Path(assets) if assets else None
        self.layout = None
        self.saved_layout_file = Path(layout) if layout else None
        self.current_image: Image.Image | None = None
        self.tk_image = None
        self.display_scale = 1.0
        self.timeline_ms = 0
        self.requested_ms: int | None = None
        self.requested_mode = 'render'
        self.future = None
        self.drag = None
        self.is_playing = False
        self.play_started_at = 0.0
        self.play_started_ms = 0
        self._ignore_scale = False
        self.export_process = None
        self.export_thread = None
        self.export_output = None
        self.events = Queue()
        self._closed = False
        self._make_interface()
        self.root.protocol('WM_DELETE_WINDOW', self.close)
        self.root.after(40, self._poll)
        if self.rpv and self.assets:
            self.root.after(100, self.open_selected)

    def _make_interface(self):
        m = tk.Menu(self.root)
        fm = tk.Menu(m, tearoff=0)
        fm.add_command(label='Open RPV…', command=self.choose_rpv)
        fm.add_command(label='Choose UO assets folder…', command=self.choose_assets)
        fm.add_separator()
        fm.add_command(label='Save UI layout…', command=self.save_layout_dialog)
        fm.add_command(label='Load UI layout…', command=self.load_layout_dialog)
        fm.add_separator()
        fm.add_command(label='Export MP4 clip…', command=self.export_dialog)
        fm.add_separator()
        fm.add_command(label='Exit', command=self.close)
        m.add_cascade(label='File', menu=fm)
        vm = tk.Menu(m, tearoff=0)
        self.edit_var = tk.BooleanVar(value=True)
        vm.add_checkbutton(label='Show layout editing handles', variable=self.edit_var,
                           command=self._display_image)
        vm.add_separator()
        for title, dims in [('932 × 704 (OBS reference)', (932, 704)),
                            ('800 × 600', (800, 600)),
                            ('1024 × 768', (1024, 768)),
                            ('1200 × 850', (1200, 850))]:
            vm.add_command(label=title, command=lambda d=dims: self.set_viewport_preset(*d))
        m.add_cascade(label='Viewport', menu=vm)
        self.root.configure(menu=m)

        toolbar = ttk.Frame(self.root, padding=6)
        toolbar.pack(side='top', fill='x')
        ttk.Button(toolbar, text='Open RPV', command=self.choose_rpv).pack(side='left', padx=2)
        ttk.Button(toolbar, text='UO assets', command=self.choose_assets).pack(side='left', padx=2)
        self.play_btn = ttk.Button(toolbar, text='▶ Play', command=self.toggle_play)
        self.play_btn.pack(side='left', padx=8)
        ttk.Button(toolbar, text='−5 sec', command=lambda: self.seek_offset(-5000)).pack(side='left')
        ttk.Button(toolbar, text='+5 sec', command=lambda: self.seek_offset(5000)).pack(side='left', padx=3)
        ttk.Label(toolbar, text='Speed:').pack(side='left', padx=(12, 4))
        self.speed_var = tk.StringVar(value='1×')
        combo = ttk.Combobox(toolbar, width=5, textvariable=self.speed_var,
                             values=('0.5×', '1×', '1.5×', '2×'), state='readonly')
        combo.pack(side='left')
        combo.bind('<<ComboboxSelected>>', self._speed_changed)
        ttk.Button(toolbar, text='Export MP4', command=self.export_dialog).pack(side='right', padx=3)
        self.cancel_btn = ttk.Button(toolbar, text='Cancel export', command=self.cancel_export)
        self.cancel_btn.pack(side='right', padx=3)
        self.cancel_btn.configure(state='disabled')

        timeline = ttk.Frame(self.root, padding=(10, 3, 10, 4))
        timeline.pack(side='top', fill='x')
        self.time_label = ttk.Label(timeline, text='00:00 / 00:00', width=17)
        self.time_label.pack(side='right')
        self.seek_var = tk.DoubleVar(value=0.0)
        self.seek_slider = ttk.Scale(timeline, orient='horizontal', variable=self.seek_var,
                                     from_=0, to=1, command=self._timeline_dragged)
        self.seek_slider.pack(side='left', fill='x', expand=True, padx=(0, 10))

        self.screen = tk.Canvas(self.root, bg='#050608', highlightthickness=0, cursor='arrow')
        self.screen.pack(side='top', fill='both', expand=True, padx=8, pady=4)
        self.screen.bind('<ButtonPress-1>', self._mouse_down)
        self.screen.bind('<B1-Motion>', self._mouse_move)
        self.screen.bind('<ButtonRelease-1>', self._mouse_up)
        self.screen.bind('<Configure>', lambda _evt: self._display_image())

        self.status_var = tk.StringVar(value='Open an RPV and choose a folder with Ultima Online art/map assets.')
        ttk.Label(self.root, textvariable=self.status_var, padding=5).pack(side='bottom', fill='x')
        self.root.bind('<space>', lambda _evt: self.toggle_play())
        self.root.bind('<Left>', lambda _evt: self.seek_offset(-5000))
        self.root.bind('<Right>', lambda _evt: self.seek_offset(5000))

    @staticmethod
    def time_string(ms: int) -> str:
        s = max(0, int(ms)) // 1000
        return f'{s // 60:02d}:{s % 60:02d}'

    def choose_rpv(self):
        name = filedialog.askopenfilename(title='Open Razor Packet Video', filetypes=[('Razor RPV', '*.RPV *.rpv'), ('All files', '*.*')])
        if name:
            self.rpv = Path(name)
            if self.assets:
                self.open_selected()
            else:
                self.status_var.set('RPV selected. Choose an Ultima Online assets folder.')

    def choose_assets(self):
        path = filedialog.askdirectory(title='Select folder containing UO map, art, animation and gump assets')
        if path:
            self.assets = Path(path)
            if self.rpv:
                self.open_selected()

    def open_selected(self):
        """Open and validate asynchronously; no parsing or rendering on Tk's thread."""
        self.pause()
        if self.rpv is None or self.assets is None:
            return
        if ((self.future is not None and not self.future.done()) or
                (self.open_future is not None and not self.open_future.done())):
            self.status_var.set('Previous renderer operation still running; try again.')
            return
        try:
            new_layout = recorded_layout(self.rpv)
            new_engine = IsolatedReplayWorker()
            self._opening_engine = new_engine
            if self.engine is not None:
                self.engine.close()
                self.engine = None
            self.session = None
            self.layout = new_layout
            self.timeline_ms = 0
            self.current_image = None
            self.requested_ms = None
            self.root.title(f'Offline RPV Player — {self.rpv.name}')
            self.status_var.set('Validating RPV and starting isolated renderer…')
            self.open_future = self.pool.submit(new_engine.open, self.rpv, self.assets, new_layout)
        except Exception as exc:
            self.session = None
            self.status_var.set(f'Open failed: {exc}')
            messagebox.showerror('Could not open RPV', str(exc))

    def request_frame(self, t_ms: int, *, recompose: bool = False):
        if self.session is None or self.engine is None:
            return
        self.requested_ms = min(self.session.duration_ms, max(0, int(t_ms)))
        self.requested_mode = 'recompose' if recompose else 'render'
        self._start_render_if_idle()

    def _start_render_if_idle(self):
        if self.future is not None and not self.future.done():
            return
        if self.requested_ms is None or self.session is None or self.engine is None:
            return
        t_ms = self.requested_ms
        self.requested_ms = None
        layout = self.layout
        engine = self.engine
        mode = self.requested_mode

        def job():
            old_restarts = engine.restart_count
            actual_ms, image = engine.render(t_ms, layout, recompose=(mode == 'recompose'))
            return (actual_ms, image, layout, engine.restart_count > old_restarts)

        self.future = self.pool.submit(job)

    def _poll(self):
        if self._closed:
            return
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == 'progress':
                    self.status_var.set(value)
                elif kind == 'success':
                    self.status_var.set(value)
                    self.cancel_btn.configure(state='disabled')
                    self.export_process = None
                    messagebox.showinfo('MP4 saved', value)
                elif kind == 'failure':
                    self.status_var.set(value)
                    self.cancel_btn.configure(state='disabled')
                    self.export_process = None
                    messagebox.showerror('MP4 export failed', value)
        except Empty:
            pass

        if self.open_future is not None and self.open_future.done():
            finished_open = self.open_future
            self.open_future = None
            try:
                metadata = finished_open.result()
                engine = self._opening_engine
                if engine is None:
                    raise RuntimeError('Missing renderer after opening')
                self.engine = engine
                self._opening_engine = None
                self.session = metadata
                if self.saved_layout_file and self.saved_layout_file.is_file():
                    loaded, sha = load_layout(self.saved_layout_file)
                    if sha is None or sha == metadata.sha256:
                        self.layout = loaded
                self._ignore_scale = True
                self.seek_slider.configure(to=metadata.duration_ms / 1000)
                self.seek_var.set(0)
                self._ignore_scale = False
                self.status_var.set('Recording validated in isolated process. Rendering first frame…')
                self.request_frame(0)
            except Exception as exc:
                if self._opening_engine is not None:
                    self._opening_engine.close()
                    self._opening_engine = None
                self.session = None
                self.engine = None
                self.status_var.set(f'Open failed: {exc}')
                messagebox.showerror('Could not open RPV', str(exc))

        if self.future is not None and self.future.done():
            finished = self.future
            self.future = None
            try:
                t_ms, image, drawn_layout, worker_restarted = finished.result()
                if self.engine and self.layout == drawn_layout:
                    self.current_image = image
                    self.timeline_ms = t_ms
                    self._ignore_scale = True
                    self.seek_var.set(t_ms / 1000)
                    self._ignore_scale = False
                    self.time_label.configure(text=f'{self.time_string(t_ms)} / {self.time_string(self.session.duration_ms)}')
                    self._display_image()
                    if worker_restarted:
                        self.status_var.set('Renderer process restarted after failure; replay resumed at selected time.')
                    if self.status_var.get().startswith('Recording validated'):
                        self.status_var.set('Ready. Gumps are draggable; export uses your saved layout.')
            except Exception as exc:
                self.pause()
                self.requested_ms = None  # don't automatically spin on a repeatable failing frame
                self.status_var.set(f'Playback stopped safely: {exc}')
                messagebox.showerror('Renderer encountered an error', str(exc))
            self._start_render_if_idle()

        if self.is_playing and self.session:
            mult = float(self.speed_var.get().replace('×',''))
            play_t = self.play_started_ms + int((time.perf_counter() - self.play_started_at) * 1000 * mult)
            if play_t >= self.session.duration_ms:
                play_t = self.session.duration_ms
                self.pause()
            if abs(play_t - self.timeline_ms) > self.PREVIEW_MS:
                self.request_frame(play_t)
        self.root.after(40, self._poll)

    def _display_image(self):
        if self.current_image is None:
            return
        canvas_w = max(10, self.screen.winfo_width() - 8)
        canvas_h = max(10, self.screen.winfo_height() - 8)
        self.display_scale = min(canvas_w / self.current_image.width,
                                 canvas_h / self.current_image.height, 1.0)
        display_w = max(1, int(self.current_image.width * self.display_scale))
        display_h = max(1, int(self.current_image.height * self.display_scale))
        preview = self.current_image.resize((display_w, display_h), Image.Resampling.BILINEAR)
        self.tk_image = ImageTk.PhotoImage(preview)
        self.screen.delete('all')
        self.screen.create_image(4, 4, image=self.tk_image, anchor='nw')
        if self.edit_var.get() and self.layout:
            l = self.layout
            for name, (x, y, w, h) in {
                    'minimap': (l.radar_x, l.radar_y, 200, 200),
                    'status': (l.status_x, l.status_y, 154, 60),
                    'journal': (l.journal_x, l.journal_y, l.journal_width, l.journal_height),
            }.items():
                a, b = 4 + x * self.display_scale, 4 + y * self.display_scale
                self.screen.create_rectangle(a, b, a + w * self.display_scale,
                                             b + h * self.display_scale,
                                             outline='#31d0da', dash=(5, 3), width=1)
                self.screen.create_text(a + 3, b + 2, text=f'{name} (drag)', anchor='nw',
                                        fill='#c4fffa', font=('TkDefaultFont', 9, 'bold'))
            vx, vy = 4 + (l.viewport_x + l.viewport_width) * self.display_scale, 4 + (l.viewport_y + l.viewport_height) * self.display_scale
            self.screen.create_rectangle(vx - 10, vy - 10, vx, vy, fill='#ffcc55', outline='#653b00')

    def _mouse_coords(self, event):
        return ((event.x - 4) / max(.01, self.display_scale),
                (event.y - 4) / max(.01, self.display_scale))

    def _mouse_down(self, evt):
        if not self.layout or not self.edit_var.get():
            return
        x, y = self._mouse_coords(evt)
        l = self.layout
        vx, vy = l.viewport_x + l.viewport_width, l.viewport_y + l.viewport_height
        if vx - 17 <= x <= vx + 10 and vy - 17 <= y <= vy + 10:
            self.drag = ('viewport', x, y, l)
            return
        for name, x0, y0, w, h in [
            ('journal', l.journal_x, l.journal_y, l.journal_width, l.journal_height),
            ('status', l.status_x, l.status_y, 154, 60),
            ('minimap', l.radar_x, l.radar_y, 200, 200)]:
            if x0 <= x < x0 + w and y0 <= y < y0 + h:
                self.drag = (name, x, y, l)
                return

    def _mouse_move(self, evt):
        if not self.drag or not self.layout:
            return
        kind, origin_x, origin_y, original_layout = self.drag
        x, y = self._mouse_coords(evt)
        dx, dy = x - origin_x, y - origin_y
        try:
            if kind == 'viewport':
                new = resize_viewport(original_layout, original_layout.viewport_width + dx,
                                      original_layout.viewport_height + dy)
            else:
                fx, fy = {'minimap': ('radar_x', 'radar_y'),
                          'status': ('status_x', 'status_y'),
                          'journal': ('journal_x', 'journal_y')}[kind]
                new = move_gump(original_layout, kind, getattr(original_layout, fx) + dx,
                                getattr(original_layout, fy) + dy)
        except ValueError:
            return
        if new == self.layout:
            return
        self.layout = new
        if kind == 'viewport':
            self.request_frame(self.timeline_ms)
        elif self.engine:
            self.request_frame(self.timeline_ms, recompose=True)

    def _mouse_up(self, _evt):
        if self.drag:
            self.drag = None
            if self.engine:
                self.request_frame(self.timeline_ms)

    def set_viewport_preset(self, w: int, h: int):
        if not self.layout:
            return
        try:
            self.layout = grow_canvas_for_viewport(self.layout, w, h)
            self.request_frame(self.timeline_ms)
            self.status_var.set(f'Viewport set to {w}×{h}; native sprites are not stretched.')
        except Exception as exc:
            messagebox.showerror('Cannot resize viewport', str(exc))

    def toggle_play(self):
        if self.session is None:
            return
        if self.is_playing:
            self.pause()
        else:
            if self.timeline_ms >= self.session.duration_ms:
                self.request_frame(0)
            self.is_playing = True
            self.play_started_ms = self.timeline_ms
            self.play_started_at = time.perf_counter()
            self.play_btn.configure(text='⏸ Pause')

    def pause(self):
        self.is_playing = False
        self.play_btn.configure(text='▶ Play')

    def _speed_changed(self, _evt):
        if self.is_playing:
            self.play_started_ms = self.timeline_ms
            self.play_started_at = time.perf_counter()

    def seek_offset(self, delta: int):
        self.pause()
        self.request_frame(self.timeline_ms + delta)

    def _timeline_dragged(self, val):
        if self._ignore_scale or self.session is None:
            return
        self.pause()
        self.request_frame(round(float(val) * 1000))

    def save_layout_dialog(self):
        if not self.layout:
            return
        output = filedialog.asksaveasfilename(title='Save UI layout', defaultextension='.json',
                                               filetypes=[('RPV layout JSON','*.json')])
        if output:
            try:
                save_layout(Path(output), self.layout, self.session.sha256 if self.session else None)
                self.saved_layout_file = Path(output)
                self.status_var.set(f'Layout saved to {output}')
            except Exception as exc:
                messagebox.showerror('Layout save failed', str(exc))

    def load_layout_dialog(self):
        if not self.session:
            return
        filename = filedialog.askopenfilename(title='Load UI layout', filetypes=[('RPV layout JSON','*.json')])
        if filename:
            try:
                layout, sha = load_layout(Path(filename))
                if sha and sha != self.session.sha256:
                    if not messagebox.askyesno('Different recording', 'Layout belongs to another RPV. Apply it anyway?'):
                        return
                self.layout = layout
                self.saved_layout_file = Path(filename)
                self.request_frame(self.timeline_ms)
            except Exception as exc:
                messagebox.showerror('Layout load failed', str(exc))

    def export_dialog(self):
        if (not self.session or not self.layout or not self.assets or
                (self.export_thread is not None and self.export_thread.is_alive())):
            return
        self.pause()
        start = simpledialog.askfloat('MP4 export', 'Start time (seconds):',
                                      initialvalue=round(self.timeline_ms / 1000, 2), minvalue=0,
                                      maxvalue=max(0, (self.session.duration_ms - 1) / 1000))
        if start is None:
            return
        remain = self.session.duration_ms / 1000 - start
        seconds = simpledialog.askfloat('MP4 export', 'Duration (seconds):',
                                        initialvalue=round(min(remain, 10), 2), minvalue=.1, maxvalue=remain)
        if seconds is None:
            return
        fps = simpledialog.askinteger('MP4 export', 'Output FPS (10, 15, 24, 25, 30, 60):',
                                      initialvalue=30, minvalue=10, maxvalue=60)
        if fps is None:
            return
        if fps not in (10, 15, 24, 25, 30, 60):
            messagebox.showerror('Unsupported FPS', 'Choose 10, 15, 24, 25, 30, or 60')
            return
        include_sfx = messagebox.askyesno('Optional audio',
                                         'Include original Ultima Online sound effects if sound assets are available?\n\nChoose No to export silent video.')
        name = filedialog.asksaveasfilename(title='Export MP4', defaultextension='.mp4',
                                            filetypes=[('MP4 video','*.mp4')])
        if not name:
            return
        export_layout = self.layout
        self.export_output = Path(name)
        self.cancel_btn.configure(state='normal')
        self.export_thread = threading.Thread(target=self._run_export,
                                              args=(export_layout, start, seconds, fps, self.export_output, include_sfx),
                                              daemon=True, name='rpv-export')
        self.export_thread.start()

    def _run_export(self, layout, start, seconds, fps, output, include_sfx=False):
        try:
            with NamedTemporaryFile(mode='w', encoding='utf8', prefix='rpv_layout_',
                                    suffix='.json', delete=False) as file:
                temporary_layout = Path(file.name)
            try:
                save_layout(temporary_layout, layout, self.session.sha256)
                exe = Path(__file__).with_name('rpv_player_export_v53.py')
                command = [sys.executable, str(exe), str(self.rpv), '--assets', str(self.assets),
                           '--output', str(output), '--layout', str(temporary_layout),
                           '--start', str(start), '--seconds', str(seconds), '--fps', str(fps)]
                if include_sfx:
                    command.append('--with-sfx')
                self.export_process = subprocess.Popen(command, stdout=subprocess.PIPE,
                                                        stderr=subprocess.STDOUT, text=True,
                                                        bufsize=1)
                output_lines = []
                for line in self.export_process.stdout:
                    line = line.strip()
                    output_lines.append(line)
                    if line.startswith('PROGRESS'):
                        _, completed, total = line.split()
                        self.events.put(('progress', f'Exporting {output.name}: {completed}/{total} frames'))
                code = self.export_process.wait()
                if code == 0:
                    self.events.put(('success', f'Exported {output}'))
                else:
                    self.events.put(('failure', 'Export failed or was cancelled:\n' + '\n'.join(output_lines[-8:])))
            finally:
                temporary_layout.unlink(missing_ok=True)
        except Exception as exc:
            self.events.put(('failure', str(exc)))

    def cancel_export(self):
        if self.export_process and self.export_process.poll() is None:
            self.export_process.terminate()
            self.status_var.set('Cancelling export…')

    def close(self):
        self._closed = True
        self.pause()
        self.cancel_export()
        if self.engine is not None:
            self.engine.close()
        if self._opening_engine is not None:
            self._opening_engine.close()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description='Interactive offline RPV player (isolated prototype v0.54)')
    parser.add_argument('--rpv', type=Path)
    parser.add_argument('--assets', type=Path)
    parser.add_argument('--layout', type=Path)
    args = parser.parse_args()
    root = tk.Tk()
    PlayerWindow(root, rpv=args.rpv, assets=args.assets, layout=args.layout)
    root.mainloop()


if __name__ == '__main__':
    main()
