// Package dnsprobe sends one hand-built DNS query over UDP and reports whether
// a valid DNS response came back. It is the keepalived track script.
package dnsprobe

import (
	"crypto/rand"
	"encoding/binary"
	"errors"
	"net"
	"strings"
	"time"
)

// Query builds a standard A query for name with the given ID.
func Query(id uint16, name string) []byte {
	buf := make([]byte, 12, 12+len(name)+6)
	binary.BigEndian.PutUint16(buf[0:], id)
	binary.BigEndian.PutUint16(buf[2:], 0x0100) // RD
	binary.BigEndian.PutUint16(buf[4:], 1)      // QDCOUNT
	for _, label := range strings.Split(strings.TrimSuffix(name, "."), ".") {
		if label == "" {
			continue
		}
		buf = append(buf, byte(len(label)))
		buf = append(buf, label...)
	}
	buf = append(buf, 0)          // root
	buf = append(buf, 0, 1, 0, 1) // QTYPE A, QCLASS IN
	return buf
}

// Valid checks that resp is a response to the query with id: QR bit set,
// matching ID, at least a header.
func Valid(resp []byte, id uint16) bool {
	if len(resp) < 12 {
		return false
	}
	if binary.BigEndian.Uint16(resp[0:]) != id {
		return false
	}
	return resp[2]&0x80 != 0
}

// Probe sends a query to addr and waits up to timeout for a valid answer.
func Probe(addr, name string, timeout time.Duration) error {
	return ProbeAvoiding(addr, name, timeout, nil)
}

// SourceFor picks the local address to send to target from when the kernel's own
// choice would be one of avoid (a virtual IP this host holds). It returns nil to
// leave the choice to the kernel: target is not IPv6, or nothing better exists.
func SourceFor(target net.IP, avoid []net.IP, addrs []net.Addr) net.IP {
	if target == nil || target.To4() != nil || len(avoid) == 0 {
		return nil
	}
	for _, a := range addrs {
		ipn, ok := a.(*net.IPNet)
		if !ok || ipn.IP.To4() != nil || !ipn.IP.IsGlobalUnicast() {
			continue
		}
		skip := false
		for _, v := range avoid {
			if v.Equal(ipn.IP) {
				skip = true
			}
		}
		if !skip && ipn.Contains(target) {
			return ipn.IP
		}
	}
	return nil
}

// ProbeAvoiding is Probe, but never sends from one of the avoid addresses. A
// load-balancer director holds its VIP on the same network card as its real
// address; if the VIP became the source, a backend that holds the VIP on lo
// would reply to itself and the probe would time out.
func ProbeAvoiding(addr, name string, timeout time.Duration, avoid []net.IP) error {
	if name == "" {
		name = "a.root-servers.net."
	}
	d := net.Dialer{Timeout: timeout}
	if host, port, err := net.SplitHostPort(addr); err == nil && len(avoid) > 0 {
		if ta := net.ParseIP(host); ta != nil {
			if addrs, err := net.InterfaceAddrs(); err == nil {
				if src := SourceFor(ta, avoid, addrs); src != nil {
					d.LocalAddr = &net.UDPAddr{IP: src}
				}
			}
		}
		_ = port
	}
	conn, err := d.Dial("udp", addr)
	if err != nil {
		return err
	}
	defer conn.Close()
	var idb [2]byte
	if _, err := rand.Read(idb[:]); err != nil {
		return err
	}
	id := binary.BigEndian.Uint16(idb[:])
	if err := conn.SetDeadline(time.Now().Add(timeout)); err != nil {
		return err
	}
	if _, err := conn.Write(Query(id, name)); err != nil {
		return err
	}
	buf := make([]byte, 4096)
	n, err := conn.Read(buf)
	if err != nil {
		return err
	}
	if !Valid(buf[:n], id) {
		return errors.New("not a valid DNS response")
	}
	return nil
}
