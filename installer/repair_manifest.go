package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
)

const oldRendererManifest = "2b7863f0b304c7c3939c7c4abdeea79da3dd554ce6bb4924f419ef49e67e6436"
const oldReleaseManifest = "b1d377d5971a6e5f53b586e5e300f51d3d45f4ff45760929970c201d2f45a03e"

func digestBytes(b []byte) string { h := sha256.Sum256(b); return hex.EncodeToString(h[:]) }
func replaceKnown(path string, b []byte) error {
	f, e := os.CreateTemp(filepath.Dir(path), "rpv-repair-*")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	if _, e = f.Write(b); e != nil {
		f.Close()
		return e
	}
	if e = f.Sync(); e != nil {
		f.Close()
		return e
	}
	if e = f.Close(); e != nil {
		return e
	}
	return os.Rename(f.Name(), path)
}
func repairKnownInstallation(root string, m map[string]string, release, renderer []byte, reparse func(string, os.FileInfo) bool) error {
	if e := validateManifest(m); e != nil {
		return e
	}
	if digestBytes(renderer) != m["renderer-manifest.json"] {
		return fmt.Errorf("Setup renderer manifest invalid")
	}
	var decoded map[string]string
	if e := json.Unmarshal(release, &decoded); e != nil || len(decoded) != len(m) {
		return fmt.Errorf("Setup package manifest invalid")
	}
	for n, h := range m {
		if decoded[n] != h {
			return fmt.Errorf("Setup package manifest invalid")
		}
	}
	// Settings are intentionally mutable. Check regular file and JSON shape, but preserve bytes.
	releasePath, e := checkedPath(root, "release-manifest.json", reparse)
	if e != nil {
		return e
	}
	h, e := fileDigest(releasePath)
	if e != nil || (h != oldReleaseManifest && h != digestBytes(release)) {
		return fmt.Errorf("Unrecognized installation manifest; no files changed")
	}
	for n, want := range m {
		p, e := checkedPath(root, n, reparse)
		if e != nil {
			return e
		}
		st, e := os.Lstat(p)
		if e != nil || !st.Mode().IsRegular() {
			return fmt.Errorf("Missing or unsafe file: %s", n)
		}
		if n == "installed.json" {
			if st.Size() > 1<<20 {
				return fmt.Errorf("Invalid settings file")
			}
			b, e := os.ReadFile(p)
			var cfg map[string]interface{}
			if e != nil || json.Unmarshal(b, &cfg) != nil || cfg == nil || cfg["version"] != "1.0.0" {
				return fmt.Errorf("Invalid settings file; no changes made")
			}
			continue
		}
		got, e := fileDigest(p)
		if e != nil || (got != want && !(n == "renderer-manifest.json" && got == oldRendererManifest)) {
			return fmt.Errorf("Unexpected changed file: %s; no files changed", n)
		}
	}
	p, e := checkedPath(root, "renderer-manifest.json", reparse)
	if e != nil {
		return e
	}
	current, e := fileDigest(p)
	if e != nil {
		return e
	}
	if current != m["renderer-manifest.json"] {
		if e = replaceKnown(p, renderer); e != nil {
			return e
		}
	}
	if h != digestBytes(release) {
		if e = replaceKnown(releasePath, release); e != nil {
			return e
		}
	}
	return nil
}
