package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"unsafe"
)

func message(s string, flags uintptr) uintptr {
	m, _ := syscall.UTF16PtrFromString(s)
	t, _ := syscall.UTF16PtrFromString("Offline RPV Player — Uninstall 1.0.0-beta.4")
	r, _, _ := syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(m)), uintptr(unsafe.Pointer(t)), flags)
	return r
}
func uninstall() error {
	dest, e := installRoot()
	if e != nil {
		return e
	}
	if e = safeRoot(dest); e != nil {
		return e
	}
	exe, e := os.Executable()
	if e != nil {
		return e
	}
	if len(os.Args) == 1 {
		if !strings.EqualFold(exe, filepath.Join(dest, "Uninstall.exe")) {
			return fmt.Errorf("Run Uninstall.exe from the installed 1.0.0-beta.4 folder")
		}
		if message("Remove Offline RPV Player 1.0.0-beta.4?\n\nRecorded videos, game assets, session data, older versions and modified or unknown files will be kept.", 0x24) != 6 {
			return nil
		}
		// Copy ourselves outside the installation so Windows allows removal of the original executable.
		f, e := os.CreateTemp("", "rpv-1.0.0-beta.4-uninstall-*.exe")
		if e != nil {
			return e
		}
		tmp := f.Name()
		in, e := os.Open(exe)
		if e != nil {
			f.Close()
			os.Remove(tmp)
			return e
		}
		_, e = io.Copy(f, in)
		in.Close()
		ce := f.Close()
		if e != nil || ce != nil {
			os.Remove(tmp)
			return fmt.Errorf("Cannot prepare uninstall helper")
		}
		c := hidden(tmp, "--cleanup", strconv.Itoa(os.Getpid()))
		if e = c.Start(); e != nil {
			os.Remove(tmp)
			return e
		}
		return nil
	}
	if len(os.Args) != 3 || os.Args[1] != "--cleanup" || !strings.HasPrefix(filepath.Base(exe), "rpv-1.0.0-beta.4-uninstall-") {
		return fmt.Errorf("Invalid uninstall invocation")
	}
	unlock, e := acquire()
	if e != nil {
		return e
	}
	defer unlock()
	// Wait for the original executable to be unlocked, not a guessed delay.
	pid, e := strconv.ParseUint(os.Args[2], 10, 32)
	if e != nil || pid == 0 {
		return fmt.Errorf("Invalid uninstall parent")
	}
	hParent, e := syscall.OpenProcess(0x00100000, false, uint32(pid))
	if e == nil {
		result, waitErr := syscall.WaitForSingleObject(hParent, 10000)
		syscall.CloseHandle(hParent)
		if waitErr != nil || result != 0 {
			return fmt.Errorf("Original uninstaller did not exit; retry")
		}
	} else if e != syscall.Errno(87) {
		return e
	}

	manifestPath, e := checkedPath(dest, "release-manifest.json", winReparse)
	if e != nil {
		return e
	}
	f, e := os.Open(manifestPath)
	if e != nil {
		return e
	}
	var m map[string]string
	e = json.NewDecoder(io.LimitReader(f, 8<<20)).Decode(&m)
	f.Close()
	if e != nil {
		return e
	}
	if e = validateManifest(m); e != nil {
		return e
	}
	if _, ok := m["Uninstall.exe"]; !ok {
		return fmt.Errorf("Not a 1.0.0-beta.4 installation manifest")
	}
	// Keep the original uninstaller available until payload removal and shell cleanup succeed.
	u := m["Uninstall.exe"]
	delete(m, "Uninstall.exe")
	preserved, e := removePayload(dest, m, winReparse)
	if e != nil {
		return fmt.Errorf("Removal incomplete; close running programs and retry: %w", e)
	}
	if e = shortcuts(dest, false, true); e != nil {
		return e
	}
	if registeredHere(dest) {
		if e = reg("delete", regKey, "/f"); e != nil {
			return e
		}
	}
	p, e := checkedPath(dest, "Uninstall.exe", winReparse)
	if e != nil {
		return e
	}
	h, e := fileDigest(p)
	if e == nil && h == u {
		if e = os.Remove(p); e != nil {
			return e
		}
	} else if !os.IsNotExist(e) {
		preserved = append(preserved, "Uninstall.exe")
	}
	if e = os.Remove(manifestPath); e != nil {
		return e
	}
	_ = os.Remove(dest)
	msg := "Offline RPV Player 1.0.0-beta.4 was removed. Your recordings, game assets and separate session data were kept."
	if _, e = os.Stat(dest); e == nil {
		msg += "\n\nUnrecognized or changed files remain at:\n" + dest
	}
	if len(preserved) > 0 {
		msg += fmt.Sprintf("\n%d changed payload files preserved.", len(preserved))
	}
	message(msg, 0x40)
	// The helper is in Windows TEMP; request best-effort self cleanup after exit.
	c := hidden(systemExe(`WindowsPowerShell\v1.0\powershell.exe`), "-NoProfile", "-NonInteractive", "-Command", `Start-Sleep -Seconds 2; Remove-Item -LiteralPath $env:RPV_HELPER -Force -ErrorAction SilentlyContinue`)
	c.Env = append(os.Environ(), "RPV_HELPER="+exe)
	_ = c.Start()
	return nil
}
func main() {
	if e := uninstall(); e != nil {
		message(e.Error(), 0x10)
		os.Exit(1)
	}
}
