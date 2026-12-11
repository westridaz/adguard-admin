"""What counts as a domain, and which ones are never published."""
from __future__ import annotations

import re

LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
DOMAIN = re.compile(rf'(?:{LABEL}\.)+(?:[a-z]{{2,63}}|xn--[a-z0-9-]{{1,59}})')

# Never published from an imported blocklist: large sites, banks and government
# services that a bad or careless list could otherwise knock out. Not a
# complete shared-hosting or public-suffix list; EXCLUDE_DOMAINS adds more.
EXCLUDE = {'politie.nl','afm.nl','avrotros.nl','fraudehelpdesk.nl','google.com','google.nl','microsoft.com','apple.com','facebook.com','instagram.com','whatsapp.com','github.com','bit.ly','t.co','pages.dev','github.io','blogspot.com','wordpress.com','vercel.app','netlify.app','digid.nl','belastingdienst.nl','rijksoverheid.nl','ing.nl','rabobank.nl','abnamro.nl','postnl.nl'}
EXCLUDE.update({'fsma.be','checkbedrijf.nl','thuiswinkel.org','safeonweb.be','economie.fgov.be','wikifin.be','fraudehelpdesk.nl','kpn.com','kpn.nl','odido.nl','ideal.nl','bpost.be','bol.com','amazon.nl','linkedin.com','youtube.com'})


def set_extra_exclusions(domains) -> None:
    """Add operator-chosen domains that must never be published (EXCLUDE_DOMAINS)."""
    EXCLUDE.update(d.strip().lower() for d in domains if d and d.strip())
