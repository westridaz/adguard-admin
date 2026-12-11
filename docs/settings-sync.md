# Syncing settings, clients and DHCP

Records, upstreams, blocklists and blocked services were already synced. This
adds the rest of what AdGuard Home's own interface lets you configure.

## What can be synced

| Area (Settings page section) | What it covers |
| --- | --- |
| General settings | Safe Browsing, Parental control, Safe Search, query log (on/off, retention, anonymize), statistics (on/off, retention) |
| Filtering | The filtering switch, list refresh interval, custom filtering rules |
| DNS config | Blocking mode and addresses, blocked-response TTL, upstream mode and timeout, rate limit and exceptions, cache size and TTLs, optimistic caching, EDNS client subnet, DNSSEC, disable IPv6, resolve client names, private reverse resolvers, protection |
| Access | Allowed clients, disallowed clients, blocked hosts |
| Appearance | AdGuard Home's own interface theme |
| DHCP | The DHCP server's config and its static leases |
| Clients (own page) | Persistent clients, matched on the server by name |

Upstream servers, forward zones, blocklists, allowlists, blocked services and
DNS records keep their own pages.

## Turning it on

Nothing changes on a server until you switch it on in the server's edit form:

* **Server settings**: general, filtering, DNS config, access and theme.
* **Clients**: persistent clients.
* **DHCP server**: DHCP config and static leases. Separate on purpose, because a
  DHCP server belongs to one network.

## How a setting is chosen

On **DNS > Settings**, pick a level: the whole fleet, a zone, or one server.
Tick *Sync* next to each setting you want enforced; unticked settings are left
alone. A server's effective settings are the fleet-wide choice, then its
zone's, then its own, merged setting by setting. A zone that ticks only the
rate limit inherits everything else.

*Copy from a server* reads a server that is already set up the way you want
and fills the form with its values, so you can untick what you do not want
enforced and save.

Clients are scoped like blocklists: global, zones or one server. When two
clients share a name, the narrower scope wins.

## How it behaves

* The same engine as records: saving pushes within about a second, and the
  60-second drift check repairs anything changed by hand.
* Only settings that differ are written; a pass with nothing to change writes
  nothing.
* Each area is applied on its own, so one the server refuses (the error shows
  on the server) does not stop the others.
* A setting an older AdGuard Home does not have is skipped quietly.
* Clients: only clients this app added are ever removed; ones made by hand are
  left alone. Settings of a client that this app does not manage (a
  blocked-services schedule, say) are kept when it updates one.
* Static leases are mirrored: when the profile lists static leases, the server
  ends up with exactly those.
* Custom filtering rules and access lists *replace* what is on the server.
