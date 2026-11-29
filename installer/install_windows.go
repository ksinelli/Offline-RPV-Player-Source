package main

import (
	"encoding/binary"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"unsafe"
)

const versionSlot = "1.0.0-beta.4"
const appTitle = "Offline RPV Player (1.0.0-beta.4)"
const regKey = `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\OfflineRPVPlayer-1.0.0-beta.4`

func installRoot() (string, error) {
	local := os.Getenv("LOCALAPPDATA")
	if local == "" || !filepath.IsAbs(local) {
		return "", fmt.Errorf("LOCALAPPDATA unavailable")
	}
	return filepath.Join(local, "Offline RPV Player", versionSlot), nil
}
func winReparse(p string, st os.FileInfo) bool {
	u, e := syscall.UTF16PtrFromString(p)
	if e != nil {
		return true
	}
	a, e := syscall.GetFileAttributes(u)
	return e != nil || a&0x400 != 0 || st.Mode()&os.ModeSymlink != 0
}
func safeRoot(dest string) error {
	_, e := checkedPath(filepath.Dir(dest), filepath.Base(dest), winReparse)
	return e
}
func systemExe(name string) string { return filepath.Join(os.Getenv("SystemRoot"), "System32", name) }
func hidden(exe string, args ...string) *exec.Cmd {
	c := exec.Command(exe, args...)
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	return c
}
func reg(args ...string) error {
	out, e := hidden(systemExe("reg.exe"), args...).CombinedOutput()
	if e != nil {
		return fmt.Errorf("Windows registration: %v: %s", e, out)
	}
	return nil
}
func registeredHere(dest string) bool {
	key, _ := syscall.UTF16PtrFromString(strings.TrimPrefix(regKey, `HKCU\`))
	var h syscall.Handle
	if syscall.RegOpenKeyEx(syscall.HKEY_CURRENT_USER, key, 0, syscall.KEY_QUERY_VALUE, &h) != nil {
		return false
	}
	defer syscall.RegCloseKey(h)
	name, _ := syscall.UTF16PtrFromString("InstallLocation")
	var size, typ uint32
	if syscall.RegQueryValueEx(h, name, nil, &typ, nil, &size) != nil || typ != syscall.REG_SZ || size < 2 || size > 65536 || size%2 != 0 {
		return false
	}
	buf := make([]byte, size)
	if syscall.RegQueryValueEx(h, name, nil, &typ, &buf[0], &size) != nil || typ != syscall.REG_SZ || size%2 != 0 {
		return false
	}
	chars := make([]uint16, size/2)
	for i := range chars {
		chars[i] = binary.LittleEndian.Uint16(buf[i*2:])
	}
	return strings.EqualFold(syscall.UTF16ToString(chars), dest)
}
func register(dest string) error {
	// Do not overwrite a registration pointing elsewhere.
	if hidden(systemExe("reg.exe"), "query", regKey).Run() == nil && !registeredHere(dest) {
		return fmt.Errorf("A different installation is already registered")
	}
	vals := [][2]string{{"InstallLocation", dest}, {"DisplayName", appTitle}, {"DisplayVersion", "1.0.0-beta.4"}, {"Publisher", "Offline RPV Player"}, {"DisplayIcon", filepath.Join(dest, "Offline_RPV_Player.exe")}, {"UninstallString", `"` + filepath.Join(dest, "Uninstall.exe") + `"`}}
	for _, v := range vals {
		if e := reg("add", regKey, "/v", v[0], "/t", "REG_SZ", "/d", v[1], "/f"); e != nil {
			return e
		}
	}
	for _, n := range []string{"NoModify", "NoRepair"} {
		if e := reg("add", regKey, "/v", n, "/t", "REG_DWORD", "/d", "1", "/f"); e != nil {
			return e
		}
	}
	return nil
}

// Uses Windows' built-in WScript.Shell via inbox PowerShell, not an SDK.
// Paths are passed as environment values, never interpolated into the script.
const shortcutScript = `$ErrorActionPreference='Stop'; $w=New-Object -ComObject WScript.Shell; $target=Join-Path $env:RPV_INSTALL 'Offline_RPV_Player.exe'; $paths=@((Join-Path ([Environment]::GetFolderPath('Programs')) 'Offline RPV Player (1.0.0-beta.4).lnk')); if($env:RPV_DESKTOP -eq '1' -or $env:RPV_REMOVE -eq '1'){$paths+=Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Offline RPV Player (1.0.0-beta.4).lnk'}; foreach($p in $paths){if(Test-Path -LiteralPath $p){$s=$w.CreateShortcut($p); if($s.TargetPath -ine $target){if($env:RPV_REMOVE -eq '1'){continue};throw 'Shortcut already exists for a different target'};if($env:RPV_REMOVE -eq '1'){Remove-Item -LiteralPath $p;continue}}elseif($env:RPV_REMOVE -eq '1'){continue};$s=$w.CreateShortcut($p);$s.TargetPath=$target;$s.WorkingDirectory=$env:RPV_INSTALL;$s.Description='Offline RPV Player';$s.Save()}`

func shortcuts(dest string, desktop, remove bool) error {
	c := hidden(systemExe(`WindowsPowerShell\v1.0\powershell.exe`), "-NoProfile", "-NonInteractive", "-Command", shortcutScript)
	d, r := "0", "0"
	if desktop {
		d = "1"
	}
	if remove {
		r = "1"
	}
	c.Env = append(os.Environ(), "RPV_INSTALL="+dest, "RPV_DESKTOP="+d, "RPV_REMOVE="+r)
	out, e := c.CombinedOutput()
	if e != nil {
		return fmt.Errorf("Shortcut operation failed: %v: %s", e, out)
	}
	return nil
}

// A named mutex is held for the lifetime of the player launcher or removal.
func acquire() (func(), error) {
	n, _ := syscall.UTF16PtrFromString(`Local\OfflineRPVPlayer-1.0.0-beta.4-active`)
	h, _, e := syscall.NewLazyDLL("kernel32.dll").NewProc("CreateMutexW").Call(0, 0, uintptr(unsafe.Pointer(n)))
	if h == 0 {
		return nil, e
	}
	if e == syscall.Errno(183) {
		syscall.CloseHandle(syscall.Handle(h))
		return nil, fmt.Errorf("Close the 1.0.0-beta.4 player and any export before continuing")
	}
	return func() { syscall.CloseHandle(syscall.Handle(h)) }, nil
}
