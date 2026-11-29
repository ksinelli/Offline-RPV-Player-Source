package main

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

func valid(n string) bool {
	if n == "" || strings.ContainsAny(n, "\\:\x00") || strings.HasPrefix(n, "/") {
		return false
	}
	for _, p := range strings.Split(n, "/") {
		if p == "" || p == "." || p == ".." || strings.TrimRight(p, " .") != p || strings.ContainsAny(p, "<>\"|?*") {
			return false
		}
		base := strings.ToUpper(strings.Split(p, ".")[0])
		if base == "CON" || base == "PRN" || base == "AUX" || base == "NUL" || strings.HasPrefix(base, "COM") && len(base) == 4 && base[3] >= '0' && base[3] <= '9' || strings.HasPrefix(base, "LPT") && len(base) == 4 && base[3] >= '0' && base[3] <= '9' {
			return false
		}
	}
	return true
}

// Never follow a link or a Windows reparse point below the trusted base.
func checkedPath(root, name string, reparse func(string, os.FileInfo) bool) (string, error) {
	if !valid(name) {
		return "", fmt.Errorf("unsafe path: %s", name)
	}
	p := root
	for _, part := range append([]string{""}, strings.Split(name, "/")...) {
		if part != "" {
			p = filepath.Join(p, part)
		}
		st, e := os.Lstat(p)
		if os.IsNotExist(e) {
			continue
		}
		if e != nil {
			return "", e
		}
		if reparse(p, st) {
			return "", fmt.Errorf("linked path: %s", p)
		}
	}
	return p, nil
}
func fileDigest(p string) (string, error) {
	f, e := os.Open(p)
	if e != nil {
		return "", e
	}
	defer f.Close()
	h := sha256.New()
	_, e = io.Copy(h, f)
	return hex.EncodeToString(h.Sum(nil)), e
}
func validateManifest(m map[string]string) error {
	if len(m) == 0 || len(m) > 50000 {
		return fmt.Errorf("invalid manifest size")
	}
	seen := map[string]bool{}
	for n, h := range m {
		k := strings.ToLower(n)
		b, e := hex.DecodeString(h)
		if !valid(n) || seen[k] || e != nil || len(b) != 32 || h != strings.ToLower(h) || k == "release-manifest.json" {
			return fmt.Errorf("invalid manifest entry: %s", n)
		}
		seen[k] = true
	}
	return nil
}

// Retain unknown and modified files; only remove original payload files.
func removePayload(root string, m map[string]string, reparse func(string, os.FileInfo) bool) (preserved []string, err error) {
	if err = validateManifest(m); err != nil {
		return
	}
	names := make([]string, 0, len(m))
	dirs := map[string]bool{}
	for n := range m {
		names = append(names, n)
	}
	sort.Strings(names)
	// Check all paths before removing anything, including junctions.
	for _, n := range names {
		if _, err = checkedPath(root, n, reparse); err != nil {
			return
		}
	}
	for _, n := range names {
		p, e := checkedPath(root, n, reparse)
		if e != nil {
			return preserved, e
		}
		for d := filepath.Dir(p); d != root; d = filepath.Dir(d) {
			dirs[d] = true
		}
		st, e := os.Lstat(p)
		if os.IsNotExist(e) {
			continue
		}
		if e != nil {
			return preserved, e
		}
		if !st.Mode().IsRegular() {
			preserved = append(preserved, n)
			continue
		}
		h, e := fileDigest(p)
		if e != nil {
			return preserved, e
		}
		if h != m[n] {
			preserved = append(preserved, n)
			continue
		}
		if e = os.Remove(p); e != nil {
			return preserved, e
		}
	}
	ds := make([]string, 0, len(dirs))
	for d := range dirs {
		ds = append(ds, d)
	}
	sort.Slice(ds, func(i, j int) bool { return len(ds[i]) > len(ds[j]) })
	for _, d := range ds {
		_ = os.Remove(d)
	} // Empty directories only.
	return preserved, nil
}
