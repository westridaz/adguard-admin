// Package ipvsbackend prepares a host to be an IPVS direct-routing real
// server: the zone VIPs on loopback and ARP answers suppressed for them, so the
// director can hand it packets addressed to a VIP while only the director
// answers for that address on the wire.
//
// IPv4 needs the arp_ignore/arp_announce sysctls. IPv6 has no equivalent and
// needs none: Linux answers a neighbor solicitation only for an address on
// the interface it arrived on, and the VIP lives on lo, so a /128 on lo (added
// without duplicate address detection, since the director really owns the
// address) is invisible to NDP on the wire.
package ipvsbackend

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"

	"adguard-admin/agent/internal/config"
	"adguard-admin/agent/internal/roles"
	"adguard-admin/agent/internal/services"
)

const (
	// SysctlPath persists the ARP settings across reboots.
	SysctlPath = "/etc/sysctl.d/90-adguard-admin-ipvs.conf"
	// ProcRoot is where the live sysctl values are read from (tests override it).
	ProcRoot = "/proc"
)

var sysctls = []string{
	"net.ipv4.conf.all.arp_ignore", "net.ipv4.conf.all.arp_announce",
	"net.ipv4.conf.lo.arp_ignore", "net.ipv4.conf.lo.arp_announce",
}

func wanted(enabled bool) map[string]string {
	if !enabled {
		return map[string]string{sysctls[0]: "0", sysctls[1]: "0", sysctls[2]: "0", sysctls[3]: "0"}
	}
	return map[string]string{sysctls[0]: "1", sysctls[1]: "2", sysctls[2]: "1", sysctls[3]: "2"}
}

// Spec is the desired state.
type Spec struct {
	Enabled bool   `json:"enabled"`
	VIP     string `json:"vip"`
	VIP6    string `json:"vip6,omitempty"`
}

// vips lists the configured virtual addresses, IPv4 first.
func (s *Spec) vips() []string {
	var out []string
	for _, v := range []string{s.VIP, s.VIP6} {
		if v != "" {
			out = append(out, v)
		}
	}
	return out
}

// Role implements roles.Role.
type Role struct {
	Host       services.Host
	SysctlPath string
	ProcRoot   string
}

// New builds a role with production defaults.
func New(h services.Host) *Role {
	return &Role{Host: h, SysctlPath: SysctlPath, ProcRoot: ProcRoot}
}

func (r *Role) Name() string { return "ipvs_backend" }

// Decode validates a spec.
func (r *Role) Decode(raw []byte) (any, error) {
	var in struct {
		Enabled *bool  `json:"enabled"`
		VIP     string `json:"vip"`
		VIP6    string `json:"vip6"`
	}
	if err := json.NewDecoder(bytes.NewReader(raw)).Decode(&in); err != nil {
		return nil, fmt.Errorf("invalid ipvs_backend spec: %w", err)
	}
	s := &Spec{Enabled: true}
	if in.Enabled != nil {
		s.Enabled = *in.Enabled
	}
	if in.VIP == "" && in.VIP6 == "" {
		if !s.Enabled {
			return s, nil
		}
		return nil, errors.New("vip or vip6 is required")
	}
	parse := func(field, value string, want6 bool) (string, error) {
		if value == "" {
			return "", nil
		}
		ip := net.ParseIP(value)
		if ip == nil {
			return "", fmt.Errorf("%s %q must be an IP address without prefix", field, value)
		}
		if ip.IsUnspecified() || ip.IsLoopback() || ip.IsMulticast() {
			return "", fmt.Errorf("%s must be a unicast address", field)
		}
		if (ip.To4() == nil) != want6 {
			family := "IPv4"
			if want6 {
				family = "IPv6"
			}
			return "", fmt.Errorf("%s %q must be an %s address", field, value, family)
		}
		return ip.String(), nil
	}
	var err error
	if s.VIP, err = parse("vip", in.VIP, false); err != nil {
		return nil, err
	}
	if s.VIP6, err = parse("vip6", in.VIP6, true); err != nil {
		return nil, err
	}
	return s, nil
}

func cidrOf(vip string) string {
	if strings.Contains(vip, ":") {
		return vip + "/128"
	}
	return vip + "/32"
}

// addAddrArgs builds the `ip addr add` arguments. IPv6 addresses go on lo
// with nodad: the director owns the address, so duplicate address detection
// would only delay it (and a failed DAD leaves the address unusable).
func addAddrArgs(vip string) []string {
	args := []string{"addr", "add", cidrOf(vip), "dev", "lo"}
	if strings.Contains(vip, ":") {
		args = append(args, "nodad")
	}
	return args
}

// vipOnLoopback asks `ip` whether the address is already assigned to lo.
func (r *Role) vipOnLoopback(ctx context.Context, vip string) (bool, error) {
	out, _, err := r.Host.R.Run(ctx, "ip", "-o", "addr", "show", "dev", "lo")
	if err != nil {
		return false, err
	}
	for _, line := range strings.Split(string(out), "\n") {
		fields := strings.Fields(line)
		for i, f := range fields {
			if (f == "inet" || f == "inet6") && i+1 < len(fields) {
				if ip, _, err := net.ParseCIDR(fields[i+1]); err == nil && ip.String() == vip {
					return true, nil
				}
			}
		}
	}
	return false, nil
}

func sysctlArgs(values map[string]string) []string {
	args := []string{"-w"}
	for _, k := range sysctls {
		args = append(args, k+"="+values[k])
	}
	return args
}

// Converge adds or removes the loopback VIP and the ARP sysctls.
func (r *Role) Converge(ctx context.Context, spec any, _ string, report roles.Reporter) (roles.Outcome, error) {
	s := spec.(*Spec)
	if !s.Enabled {
		for _, vip := range s.vips() {
			if present, err := r.vipOnLoopback(ctx, vip); err == nil && present {
				_, _, _ = r.Host.R.Run(ctx, "ip", "addr", "del", cidrOf(vip), "dev", "lo")
			}
		}
		if err := os.Remove(r.SysctlPath); err != nil && !errors.Is(err, os.ErrNotExist) {
			return roles.Outcome{}, err
		}
		_, _, _ = r.Host.R.Run(ctx, "sysctl", sysctlArgs(wanted(false))...)
		return roles.Outcome{Enabled: false}, nil
	}
	for _, vip := range s.vips() {
		present, err := r.vipOnLoopback(ctx, vip)
		if err != nil {
			return roles.Outcome{}, err
		}
		if !present {
			report("installing", "adding "+cidrOf(vip)+" to lo")
			if _, _, err := r.Host.R.Run(ctx, "ip", addAddrArgs(vip)...); err != nil {
				return roles.Outcome{}, err
			}
		}
	}
	var b strings.Builder
	b.WriteString("# generated by adguard-admin-agent: IPVS direct-routing backend\n")
	for _, k := range sysctls {
		fmt.Fprintf(&b, "%s = %s\n", k, wanted(true)[k])
	}
	if err := config.WriteFileAtomic(r.SysctlPath, []byte(b.String()), 0o644); err != nil {
		return roles.Outcome{}, err
	}
	if _, _, err := r.Host.R.Run(ctx, "sysctl", sysctlArgs(wanted(true))...); err != nil {
		return roles.Outcome{}, err
	}
	return roles.Outcome{Enabled: true}, nil
}

// sysctlsOK reads the live values straight from /proc.
func (r *Role) sysctlsOK(enabled bool) bool {
	want := wanted(enabled)
	for _, k := range sysctls {
		path := filepath.Join(r.ProcRoot, "sys", strings.ReplaceAll(k, ".", "/"))
		raw, err := os.ReadFile(path)
		if err != nil || strings.TrimSpace(string(raw)) != want[k] {
			return false
		}
	}
	return true
}

// Status renders the status body, re-checking the host on every call.
func (r *Role) Status(ctx context.Context, spec any, c roles.Common) (any, error) {
	out := map[string]any{
		"state": c.State, "desired_hash": c.DesiredHash, "applied_hash": c.AppliedHash,
		"message": c.Message, "last_change": c.LastChange,
		"vip_present": false, "sysctls_ok": false,
	}
	s, ok := spec.(*Spec)
	if !ok || s == nil {
		return out, nil
	}
	if vips := s.vips(); len(vips) > 0 {
		all, known := true, true
		for _, vip := range vips {
			present, err := r.vipOnLoopback(ctx, vip)
			if err != nil {
				known = false
				break
			}
			all = all && present
		}
		if known {
			out["vip_present"] = all // every configured VIP is on lo
		}
	}
	out["sysctls_ok"] = r.sysctlsOK(s.Enabled)
	return out, nil
}
