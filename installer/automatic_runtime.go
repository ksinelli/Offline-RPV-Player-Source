package main

import (
	"archive/zip"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
)

// Resume only a verified installation; repair the one known release metadata mismatch.
func verifyExisting(root string) error {
	if err := safeRoot(root); err != nil {
		return err
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	z, err := zip.OpenReader(exe)
	if err != nil {
		return err
	}
	defer z.Close()
	get := func(name string) ([]byte, error) {
		for _, f := range z.File {
			if f.Name == name {
				r, e := f.Open()
				if e != nil {
					return nil, e
				}
				defer r.Close()
				return io.ReadAll(io.LimitReader(r, 8<<20))
			}
		}
		return nil, fmt.Errorf("Missing setup entry: %s", name)
	}
	mbytes, err := get("release-manifest.json")
	if err != nil {
		return err
	}
	var m map[string]string
	if err = json.Unmarshal(mbytes, &m); err != nil {
		return err
	}
	if err = validateManifest(m); err != nil {
		return err
	}
	fixed, err := get("renderer-manifest.json")
	if err != nil {
		return err
	}
	return repairKnownInstallation(root, m, mbytes, fixed, winReparse)
}

type pythonCommand struct {
	exe    string
	prefix []string
}

func (p pythonCommand) command(root string, args ...string) *exec.Cmd {
	c := hidden(p.exe, append(append([]string{}, p.prefix...), args...)...)
	c.Dir = root
	for _, v := range os.Environ() {
		k := strings.ToUpper(strings.SplitN(v, "=", 2)[0])
		if k != "PYLAUNCHER_ALLOW_INSTALL" && k != "PYLAUNCHER_ALWAYS_INSTALL" && k != "PYTHON_MANAGER_AUTOMATIC_INSTALL" {
			c.Env = append(c.Env, v)
		}
	}
	c.Env = append(c.Env, "PYLAUNCHER_ALLOW_INSTALL=", "PYLAUNCHER_ALWAYS_INSTALL=", "PYTHON_MANAGER_AUTOMATIC_INSTALL=false")
	return c
}
func probePython(p pythonCommand, root string) bool {
	out, err := p.command(root, "-I", filepath.Join(root, "provision_runtime.py"), "--probe").Output()
	switch strings.TrimSpace(string(out)) {
	case "runtime-requirements-3.13.txt", "runtime-requirements-3.14.txt", "runtime-requirements-3.15.txt":
		return err == nil
	}
	return false
}
func discoverPython(root, venv string) (pythonCommand, error) {
	p := pythonCommand{venv, nil}
	if probePython(p, root) {
		return p, nil
	}
	if py, e := exec.LookPath("py.exe"); e == nil {
		list, e := (pythonCommand{py, nil}).command(root, "-0p").Output()
		if e == nil {
			for _, v := range []string{"3.15", "3.14", "3.13"} {
				if strings.Contains(string(list), v) {
					p = pythonCommand{py, []string{"-" + v}}
					if probePython(p, root) {
						return p, nil
					}
				}
			}
		}
	}
	if out, e := hidden(systemExe("where.exe"), "python.exe").Output(); e == nil {
		for _, path := range strings.Split(string(out), "\n") {
			path = strings.TrimSpace(path)
			if filepath.IsAbs(path) && !strings.Contains(strings.ToLower(path), `\windowsapps\`) {
				p = pythonCommand{path, nil}
				if probePython(p, root) {
					return p, nil
				}
			}
		}
	}
	return pythonCommand{}, fmt.Errorf("No compatible standard x64 Python 3.13, 3.14 or 3.15 was found. Install one supported version with Tcl/Tk and pip from python.org, then run this setup again.")
}
func runtimeReady(root, venv string) bool {
	p := pythonCommand{venv, nil}
	if !probePython(p, root) {
		return false
	}
	if p.command(root, "-I", "-c", "import tkinter,numpy,PIL; assert numpy.__version__=='2.5.5' and PIL.__version__=='13.0.0'").Run() != nil {
		return false
	}
	b, e := os.ReadFile(filepath.Join(root, "native-dependencies.json"))
	if e != nil {
		return false
	}
	var m map[string]struct {
		SHA string `json:"sha256"`
	}
	if json.Unmarshal(b, &m) != nil || len(m) != 3 {
		return false
	}
	for _, n := range []string{"FAudio.dll", "FNA3D.dll", "SDL3.dll"} {
		p, e := checkedPath(root, "renderer/"+n, winReparse)
		if e != nil {
			return false
		}
		h, e := fileDigest(p)
		if e != nil || h != m[n].SHA {
			return false
		}
	}
	return true
}
func prepareAndLaunch(root string) error {
	local := os.Getenv("LOCALAPPDATA")
	data := filepath.Join(local, "Offline RPV Player", "release-1.0.0-data")
	venv := filepath.Join(data, "runtime", "Scripts", "python.exe")
	unlock, e := acquire()
	if e != nil {
		return e
	}
	defer func() { unlock() }()
	if !runtimeReady(root, venv) {
		if dialog("One-time setup: prepare Offline RPV Player using your existing compatible Python installation. This downloads pinned packages and native libraries from PyPI and ClassicUO GitHub. Your global Python packages and other player versions will not change. Continue?", 0x24) != 6 {
			return nil
		}
		p, e := discoverPython(root, venv)
		if e != nil {
			return e
		}
		if e = os.MkdirAll(data, 0700); e != nil {
			return e
		}
		log, e := os.OpenFile(filepath.Join(data, "setup-runtime.log"), os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0600)
		if e != nil {
			return e
		}
		defer log.Close()
		var output io.Writer = log
		k := syscall.NewLazyDLL("kernel32.dll")
		r, _, _ := k.NewProc("AllocConsole").Call()
		if r != 0 {
			defer k.NewProc("FreeConsole").Call()
			if f, err := os.OpenFile("CONOUT$", os.O_WRONLY, 0); err == nil {
				defer f.Close()
				output = io.MultiWriter(f, log)
			}
		}
		fmt.Fprintln(output, "Preparing Offline RPV Player. This is a one-time setup.\nDownloading and checking dependencies; no manual commands are needed.")
		c := p.command(root, "-I", filepath.Join(root, "provision_runtime.py"))
		c.Stdout = output
		c.Stderr = output
		if e = c.Run(); e != nil {
			return fmt.Errorf("Runtime preparation failed: %v\nDetails: %s", e, log.Name())
		}
		if !runtimeReady(root, venv) {
			return fmt.Errorf("Runtime verification failed. Details: %s", log.Name())
		}
		fmt.Fprintln(output, "Runtime ready. Starting player...")
	}
	unlock()
	unlock = func() {}
	c := exec.Command(filepath.Join(root, "Offline_RPV_Player.exe"))
	c.Dir = root
	return c.Start()
}
