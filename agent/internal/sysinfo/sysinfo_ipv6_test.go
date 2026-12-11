package sysinfo

import (
	"reflect"
	"testing"
)

func TestParseIfInet6KeepsStableGlobalAddresses(t *testing.T) {
	text := `00000000000000000000000000000001 01 80 10 80       lo
20010db8000000010000000000000011 02 40 00 80     eth0
20010db800000001aaaabbbbccccdddd 02 40 00 01     eth0
20010db8000000010000000000000099 02 40 00 20     eth0
20010db8000000010000000000000098 02 40 00 40     eth0
fe800000000000000000000000000001 02 40 20 80     eth0
fd000000000000000000000000000011 02 40 00 80     eth0
garbage
`
	got := parseIfInet6(text)
	want := []string{"2001:db8:0:1::11", "fd00::11"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("got %v, want %v (loopback, link-local, temporary, deprecated and tentative are skipped)", got, want)
	}
}
