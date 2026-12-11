package keepalived

import (
	"context"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"adguard-admin/agent/internal/execx"
	"adguard-admin/agent/internal/roles"
	"adguard-admin/agent/internal/services"
)

const dualSpec = `{"enabled":true,"vip":"10.0.0.53/24","vip6":"2001:db8::53/64","router_id":53,"priority":150,
  "auth_pass":"8charsMx","peers":["10.0.0.12"],"src_ip":"10.0.0.11","check_dns":"127.0.0.1:53"}`

func TestRenderDualStack(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	spec, err := r.Decode([]byte(dualSpec))
	if err != nil {
		t.Fatal(err)
	}
	conf := Render(spec.(*Spec), "eth0")
	for _, want := range []string{
		// The IPv4 instance is unchanged.
		"vrrp_instance adguard_admin_53 {", "unicast_src_ip 10.0.0.11", "unicast_peer {\n    10.0.0.12\n  }",
		"virtual_ipaddress {\n    10.0.0.53/24\n  }",
		// IPv6 gets its own instance, same router id, same priority.
		"vrrp_instance adguard_admin6_53 {", "virtual_ipaddress {\n    2001:db8::53/64\n  }",
		// Both are moved together.
		"vrrp_sync_group adguard_admin_sync_53 {\n  group {\n    adguard_admin_53\n    adguard_admin6_53\n  }\n}",
	} {
		if !strings.Contains(conf, want) {
			t.Errorf("config lacks %q\n%s", want, conf)
		}
	}
	// keepalived rejects an IPv4 unicast peer set on an IPv6 instance, and
	// VRRPv3 has no authentication, so the IPv6 block carries neither.
	v6 := conf[strings.Index(conf, "vrrp_instance adguard_admin6_53"):]
	v6 = v6[:strings.Index(v6, "\n}\n")]
	for _, bad := range []string{"unicast_src_ip", "unicast_peer", "authentication", "10.0.0."} {
		if strings.Contains(v6, bad) {
			t.Errorf("IPv6 instance must not contain %q\n%s", bad, v6)
		}
	}
	if !strings.Contains(v6, "track_script {\n    chk_dns\n  }") {
		t.Errorf("IPv6 instance lost the DNS track script\n%s", v6)
	}
}

func TestRenderIPv4OnlyUnchanged(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	spec, _ := r.Decode([]byte(`{"enabled":true,"vip":"10.0.0.53/24","router_id":53,"auth_pass":"pw","src_ip":"10.0.0.11"}`))
	conf := Render(spec.(*Spec), "eth0")
	for _, bad := range []string{"adguard_admin6_", "vrrp_sync_group"} {
		if strings.Contains(conf, bad) {
			t.Errorf("an IPv4-only zone must not render %q\n%s", bad, conf)
		}
	}
}

func TestRenderIPv6Only(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	spec, err := r.Decode([]byte(`{"enabled":true,"vip":"","vip6":"fd00::53/64","router_id":53,"auth_pass":"pw","src_ip":"10.0.0.11"}`))
	if err != nil {
		t.Fatal(err)
	}
	conf := Render(spec.(*Spec), "eth0")
	if strings.Contains(conf, "vrrp_instance adguard_admin_53") || strings.Contains(conf, "vrrp_sync_group") {
		t.Errorf("IPv6-only zone rendered an IPv4 instance or sync group\n%s", conf)
	}
	if !strings.Contains(conf, "vrrp_instance adguard_admin6_53 {") || !strings.Contains(conf, "fd00::53/64") {
		t.Errorf("IPv6 instance missing\n%s", conf)
	}
}

func TestDecodeIPv6Rejects(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	base := `"router_id":53,"auth_pass":"pw","src_ip":"10.0.0.11"`
	for label, raw := range map[string]string{
		"v6 in vip":         `{"vip":"2001:db8::53/64",` + base + `}`,
		"v4 in vip6":        `{"vip":"10.0.0.53/24","vip6":"10.0.0.54/24",` + base + `}`,
		"vip6 no prefix":    `{"vip":"10.0.0.53/24","vip6":"2001:db8::53",` + base + `}`,
		"vip6 link-local":   `{"vip":"10.0.0.53/24","vip6":"fe80::53/64",` + base + `}`,
		"vip6 loopback":     `{"vip":"10.0.0.53/24","vip6":"::1/128",` + base + `}`,
		"vip6 multicast":    `{"vip":"10.0.0.53/24","vip6":"ff02::12/64",` + base + `}`,
		"no vip at all":     `{` + base + `}`,
		"ipvs with vip6":    `{"vip":"10.0.0.53/24","vip6":"2001:db8::53/64",` + base + `,"ipvs":{"vip":"10.0.0.53"}}`,
		"ipvs without ipv4": `{"vip6":"2001:db8::53/64",` + base + `,"ipvs":{"vip":"10.0.0.53"}}`,
	} {
		if _, err := r.Decode([]byte(raw)); err == nil {
			t.Errorf("%s: expected rejection", label)
		}
	}
	// Unique-local addresses are fine: they are what a LAN-only zone uses.
	if _, err := r.Decode([]byte(`{"vip6":"fd00::53/64",` + base + `}`)); err != nil {
		t.Errorf("ULA vip6 rejected: %v", err)
	}
}

func TestVIPOwnerIPv6AndStatus(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	r.Interfaces = func() ([]net.Interface, error) {
		return []net.Interface{{Name: "lo"}, {Name: "eth0"}}, nil
	}
	r.Addrs = func(i net.Interface) ([]net.Addr, error) {
		if i.Name != "eth0" {
			return nil, nil
		}
		return []net.Addr{
			&net.IPNet{IP: net.ParseIP("10.0.0.11"), Mask: net.CIDRMask(24, 32)},
			&net.IPNet{IP: net.ParseIP("2001:db8::53"), Mask: net.CIDRMask(64, 128)},
		}, nil
	}
	if !r.VIPOwner("2001:db8::53/64") {
		t.Fatal("expected IPv6 VIP owner")
	}
	if r.VIPOwner("2001:db8::99/64") {
		t.Fatal("unexpected IPv6 VIP owner")
	}
	spec, _ := r.Decode([]byte(dualSpec))
	got, _ := r.Status(context.Background(), spec, roles.Common{})
	st := got.(map[string]any)
	// 10.0.0.53 is not on eth0, but the IPv6 VIP is: the host is the owner of
	// one family only, and vip6_owner says so separately.
	if st["vip_owner"] != false || st["vip6_owner"] != true {
		t.Fatalf("status = vip_owner %v, vip6_owner %v", st["vip_owner"], st["vip6_owner"])
	}
	v6only, _ := r.Decode([]byte(`{"vip6":"2001:db8::53/64","router_id":53,"auth_pass":"pw","src_ip":"10.0.0.11"}`))
	got, _ = r.Status(context.Background(), v6only, roles.Common{})
	if got.(map[string]any)["vip_owner"] != true {
		t.Fatal("an IPv6-only zone's vip_owner must follow the IPv6 VIP")
	}
}

func TestCheckIPv6Disabled(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	r.ProcRoot = t.TempDir()
	if err := r.checkIPv6("eth0"); err != nil {
		t.Fatalf("no sysctl files must not block: %v", err)
	}
	dir := filepath.Join(r.ProcRoot, "sys", "net", "ipv6", "conf", "eth0")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "disable_ipv6"), []byte("0\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := r.checkIPv6("eth0"); err != nil {
		t.Fatalf("enabled IPv6 refused: %v", err)
	}
	if err := os.WriteFile(filepath.Join(dir, "disable_ipv6"), []byte("1\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := r.checkIPv6("eth0"); err == nil || !strings.Contains(err.Error(), "disable_ipv6") {
		t.Fatalf("disabled IPv6 not refused: %v", err)
	}
}
