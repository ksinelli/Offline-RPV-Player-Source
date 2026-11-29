package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func link(p string, st os.FileInfo) bool { return st.Mode()&os.ModeSymlink != 0 }
func put(t *testing.T, root, name, content string) string {
	t.Helper()
	p := filepath.Join(root, filepath.FromSlash(name))
	if e := os.MkdirAll(filepath.Dir(p), 0700); e != nil {
		t.Fatal(e)
	}
	if e := os.WriteFile(p, []byte(content), 0600); e != nil {
		t.Fatal(e)
	}
	h, e := fileDigest(p)
	if e != nil {
		t.Fatal(e)
	}
	return h
}
func TestRemoveOnlyOriginalPayload(t *testing.T) {
	r := t.TempDir()
	m := map[string]string{"app/a.py": put(t, r, "app/a.py", "a"), "installed.json": put(t, r, "installed.json", "original"), "renderer/cuo.dll": put(t, r, "renderer/cuo.dll", "dll")}
	put(t, r, "installed.json", "changed")
	put(t, r, "app/my.rpv", "recording")
	put(t, r, "movie.mp4", "video")
	p, e := removePayload(r, m, link)
	if e != nil || len(p) != 1 || p[0] != "installed.json" {
		t.Fatal(p, e)
	}
	for _, n := range []string{"installed.json", "app/my.rpv", "movie.mp4"} {
		if _, e = os.Stat(filepath.Join(r, n)); e != nil {
			t.Fatal(n, e)
		}
	}
	for _, n := range []string{"app/a.py", "renderer"} {
		if _, e = os.Stat(filepath.Join(r, n)); !os.IsNotExist(e) {
			t.Fatal(n, e)
		}
	}
}
func TestRejectTraversalBeforeDeletion(t *testing.T) {
	r := t.TempDir()
	h := put(t, r, "keep", "a")
	for _, n := range []string{"../outside", "a/../../outside", "/absolute", "C:stream", "a\\b", "a/NUL.txt", "a/COM1", "a/.", "a/space. ", "a//b", "release-manifest.json"} {
		m := map[string]string{"keep": h, n: h}
		if _, e := removePayload(r, m, link); e == nil {
			t.Fatal(n)
		}
		if _, e := os.Stat(filepath.Join(r, "keep")); e != nil {
			t.Fatal(e)
		}
	}
}
func TestRejectLinkedDirectoryBeforeDeletion(t *testing.T) {
	r := t.TempDir()
	outside := t.TempDir()
	h := put(t, outside, "data", "secret")
	local := put(t, r, "a", "a")
	if e := os.Symlink(outside, filepath.Join(r, "link")); e != nil {
		t.Skip(e)
	}
	if _, e := removePayload(r, map[string]string{"a": local, "link/data": h}, link); e == nil {
		t.Fatal("accepted link")
	}
	for _, p := range []string{filepath.Join(r, "a"), filepath.Join(outside, "data")} {
		if _, e := os.Stat(p); e != nil {
			t.Fatal(e)
		}
	}
}
func TestRejectLinkedFile(t *testing.T) {
	r := t.TempDir()
	outside := t.TempDir()
	h := put(t, outside, "data", "secret")
	if e := os.Symlink(filepath.Join(outside, "data"), filepath.Join(r, "link")); e != nil {
		t.Skip(e)
	}
	if _, e := removePayload(r, map[string]string{"link": h}, link); e == nil {
		t.Fatal("accepted link")
	}
}
func TestRejectCaseCollisionAndBadDigest(t *testing.T) {
	h := strings.Repeat("a", 64)
	for _, m := range []map[string]string{{"A": h, "a": h}, {"a": "no"}, {"a": strings.Repeat("A", 64)}, nil} {
		if validateManifest(m) == nil {
			t.Fatal(m)
		}
	}
}
func TestRetryMissingPayload(t *testing.T) {
	r := t.TempDir()
	m := map[string]string{"a": put(t, r, "a", "a"), "missing": strings.Repeat("a", 64)}
	if _, e := removePayload(r, m, link); e != nil {
		t.Fatal(e)
	}
	if _, e := removePayload(r, m, link); e != nil {
		t.Fatal(e)
	}
}
func TestSiblingUnaffected(t *testing.T) {
	base := t.TempDir()
	r := filepath.Join(base, "v212")
	other := filepath.Join(base, "v211")
	put(t, other, "app/file", "old")
	put(t, base, "release-v212-data/movie.mp4", "video")
	m := map[string]string{"app/file": put(t, r, "app/file", "new")}
	if _, e := removePayload(r, m, link); e != nil {
		t.Fatal(e)
	}
	for _, n := range []string{"v211/app/file", "release-v212-data/movie.mp4"} {
		if _, e := os.Stat(filepath.Join(base, n)); e != nil {
			t.Fatal(e)
		}
	}
}
