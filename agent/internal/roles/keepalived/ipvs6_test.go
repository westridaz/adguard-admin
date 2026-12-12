package keepalived

import (
	"context"
	"strings"
	"testing"

	"adguard-admin/agent/internal/config"
	"adguard-admin/agent/internal/execx"
	"adguard-admin/agent/internal/services"
)

// A dual-stack IPVS spec: both VIPs, one backend with both addresses and one
// that has only an IPv4 address.
const ipvsDualJSON = `{"enabled":true,"vip":"10.0.0.53/24","vip6":"2001:db8::53/64","router_id":53,"priority":150,
  "auth_pass":"8charsMx","peers":["10.0.0.12"],"src_ip":"10.0.0.11","check_dns":"",
  "ipvs":{"enabled":true,"vip":"10.0.0.53","vip6":"2001:db8::53","ports":[53],"protocols":["udp"],"algo":"wlc",
          "backends":[{"name":"dns-a-1","address":"10.0.0.11","address6":"2001:db8::11","port":53,"weight":1},
                      {"name":"dns-b-2","address":"10.0.0.12","port":53,"weight":2}],
          "check":{"interval_s":2,"timeout_s":2,"retry":2}}}`

const ipvsV6OnlyJSON = `{"enabled":true,"vip6":"2001:db8::53/64","router_id":53,"priority":150,
  "auth_pass":"8charsMx","peers":["10.0.0.12"],"src_ip":"10.0.0.11","check_dns":"",
  "ipvs":{"enabled":true,"vip6":"2001:db8::53","ports":[53],"protocols":["udp"],"algo":"wlc",
          "backends":[{"name":"dns-a-1","address6":"2001:db8::11","port":53,"weight":1}]}}`

func TestIPVSDualStackRendersBothServices(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	spec, err := r.Decode([]byte(ipvsDualJSON))
	if err != nil {
		t.Fatal(err)
	}
	conf := Render(spec.(*Spec), "eth0")
	for _, want := range []string{
		"virtual_server 10.0.0.53 53 {",
		"virtual_server 2001:db8::53 53 {",
		"real_server 10.0.0.11 53 {",
		"real_server 10.0.0.12 53 {",
		"real_server 2001:db8::11 53 {",
		`probe-dns --avoid 2001:db8::53 [2001:db8::11]:53"`,
	} {
		if !strings.Contains(conf, want) {
			t.Errorf("missing %q\n%s", want, conf)
		}
	}
	// dns-b-2 has no IPv6 address, so it must not appear in the IPv6 service.
	v6 := conf[strings.Index(conf, "virtual_server 2001:db8::53 53 {"):]
	if strings.Contains(v6, "real_server 10.0.0.12") {
		t.Errorf("IPv4-only backend leaked into the IPv6 service\n%s", v6)
	}
}

func TestIPVSIPv6OnlyZone(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	spec, err := r.Decode([]byte(ipvsV6OnlyJSON))
	if err != nil {
		t.Fatal(err)
	}
	conf := Render(spec.(*Spec), "eth0")
	if strings.Contains(conf, "virtual_server 10.") || !strings.Contains(conf, "virtual_server 2001:db8::53 53 {") {
		t.Errorf("IPv6-only zone rendered wrongly\n%s", conf)
	}
	if strings.Contains(conf, "vrrp_instance adguard_admin_53") {
		t.Errorf("IPv4 VRRP instance rendered for an IPv6-only zone\n%s", conf)
	}
}

func TestIPVSOmitsServiceWithoutBackends(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	// Nothing has an IPv6 address yet: the IPv6 service has no member, and
	// keepalived rejects a virtual_server without real servers, so it is left out.
	raw := strings.Replace(ipvsDualJSON, `"address6":"2001:db8::11",`, "", 1)
	spec, err := r.Decode([]byte(raw))
	if err != nil {
		t.Fatal(err)
	}
	conf := Render(spec.(*Spec), "eth0")
	if strings.Contains(conf, "virtual_server 2001:db8::53") {
		t.Errorf("empty IPv6 service rendered\n%s", conf)
	}
	if !strings.Contains(conf, "virtual_server 10.0.0.53 53 {") {
		t.Errorf("IPv4 service lost\n%s", conf)
	}
}

func TestIPVSDecodeRejectsBadFamilies(t *testing.T) {
	r := New(services.Host{R: &execx.Fake{}})
	for label, raw := range map[string]string{
		"ipvs vip6 is v4":         strings.Replace(ipvsDualJSON, `"vip6":"2001:db8::53","ports"`, `"vip6":"10.0.0.99","ports"`, 1),
		"ipvs vip6 mismatch":      strings.Replace(ipvsDualJSON, `"vip6":"2001:db8::53","ports"`, `"vip6":"2001:db8::99","ports"`, 1),
		"ipvs vip6 w/o vrrp vip6": strings.Replace(ipvsDualJSON, `"vip6":"2001:db8::53/64",`, "", 1),
		"address6 is v4":          strings.Replace(ipvsDualJSON, `"address6":"2001:db8::11"`, `"address6":"10.0.0.99"`, 1),
		"backend no address":      strings.Replace(ipvsDualJSON, `"address":"10.0.0.12"`, `"address":""`, 1),
		"ipvs without any vip":    strings.Replace(ipvsDualJSON, `"vip":"10.0.0.53","vip6":"2001:db8::53","ports"`, `"ports"`, 1),
	} {
		if _, err := r.Decode([]byte(raw)); err == nil {
			t.Errorf("%s: expected rejection", label)
		}
	}
}

func TestIPVSStatusSeesIPv6Service(t *testing.T) {
	// The kernel prints IPv6 services as [addr]:port; the destinations of the
	// IPv6 service count toward the same backend.
	listing := `IP Virtual Server version 1.2.1 (size=4096)
Prot LocalAddress:Port Scheduler Flags
  -> RemoteAddress:Port           Forward Weight ActiveConn InActConn
UDP  10.0.0.53:53 wlc
  -> 10.0.0.11:53                 Route   1      1          2
  -> 10.0.0.12:53                 Route   2      0          0
UDP  [2001:db8::53]:53 wlc
  -> [2001:db8::11]:53            Route   1      3          4
`
	fake := &execx.Fake{Handler: func(name string, args []string) execx.Result {
		if name == "ipvsadm" && strings.Join(args, " ") == "-Ln" {
			return execx.Result{Stdout: listing}
		}
		return execx.Result{}
	}}
	r := NewWithDirs(services.Host{R: fake}, config.Dirs{State: t.TempDir()})
	spec, err := r.Decode([]byte(ipvsDualJSON))
	if err != nil {
		t.Fatal(err)
	}
	st := r.ipvsStatus(context.Background(), spec.(*Spec).IPVS)
	if st["present"] != true || st["services"] != 2 {
		t.Fatalf("status %v", st)
	}
	a := st["backends"].([]any)[0].(map[string]any)
	if a["name"] != "dns-a-1" || a["state"] != "up" || a["active_conns"] != 4.0 || a["inactive_conns"] != 6.0 || a["address6"] != "2001:db8::11" {
		t.Fatalf("backend a should sum both families: %v", a)
	}
}

func TestDrainHitsBothFamilies(t *testing.T) {
	fake := &execx.Fake{}
	r := NewWithDirs(services.Host{R: fake}, config.Dirs{State: t.TempDir()})
	spec, err := r.Decode([]byte(ipvsDualJSON))
	if err != nil {
		t.Fatal(err)
	}
	if err := r.SetDrained(context.Background(), spec, "dns-a-1", true); err != nil {
		t.Fatal(err)
	}
	var edits []string
	for _, c := range fake.Calls {
		if c.Name == "ipvsadm" && len(c.Args) > 0 && c.Args[0] == "-e" {
			edits = append(edits, c.Joined())
		}
	}
	want := "ipvsadm -e -u 10.0.0.53:53 -r 10.0.0.11:53 -g -w 0\n" +
		"ipvsadm -e -u [2001:db8::53]:53 -r [2001:db8::11]:53 -g -w 0"
	if strings.Join(edits, "\n") != want {
		t.Fatalf("drain argv:\n%s", strings.Join(edits, "\n"))
	}
	// An IPv4-only backend is not in the IPv6 service, so it gets one edit.
	fake.Calls = nil
	if err := r.SetDrained(context.Background(), spec, "dns-b-2", true); err != nil {
		t.Fatal(err)
	}
	n := 0
	for _, c := range fake.Calls {
		if c.Name == "ipvsadm" && len(c.Args) > 0 && c.Args[0] == "-e" {
			n++
		}
	}
	if n != 1 {
		t.Fatalf("IPv4-only backend drained %d times, want 1", n)
	}
}
