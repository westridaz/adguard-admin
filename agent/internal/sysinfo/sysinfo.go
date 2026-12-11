// Package sysinfo reads host facts from /proc and statfs.
package sysinfo

import (
	"bufio"
	"encoding/hex"
	"net"
	"os"
	"runtime"
	"strconv"
	"strings"
	"syscall"
)

// Load returns the 1/5/15 minute load averages.
func Load() []float64 {
	raw, err := os.ReadFile("/proc/loadavg")
	if err != nil {
		return nil
	}
	f := strings.Fields(string(raw))
	if len(f) < 3 {
		return nil
	}
	out := make([]float64, 0, 3)
	for _, s := range f[:3] {
		v, _ := strconv.ParseFloat(s, 64)
		out = append(out, v)
	}
	return out
}

// Mem returns total and available memory in bytes.
func Mem() (total, available uint64) {
	fh, err := os.Open("/proc/meminfo")
	if err != nil {
		return 0, 0
	}
	defer fh.Close()
	sc := bufio.NewScanner(fh)
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) < 2 {
			continue
		}
		kb, _ := strconv.ParseUint(f[1], 10, 64)
		switch f[0] {
		case "MemTotal:":
			total = kb * 1024
		case "MemAvailable:":
			available = kb * 1024
		}
	}
	return total, available
}

// Disk is one filesystem's size.
type Disk struct {
	Path       string `json:"path"`
	TotalBytes uint64 `json:"total_bytes"`
	FreeBytes  uint64 `json:"free_bytes"`
}

// DiskUsage reports a path's filesystem size, or ok=false when it cannot.
func DiskUsage(path string) (Disk, bool) {
	var st syscall.Statfs_t
	if err := syscall.Statfs(path, &st); err != nil {
		return Disk{}, false
	}
	bs := uint64(st.Bsize)
	return Disk{Path: path, TotalBytes: st.Blocks * bs, FreeBytes: st.Bavail * bs}, true
}

// Uptime returns seconds since boot.
func Uptime() int64 {
	raw, err := os.ReadFile("/proc/uptime")
	if err != nil {
		return 0
	}
	f := strings.Fields(string(raw))
	if len(f) == 0 {
		return 0
	}
	v, _ := strconv.ParseFloat(f[0], 64)
	return int64(v)
}

// Kernel returns the kernel release string.
func Kernel() string {
	raw, err := os.ReadFile("/proc/sys/kernel/osrelease")
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(raw))
}

// Hostname returns the host name or "unknown".
func Hostname() string {
	h, err := os.Hostname()
	if err != nil || h == "" {
		return "unknown"
	}
	return h
}

// OS and Arch are the Go runtime's view, which matches the download names.
func OS() string   { return runtime.GOOS }
func Arch() string { return runtime.GOARCH }

// HasSystemd reports whether this host is booted with systemd.
func HasSystemd() bool {
	st, err := os.Stat("/run/systemd/system")
	return err == nil && st.IsDir()
}

// IPv6Addrs lists the host's stable global IPv6 addresses on interfaces that
// are up, so the control plane knows where this host can be reached over IPv6
// (an IPVS director needs a fixed address for each real server). Privacy
// (temporary), deprecated and tentative addresses are left out: they change or
// are about to go away. The kernel's own table gives the flags; without it the
// interface addresses are used as they are.
func IPv6Addrs() []string {
	if raw, err := os.ReadFile("/proc/net/if_inet6"); err == nil {
		return parseIfInet6(string(raw))
	}
	return netIPv6Addrs()
}

// Flags from include/uapi/linux/if_addr.h.
const (
	ifaTemporary  = 0x01
	ifaDADFailed  = 0x08
	ifaDeprecated = 0x20
	ifaTentative  = 0x40
)

// parseIfInet6 reads /proc/net/if_inet6, one address per line:
//
//	20010db8000000000000000000000011 02 40 00 80 eth0
//
// (address, ifindex, prefix length, scope, flags, interface).
func parseIfInet6(text string) []string {
	var out []string
	for _, line := range strings.Split(text, "\n") {
		f := strings.Fields(line)
		if len(f) != 6 || len(f[0]) != 32 || f[5] == "lo" {
			continue
		}
		flags, err := strconv.ParseUint(f[4], 16, 32)
		if err != nil || flags&(ifaTemporary|ifaDADFailed|ifaDeprecated|ifaTentative) != 0 {
			continue
		}
		raw, err := hex.DecodeString(f[0])
		if err != nil {
			continue
		}
		ip := net.IP(raw)
		if !ip.IsGlobalUnicast() {
			continue
		}
		out = append(out, ip.String())
	}
	return out
}

// netIPv6Addrs is the fallback when /proc is not available.
func netIPv6Addrs() []string {
	ifaces, err := net.Interfaces()
	if err != nil {
		return nil
	}
	var out []string
	for _, i := range ifaces {
		if i.Flags&net.FlagUp == 0 || i.Flags&net.FlagLoopback != 0 {
			continue
		}
		addrs, err := i.Addrs()
		if err != nil {
			continue
		}
		for _, a := range addrs {
			n, ok := a.(*net.IPNet)
			if !ok || n.IP.To4() != nil || !n.IP.IsGlobalUnicast() {
				continue
			}
			out = append(out, n.IP.String())
		}
	}
	return out
}
