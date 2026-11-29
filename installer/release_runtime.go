package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

func alert(s string) {
	m, _ := syscall.UTF16PtrFromString(s)
	t, _ := syscall.UTF16PtrFromString("Offline RPV Player")
	syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(m)), uintptr(unsafe.Pointer(t)), 0x10)
}
func run() error {
	exe, e := os.Executable()
	if e != nil {
		return e
	}
	root := filepath.Dir(exe)
	unlock, e := acquire()
	if e != nil {
		return e
	}
	defer unlock()
	src := filepath.Join(root, "replay")
	local := os.Getenv("LOCALAPPDATA")
	if local == "" {
		return fmt.Errorf("LOCALAPPDATA unavailable")
	}
	data := filepath.Join(local, "Offline RPV Player", "release-1.0.0-beta.4-data")
	if e = os.MkdirAll(data, 0700); e != nil {
		return e
	}
	log, e := os.OpenFile(filepath.Join(data, "launcher.log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0600)
	if e != nil {
		return e
	}
	defer log.Close()
	for _, p := range []string{"renderer/FAudio.dll", "renderer/FNA3D.dll", "renderer/SDL3.dll", "renderer/cuo.dll", "ffmpeg/ffmpeg.exe", "app/player.py", "replay/native_trial_v168.py"} {
		if st, e := os.Stat(filepath.Join(root, filepath.FromSlash(p))); e != nil || st.IsDir() {
			return fmt.Errorf("Incomplete installation: %s. Run Prepare_Runtime.cmd from the installation folder", p)
		}
	}
	python := filepath.Join(data, "runtime", "Scripts", "python.exe")
	if st, err := os.Stat(python); err != nil || st.IsDir() {
		return fmt.Errorf("Run Prepare_Runtime.cmd in %s first", root)
	}
	cmd := exec.Command(python, "-I", filepath.Join(src, "native_trial_v168.py"), root, filepath.Join(src, "native_source_patch_v167.py"), filepath.Join(src, "OfflineNativePacketsV164.cs"), filepath.Join(src, "native_packet_tape_v164.py"))
	cmd.Dir = root
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	cmd.Stdout = log
	cmd.Stderr = log
	if e = cmd.Run(); e != nil {
		return fmt.Errorf("Player failed: %v\nLog: %s", e, log.Name())
	}
	return nil
}
func main() {
	if e := run(); e != nil {
		alert(e.Error())
		os.Exit(1)
	}
}
