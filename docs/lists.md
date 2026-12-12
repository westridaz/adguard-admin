# Lists

Build your own blocklists and allowlists from web addresses, then choose where each one
applies, like zones. Find them under **Fleet → Lists**.

```
Source (a web address)  ──►  List (what you publish)  ──►  Servers
   Hazegi Light               "Light"                       all servers, some zones,
   My own TXT                 /lists/light.txt              or one server
```

- A **source** is a list you import from a web address. The app downloads it on a
  schedule and keeps the domains.
- A **list** is built from one or more sources, with duplicates removed. It gets its own
  address, and you pick where it applies.

No sources are pre-made. A new install starts with four empty lists, all switched off:
**Block All**, **Managed Blocklist**, **Allow All** and **Managed Allowlist**. The two
"Managed" ones include your own domains. They are only created on the very first start, so
if you delete one it stays deleted.

## Sources

**Fleet → Lists → Sources → Add source.**

| Field | Meaning |
|---|---|
| Name | Shown in the app. |
| URL | Where to download the list. |
| Type | **Blocklist** or **Allowlist**. A blocklist source only goes into blocklists, an allowlist source only into allowlists. |
| Format | How the file is written: detect automatically, plain domains (one per line), AdGuard syntax (`\|\|example.com^`, or `@@\|\|example.com^` for an allowlist), or a hosts file (blocklists only). |
| Refresh | How often to download it again, from every hour up to every 30 days. |

A new source is downloaded right away. After that, the next refresh comes one interval
after the last one. A manual **Refresh now** counts, and the timer starts over from it.
If a download fails, it is tried again after 5 minutes, and the last good domains stay in
use meanwhile. The Status column shows Up, Down (with the error), Waiting or Off.

The ⋯ menu has **History** (every refresh, with how many domains were added and
removed), **Enable / Disable** and **Delete**. Deleting a source takes it out of every
list that used it.

### Where a source can be

By default a source must be `https://` on a public address. To import from your own
network, for example a file on a NAS, set `LISTS_ALLOW_PRIVATE_SOURCES=true`. Plain
`http://` and private addresses such as `10.x.x.x` are then allowed. Loopback and
link-local addresses stay blocked. Certificates are always verified, so a self-signed
certificate fails; put the file behind a proxy with a trusted certificate instead.

## Blocklists and allowlists

**Fleet → Lists → Blocklists** and **Allowlists**. Create a list, tick the sources it is
built from and choose where it applies:

| Applies to | Effect |
|---|---|
| Not used | The list exists and has an address, but no server gets it. |
| All servers | Every server subscribes to it. |
| Zones | Servers in the zones you tick. |
| One server | A single server. |

Switching a list on adds it to those servers' filter lists on the next sync. Switching it
off or changing where it applies adds or removes it again. These subscriptions are
managed here, so they cannot be edited on the Filtering page.

Each list has an **address name** (the `light` in `/lists/light.txt`). Leave it empty and
it is made from the name. You can change it later; servers get the new address on the next
sync and the old address stops working. **Copy address** copies the full URL.

A domain that is in several sources is written once. The Domains count is after
duplicates are removed. Tick **Include my own domains** to add the domains you typed in
the *Domains I always block / allow* box under the table.

The list file starts with a header (title, description, sources, last modified, version,
unique domains, expires, homepage, generator) followed by one rule per domain. Blocklists
use `||example.com^`, allowlists `@@||example.com^`. The files are served without
logging in, so anyone who can reach the app can read them. They contain domains only.

These four are always shown at the top while they exist.

## Domains

**Fleet → Lists → Domains.**

- **Find a domain.** Paste a domain, a link or a rule. It shows which sources contain it,
  which lists end up with it and whether it is in your own domains. A source that lists
  `example.com` also covers `www.example.com`, shown as "Covered by example.com".
- **Check on my servers.** Asks every enabled AdGuard server what it does with that name
  right now: blocked or not, and by which rule.
- **Browse.** Pick a source or a list, filter by text and page through its domains.
- **Export CSV.** Downloads the picked source or list. A list's file has a column with the
  sources each domain came from.

## Overview

The Overview page has a **Sources** tile, for example 5/5: enabled sources whose last
refresh worked, out of all enabled sources.

## Settings

| Variable | Default | Notes |
|---|---|---|
| `LISTS_ALLOW_PRIVATE_SOURCES` | `false` | Allow `http://` and private-network source addresses. |
| `LISTS_REFRESH_ENABLED` | `true` | Run the background refresh. Turn off to refresh by hand only. |
| `LISTS_DIR` | next to the database | Where the downloaded domains are stored, one file per source. |
| `EXCLUDE_DOMAINS` | _(empty)_ | Comma-separated domains never published in any list. |
| `LISTS_CUSTOM_MAX_DOMAINS` | `1000000` | Largest source accepted, in domains. |
| `LISTS_CUSTOM_MAX_MIB` | `100` | Largest download accepted, in MiB. |
| `LISTS_CUSTOM_TIMEOUT_SECONDS` | `120` | Longest a download may take. |

Back up the `lists` folder together with the database if you want to keep the downloaded
domains. They are downloaded again on the next refresh if you lose them.
