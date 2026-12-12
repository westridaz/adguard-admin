package aghyaml

import (
	"strings"
	"testing"
)

const sample = `# AdGuard Home config
http:
  pprof:
    port: 6060
    enabled: false
  address: 0.0.0.0:3000
  session_ttl: 720h
users:
  - name: admin
    password: $2a$10$hash
dns:
  bind_hosts:
    - 0.0.0.0
  port: 53
  anonymize_client_ip: false
  ratelimit: 20
filtering:
  protection_enabled: true
schema_version: 29
`

func TestReadAndApply(t *testing.T) {
	b, err := Read([]byte(sample))
	if err != nil {
		t.Fatal(err)
	}
	if b.DNSPort != 53 || b.HTTPAddress != "0.0.0.0:3000" || len(b.DNSBindHosts) != 1 || b.DNSBindHosts[0] != "0.0.0.0" {
		t.Fatalf("read: %+v", b)
	}
	out, err := Apply([]byte(sample), Binds{DNSBindHosts: []string{"127.0.0.1", "::1"}, DNSPort: 5335, HTTPAddress: "127.0.0.1:3000"})
	if err != nil {
		t.Fatal(err)
	}
	text := string(out)
	for _, want := range []string{"# AdGuard Home config", "port: 5335", "- 127.0.0.1", "- ::1", "address: 127.0.0.1:3000", "ratelimit: 20", "schema_version: 29", "password: $2a$10$hash"} {
		if !strings.Contains(text, want) {
			t.Errorf("output lacks %q:\n%s", want, text)
		}
	}
	back, _ := Read(out)
	if back.DNSPort != 5335 || len(back.DNSBindHosts) != 2 || back.HTTPAddress != "127.0.0.1:3000" {
		t.Fatalf("round trip: %+v", back)
	}
}

func TestApplyCreatesMissingSections(t *testing.T) {
	out, err := Apply([]byte("schema_version: 29\n"), Binds{DNSBindHosts: []string{"0.0.0.0"}, DNSPort: 53, HTTPAddress: "0.0.0.0:3000"})
	if err != nil {
		t.Fatal(err)
	}
	b, _ := Read(out)
	if b.DNSPort != 53 || b.HTTPAddress != "0.0.0.0:3000" {
		t.Fatalf("%+v\n%s", b, out)
	}
}

func TestSetUserPasswordReplacesTheHashAndKeepsTheRest(t *testing.T) {
	out, changed, err := SetUserPassword([]byte(sample), "admin", "$2b$10$newhashnewhash")
	if err != nil || !changed {
		t.Fatalf("changed=%v err=%v", changed, err)
	}
	text := string(out)
	for _, want := range []string{"# AdGuard Home config", "password: $2b$10$newhashnewhash", "ratelimit: 20", "schema_version: 29", "- name: admin"} {
		if !strings.Contains(text, want) {
			t.Errorf("output lacks %q:\n%s", want, text)
		}
	}
	if strings.Contains(text, "$2a$10$hash\n") {
		t.Errorf("the old hash is still there:\n%s", text)
	}
	again, changed, err := SetUserPassword(out, "admin", "$2b$10$newhashnewhash")
	if err != nil || changed || string(again) != text {
		t.Fatalf("second pass should be a no-op: changed=%v err=%v", changed, err)
	}
}

func TestSetUserPasswordAddsMissingUserAndSection(t *testing.T) {
	out, changed, err := SetUserPassword([]byte("users:\n  - name: other\n    password: $2a$10$x\nschema_version: 29\n"), "admin", "$2b$10$h")
	if err != nil || !changed {
		t.Fatalf("changed=%v err=%v", changed, err)
	}
	text := string(out)
	if !strings.Contains(text, "name: other") || !strings.Contains(text, "name: admin") || !strings.Contains(text, "password: $2b$10$h") {
		t.Fatalf("users not as expected:\n%s", text)
	}
	out, changed, err = SetUserPassword([]byte("schema_version: 29\n"), "admin", "$2b$10$h")
	if err != nil || !changed || !strings.Contains(string(out), "users:") || !strings.Contains(string(out), "name: admin") {
		t.Fatalf("no users section: changed=%v err=%v\n%s", changed, err, out)
	}
}

func TestSetUserPasswordRefusesEmptyInput(t *testing.T) {
	if _, _, err := SetUserPassword([]byte(sample), "", "$2b$10$h"); err == nil {
		t.Fatal("empty name accepted")
	}
	if _, _, err := SetUserPassword([]byte(sample), "admin", ""); err == nil {
		t.Fatal("empty hash accepted")
	}
}
