package main

import (
	"bytes"
	"encoding/json"
	"io/fs"
	"os"
	"path/filepath"
	"testing"
)

func fixture(t *testing.T) string {
	t.Helper()
	r := t.TempDir()
	if e := filepath.WalkDir("fixture", func(p string, d fs.DirEntry, e error) error {
		if e != nil {
			return e
		}
		rel, _ := filepath.Rel("fixture", p)
		dst := filepath.Join(r, rel)
		if d.IsDir() {
			return os.MkdirAll(dst, 0700)
		}
		b, e := os.ReadFile(p)
		if e != nil {
			return e
		}
		return os.WriteFile(dst, b, 0600)
	}); e != nil {
		t.Fatal(e)
	}
	return r
}
func TestKnownRepair(t *testing.T) {
	for _, bad := range []bool{false, true} {
		r := fixture(t)
		settings := []byte(`{"version":"1.0.0","asset_dir":"example","last_folder":"example"}`)
		os.WriteFile(filepath.Join(r, "installed.json"), settings, 0600)
		if bad {
			os.WriteFile(filepath.Join(r, "renderer/cuo.dll"), []byte("bad"), 0600)
		}
		rel, _ := os.ReadFile("new-manifest.json")
		ren, _ := os.ReadFile("new-renderer.json")
		var m map[string]string
		json.Unmarshal(rel, &m)
		gate := filepath.Join(r, "renderer-manifest.json")
		before, _ := os.ReadFile(gate)
		e := repairKnownInstallation(r, m, rel, ren, func(_ string, s os.FileInfo) bool { return s.Mode()&os.ModeSymlink != 0 })
		after, _ := os.ReadFile(gate)
		if bad {
			if e == nil || !bytes.Equal(before, after) {
				t.Fatal("corruption not rejected")
			}
			continue
		}
		if e != nil || !bytes.Equal(ren, after) {
			t.Fatalf("repair failed %v", e)
		}
		s, _ := os.ReadFile(filepath.Join(r, "installed.json"))
		if !bytes.Equal(s, settings) {
			t.Fatal("settings changed")
		}
		if e = repairKnownInstallation(r, m, rel, ren, func(_ string, s os.FileInfo) bool { return s.Mode()&os.ModeSymlink != 0 }); e != nil {
			t.Fatal(e)
		}
	}
}
