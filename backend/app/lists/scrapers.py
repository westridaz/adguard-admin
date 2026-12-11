"""Scrapers for the built-in fraud sources.

Ported from the FourNine lists dashboard (V6.20.5). The parsers are kept as they
were; only the download step differs (httpx instead of a curl subprocess) and
the extra exclusions come from this app's settings. Each parser takes the page
body and returns a set of hostnames, or raises ValueError when the page no
longer looks the way the parser expects, so a layout change withholds the
update instead of publishing a wrong list.
"""
from __future__ import annotations

import html
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

POLICE = 'https://www.politie.nl/aangifte-of-melding-doen/bekende-malafide-handelspartijen.html'
AFM = 'https://www.afm.nl/nl-nl/consumenten/waarschuwingen/bekijk-de-waarschuwingen/boilerroom'
AVRO = 'https://opgelicht.avrotros.nl/malafide-webshops'
SOURCES = {'politie': POLICE, 'afm': AFM, 'opgelicht': AVRO}
MAX_BYTES = 4 * 1024 * 1024
REFRESH = 21600
MAX_AGE = 86400
RETRY = 300
LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
DOMAIN = re.compile(rf'(?:{LABEL}\.)+(?:[a-z]{{2,63}}|xn--[a-z0-9-]{{1,59}})')
# Extra exclusions; not a comprehensive public suffix/shared-hosting list.
EXCLUDE = {'politie.nl','afm.nl','avrotros.nl','fraudehelpdesk.nl','google.com','google.nl','microsoft.com','apple.com','facebook.com','instagram.com','whatsapp.com','github.com','bit.ly','t.co','pages.dev','github.io','blogspot.com','wordpress.com','vercel.app','netlify.app','digid.nl','belastingdienst.nl','rijksoverheid.nl','ing.nl','rabobank.nl','abnamro.nl','postnl.nl'}

def hostname(value):
    value = value.strip().rstrip('/')
    if not value or '@' in value or any(c.isspace() for c in value): return None
    try:
        u = urlsplit(value if '://' in value or value.startswith('//') else '//'+value)
        if u.scheme not in ('','http','https') or not u.hostname: return None
        host = u.hostname.rstrip('.').encode('idna').decode('ascii').lower()
        if len(host)>253 or not DOMAIN.fullmatch(host): return None
        if any(host == x or host.endswith('.'+x) for x in EXCLUDE): return None
        return host
    except (ValueError, UnicodeError): return None


def set_extra_exclusions(domains):
    """Add operator-chosen domains that must never be published (EXCLUDE_DOMAINS)."""
    EXCLUDE.update(d.strip().lower() for d in domains if d and d.strip())


ALLOWED_HOSTS = {'www.politie.nl', 'www.afm.nl', 'opgelicht.avrotros.nl', 'www.fsma.be',
                 'checkbedrijf.nl', 'www.fraudehelpdesk.nl', 'www.thuiswinkel.org'}


class FetchError(ValueError):
    """A source page could not be downloaded or was not the expected type."""


def fetch(url):
    """Download a source page. Only the known source hosts, HTTPS, no redirects,
    capped size; never a reported (suspicious) website."""
    parts = urlsplit(url)
    if parts.scheme != 'https' or parts.hostname not in ALLOWED_HOSTS:
        raise FetchError('Unexpected source host')
    wanted = {'application/rss+xml', 'application/xml', 'text/xml'} if url == FHD else {'text/html'}
    try:
        with httpx.stream('GET', url, follow_redirects=False, timeout=httpx.Timeout(20.0, connect=8.0),
                          headers={'User-Agent': 'adguard-admin-lists/1.0', 'Accept-Encoding': 'identity'}) as r:
            ctype = r.headers.get('content-type', '').split(';')[0].strip().lower()
            if r.status_code != 200 or ctype not in wanted:
                raise FetchError(f'Source download failed: HTTP {r.status_code}, {ctype or "no content type"}')
            data = bytearray()
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    raise FetchError('Source download failed: page too large')
    except httpx.HTTPError as exc:
        raise FetchError(f'Source download failed: {exc.__class__.__name__}') from exc
    return data.decode('utf-8', errors='replace')


class Parser(HTMLParser):
    def __init__(self):
        super().__init__(); self.items=[]; self.stack=[]; self.links=[]; self.anchors=[]; self.blocks=[]; self.buf=[]; self.skip=0
    def flush(self):
        s=' '.join(''.join(self.buf).split()); self.buf=[]
        if s: self.blocks.append(s)
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'): self.skip+=1
        if tag in ('p','div','br','li','h1','h2','h3','h4','dt','dd','tr'): self.flush()
        if tag=='li': self.stack.append({'text':[], 'heading':False,'links':[]})
        if tag in ('h2','h3','h4') and self.stack: self.stack[-1]['heading']=True
        if tag=='a': self.anchors.append([dict(attrs).get('href',''),[]])
    def handle_data(self,data):
        if self.skip: return
        self.buf.append(data)
        if self.stack: self.stack[-1]['text'].append(data)
        if self.anchors: self.anchors[-1][1].append(data)
    def handle_endtag(self,tag):
        if tag in ('script','style'): self.skip=max(0,self.skip-1)
        if tag in ('p','div','li','h1','h2','h3','h4','dt','dd','tr'): self.flush()
        if tag=='a' and self.anchors:
            href,parts=self.anchors.pop(); link=(href,' '.join(''.join(parts).split())); self.links.append(link)
            if self.stack: self.stack[-1]['links'].append(link)
        if tag=='li' and self.stack:
            item=self.stack.pop(); item['text']=' '.join(''.join(item['text']).split()); self.items.append(item)
    def close(self): super().close(); self.flush()

def parse(html):
    p=Parser(); p.feed(html); p.close(); return p

def police(html):
    section=None; seen=set(); result=set()
    for item in parse(html).items:
        text=item['text']
        if item['heading']:
            section=text.rstrip(':').strip().lower().replace('’',"'"); seen.add(section); continue
        if section=="url's" and text:
            if '@' in text:
                logging.info('Police: skipping email entry')
                continue
            h=hostname(text)
            if h: result.add(h)
            else: logging.warning('Police: skipped unsupported or excluded entry: %r', text[:200])
    if not {'rekeningnummers',"url's",'e-mailadressen'}.issubset(seen) or not result: raise ValueError('Police structure changed')
    return result

def afm_detail(html):
    blocks=parse(html).blocks; result=set()
    for i,block in enumerate(blocks):
        m=re.fullmatch(r'Domeinnaam\s*:\s*(.*)',block,re.I)
        if not m: continue
        value=m.group(1) or (blocks[i+1] if i+1<len(blocks) else '')
        for entry in re.split(r'\s*[,;]\s*|\s+',value):
            h=hostname(entry)
            if h: result.add(h)
    return result

def afm(html):
    cutoff=datetime.now(timezone.utc).date()-timedelta(days=90); urls=set()
    for item in parse(html).items:
        dates=re.findall(r'\b\d{2}-\d{2}-\d{4}\b',item['text'])
        if not any(cutoff<=datetime.strptime(d,'%d-%m-%Y').date()<=datetime.now(timezone.utc).date() for d in dates): continue
        for href,_ in item['links']:
            u=urljoin(AFM,href); s=urlsplit(u)
            if s.scheme=='https' and s.hostname=='www.afm.nl' and s.path.startswith(urlsplit(AFM).path+'/'): urls.add(u)
    if not urls or len(urls)>150: raise ValueError('AFM index unexpected')
    result=set()
    for u in sorted(urls):
        result.update(afm_detail(fetch(u))); time.sleep(.25)
    if not result: raise ValueError('No AFM domains found')
    return result

def avro_detail(html):
    # Match the actual server-rendered webshop cards, not adjacent text.
    class Detail(HTMLParser):
        def __init__(self):
            super().__init__(); self.depth=0; self.row=None; self.rows=[]; self.title_depth=0
        def handle_starttag(self, tag, attrs):
            classes=set(dict(attrs).get('class','').split())
            if tag=='div':
                self.depth+=1
                if 'webshop-status-item' in classes:
                    self.row={'depth':self.depth,'title':[],'statuses':[]}; self.title_depth=0
            if self.row is None: return
            if tag=='h3' and 'webshop-status-item-title' in classes:
                self.title_depth=1
            if 'webshop-status-item-status' in classes:
                self.row['statuses'].append(classes & {'is--online','is--offline'})
        def handle_data(self,data):
            if self.row is not None and self.title_depth: self.row['title'].append(data)
        def handle_endtag(self,tag):
            if tag=='h3': self.title_depth=0
            if tag=='div':
                if self.row is not None and self.depth==self.row['depth']:
                    self.rows.append(self.row); self.row=None; self.title_depth=0
                self.depth-=1
    p=Detail(); p.feed(html); p.close()
    result=set(); online=offline=unknown=0
    for row in p.rows:
        h=hostname(''.join(row['title']).strip())
        statuses=row['statuses']
        if not h or len(statuses)!=1:
            unknown+=1; continue
        if statuses[0]=={'is--online'}:
            online+=1; result.add(h)
        elif statuses[0]=={'is--offline'}: offline+=1
        else: unknown+=1
    return result,online,offline,unknown

def avro(html):
    result=set(); urls=set(); checked=0; errors=[]; online=offline=unknown=missing=0
    for href,text in parse(html).links:
        u=urlsplit(urljoin(AVRO+'/',href))
        if u.scheme!='https' or u.hostname!='opgelicht.avrotros.nl': continue
        if not re.fullmatch(r'/malafide-webshops/[^/]+-\d+/?',u.path): continue
        url=u._replace(query='',fragment='').geturl()
        if url in urls: continue
        urls.add(url)
        if len(urls)>30: break
        try:
            domains,on,off,unk=avro_detail(fetch(url)); result.update(domains); checked+=1
            online+=on; offline+=off; unknown+=unk; missing+=int(on+off+unk==0)
        except (ValueError, OSError) as e:
            errors.append(str(e)[:150])
    if not urls: raise ValueError('AVRO index: no article links found')
    if errors: raise ValueError(f'AVRO detail failures: {len(errors)}; {errors[0]}')
    logging.info('AVRO: %d articles; online=%d offline=%d unknown=%d without cards=%d',checked,online,offline,unknown,missing)
    if not result and (not offline or unknown or missing): raise ValueError(f'AVRO: {checked} articles; online={online}, offline={offline}, unknown={unknown}, no cards={missing}; empty feed withheld')
    return result

PARSERS={'politie':police,'afm':afm,'opgelicht':avro}

# Additional independent sources. Only explicitly labelled table fields or
# narrowly worded warnings are accepted; no generic URL harvesting.
FSMA = 'https://www.fsma.be/nl/warnings/companies-operating-unlawfully-in-belgium?page=0'
CHECK = 'https://checkbedrijf.nl/rapporten/waarschuwingslijst-webshops'
FHD = 'https://www.fraudehelpdesk.nl/feed/?post_type=alert'
THUIS = 'https://www.thuiswinkel.org/consumenten/actueel/'
SOURCES.update(fsma=FSMA, checkbedrijf=CHECK, fraudehelpdesk=FHD, thuiswinkel=THUIS)
EXCLUDE.update({'fsma.be','checkbedrijf.nl','thuiswinkel.org','safeonweb.be','economie.fgov.be','wikifin.be','fraudehelpdesk.nl','kpn.com','kpn.nl','odido.nl','ideal.nl','bpost.be','bol.com','amazon.nl','linkedin.com','youtube.com'})

class Rows(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows=[]; self.row=None; self.cell=None; self.parts=[]
    def handle_starttag(self, tag, attrs):
        if tag=='tr': self.row=[]
        if tag in ('td','th') and self.row is not None: self.cell=tag; self.parts=[]
        if self.cell and tag in ('li','br','p'): self.parts.append(' ')
    def handle_data(self,data):
        if self.cell: self.parts.append(data)
    def handle_endtag(self,tag):
        if tag in ('li','p') and self.cell: self.parts.append(' ')
        if tag==self.cell and self.row is not None:
            self.row.append(' '.join(''.join(self.parts).split())); self.cell=None
        if tag=='tr' and self.row is not None:
            self.rows.append(self.row); self.row=None

def recent_date(value, days=90):
    months={'jan':1,'feb':2,'mrt':3,'apr':4,'mei':5,'jun':6,'jul':7,'aug':8,'sep':9,'okt':10,'nov':11,'dec':12}
    try:
        if re.fullmatch(r'\d{2}/\d{2}/\d{4}',value): day=datetime.strptime(value,'%d/%m/%Y').date()
        else:
            m=re.fullmatch(r'(\d{1,2}) ([a-z]{3})\.? (\d{4})',value.lower())
            if not m: return False
            day=datetime(int(m[3]),months[m[2]],int(m[1])).date()
        return 0 <= (datetime.now(timezone.utc).date()-day).days <= days
    except (ValueError, KeyError): return False

def table_domains(html, belgian=False):
    p=Rows(); p.feed(html); p.close(); result=set(); header=None
    for row in p.rows:
        low=[x.lower() for x in row]
        if 'datum' in low and ('website' in low or 'domein' in low or 'webadres' in low or 'webshop' in low):
            header=low; continue
        if header is None or len(row)!=len(header): continue
        date=row[header.index('datum')]
        if not recent_date(date): continue
        col=next(i for i,x in enumerate(header) if x in ('website','domein','webadres','webshop'))
        if belgian:
            if 'type fraude' not in header: continue
            category=row[header.index('type fraude')].lower()
            if not any(x in category for x in ('fraud','recovery room','boiler room','boilerroom','identiteitsdiefstal')): continue
        for token in re.split(r'[\s,;]+',row[col]):
            h=hostname(token)
            if h: result.add(h)
    if header is None or not result: raise ValueError('No recent explicit domains; table layout or dates changed')
    return result

def fsma(html): return table_domains(html,True)
def checkbedrijf(html): return table_domains(html)

def explicit_warning(html):
    result=set()
    # Only domain followed immediately by an explicit fraud assertion.
    pattern=re.compile(r'^(?:de website |website )?([a-z0-9][a-z0-9.-]+\.[a-z]{2,63}) is (?:een )?(?:valse|malafide|frauduleuze) website\b',re.I)
    for block in parse(html).blocks:
        m=pattern.match(block)
        if m:
            h=hostname(m[1])
            if h: result.add(h)
    if not result: raise ValueError('No explicit fraud assertions; source not safe to publish automatically')
    return result

# Editorial feeds are disabled by default: their publication dates and
# current ownership cannot be reliably established from the index alone.
def fraudehelpdesk_rss(xml):
    from xml.etree import ElementTree as ET
    from email.utils import parsedate_to_datetime
    if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', xml, re.I):
        raise ValueError('FHD: unexpected XML declaration')
    root=ET.fromstring(xml)
    channel=root.find('channel')
    if root.tag != 'rss' or channel is None:
        raise ValueError('FHD: unexpected RSS structure')
    items=channel.findall('item')
    if not items: raise ValueError('FHD: RSS contains no alerts')
    now=datetime.now(timezone.utc)
    result=set(); recent=0
    # Deliberately only explicit, complete assertions in alert titles.
    pattern=re.compile(r"^(?:de website\s+|website\s+)?[‘’'\"]?((?:https?://)?[a-z0-9][a-z0-9.-]+\.[a-z]{2,63}/?)[‘’'\"]?\s+is\s+(?:een\s+)?(?:valse|malafide|frauduleuze)\s+(?:website|webshop)\s*[.!]?$",re.I)
    for item in items:
        title=html.unescape(item.findtext('title','')).strip()
        link=urlsplit(item.findtext('link',''))
        if link.scheme!='https' or link.hostname not in ('www.fraudehelpdesk.nl','fraudehelpdesk.nl') or not link.path.startswith('/alert/') or not title:
            raise ValueError('FHD: unexpected alert metadata')
        date=parsedate_to_datetime(item.findtext('pubDate',''))
        if date.tzinfo is None: raise ValueError('FHD: missing timezone')
        if date > now+timedelta(days=1): raise ValueError('FHD: future publication date')
        if date < now-timedelta(days=90): continue
        recent+=1
        m=pattern.fullmatch(title)
        if m:
            h=hostname(m[1])
            if h: result.add(h)
    logging.info('FHD: %d RSS alerts, %d recent, %d explicit domains',len(items),recent,len(result))
    return result

PARSERS.update(fsma=fsma,checkbedrijf=checkbedrijf,fraudehelpdesk=fraudehelpdesk_rss,thuiswinkel=explicit_warning)


PARSERS.update(fsma=fsma, checkbedrijf=checkbedrijf, fraudehelpdesk=fraudehelpdesk_rss, thuiswinkel=explicit_warning)

# key -> (label, url, enabled by default). The last three are experimental and
# stay off until switched on, because their pages do not state clearly what is
# current.
BUILTIN_SOURCES = {
    'politie': ('Police Netherlands', POLICE, True),
    'afm': ('AFM', AFM, True),
    'fsma': ('FSMA Belgium', FSMA, True),
    'opgelicht': ('AVROTROS Opgelicht?!', AVRO, True),
    'checkbedrijf': ('CheckBedrijf', CHECK, False),
    'fraudehelpdesk': ('Fraudehelpdesk', FHD, False),
    'thuiswinkel': ('Thuiswinkel.org', THUIS, False),
}
