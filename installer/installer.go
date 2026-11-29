package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"unsafe"
)

func dialog(s string, flags uintptr) uintptr {
	m, _ := syscall.UTF16PtrFromString(s)
	t, _ := syscall.UTF16PtrFromString("Offline RPV Player — 1.0.0")
	v, _, _ := syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(m)), uintptr(unsafe.Pointer(t)), flags)
	return v
}
func install() error {
	dest, e := installRoot()
	if e != nil {
		return e
	}
	base := filepath.Dir(dest)
	if e := safeRoot(dest); e != nil {
		return e
	}
	unlock, e := acquire()
	if e != nil {
		return e
	}
	defer func() { unlock() }()
	// Existing version may be resumed without replacing any installed file.
	for _, candidate := range []string{dest, filepath.Join(os.Getenv("LOCALAPPDATA"), "Offline RPV Player 1.0.0")} {
		if _, err := os.Lstat(candidate); err == nil {
			if err = verifyExisting(candidate); err != nil {
				return err
			}
			unlock()
			unlock = func() {}
			return prepareAndLaunch(candidate)
		} else if !os.IsNotExist(err) {
			return err
		}
	}
	if dialog("Install Offline RPV Player 1.0.0 to:\n"+dest+"\n\nExisting player versions will not be changed. Game assets are not included. Use an existing standard 64-bit Python 3.13, 3.14 or 3.15 with Tcl/Tk and pip. Install Python only if none is compatible. Microsoft .NET 10 x64 Runtime is also required. Setup prepares the required pinned runtime packages automatically with your permission, then launches the player.", 0x21) != 1 {
		return nil
	}
	exe, e := os.Executable()
	if e != nil {
		return e
	}
	r, e := zip.OpenReader(exe)
	if e != nil {
		return e
	}
	defer r.Close()
	if len(r.File) > 50000 {
		return fmt.Errorf("Too many installer entries")
	}
	seen := map[string]bool{}
	var manifest map[string]string
	var total uint64
	for _, f := range r.File {
		n := f.Name
		k := strings.ToLower(n)
		if !valid(n) || seen[k] || !f.Mode().IsRegular() {
			return fmt.Errorf("Invalid installer entry: %s", n)
		}
		seen[k] = true
		if f.UncompressedSize64 > 1<<31 || total > 8<<30-f.UncompressedSize64 {
			return fmt.Errorf("Installer size limit exceeded")
		}
		total += f.UncompressedSize64
		if n == "release-manifest.json" {
			s, e := f.Open()
			if e != nil {
				return e
			}
			b, e := io.ReadAll(io.LimitReader(s, 8<<20))
			s.Close()
			if e != nil {
				return e
			}
			if e = json.Unmarshal(b, &manifest); e != nil {
				return e
			}
		}
	}
	if e = validateManifest(manifest); e != nil {
		return e
	}
	if len(manifest) != len(r.File)-1 {
		return fmt.Errorf("Manifest entry count mismatch")
	}
	if e = os.MkdirAll(base, 0700); e != nil {
		return e
	}
	stage, e := os.MkdirTemp(base, "rc-1.0.0-install-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(stage)
	for _, f := range r.File {
		n := f.Name
		if n != "release-manifest.json" {
			if _, ok := manifest[n]; !ok {
				return fmt.Errorf("Unlisted file: %s", n)
			}
		}
		target := filepath.Join(stage, filepath.FromSlash(n))
		if e = os.MkdirAll(filepath.Dir(target), 0700); e != nil {
			return e
		}
		s, e := f.Open()
		if e != nil {
			return e
		}
		out, e := os.OpenFile(target, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if e != nil {
			s.Close()
			return e
		}
		h := sha256.New()
		count, cp := io.Copy(io.MultiWriter(out, h), io.LimitReader(s, int64(f.UncompressedSize64)+1))
		s.Close()
		cl := out.Close()
		if cp != nil || cl != nil || uint64(count) != f.UncompressedSize64 {
			return fmt.Errorf("Extraction failed: %s", n)
		}
		if n != "release-manifest.json" && hex.EncodeToString(h.Sum(nil)) != manifest[n] {
			return fmt.Errorf("Checksum mismatch: %s", n)
		}
	}
	for _, p := range []string{"Offline_RPV_Player.exe", "Uninstall.exe", "installed.json", "renderer/cuo.dll", "Prepare_Runtime.cmd", "ffmpeg/ffmpeg.exe", "app/player.py"} {
		if !seen[strings.ToLower(p)] {
			return fmt.Errorf("Missing required file: %s", p)
		}
	}
	if _, e = os.Stat(dest); !os.IsNotExist(e) {
		return fmt.Errorf("Destination appeared during install")
	}
	if e = os.Rename(stage, dest); e != nil {
		return e
	}
	desktop := dialog("Create a desktop shortcut as well as the Start menu shortcut?", 0x24) == 6
	if e = register(dest); e != nil {
		return fmt.Errorf("Files installed at %s, but registration failed: %w. Run Uninstall.exe in that folder to remove the installation.", dest, e)
	}
	if e = shortcuts(dest, desktop, false); e != nil {
		return fmt.Errorf("Player installed and registered, but shortcuts failed: %w", e)
	}
	unlock()
	unlock = func() {}
	return prepareAndLaunch(dest)
}
func main() {
	if e := install(); e != nil {
		dialog(e.Error(), 0x10)
		os.Exit(1)
	}
}
