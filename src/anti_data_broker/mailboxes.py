"""How each of your email addresses is reached, and reading your other ones: the ones brokers know you by.

Any address works, whatever its provider. For each you choose one of two ways: an app password, with which the tool
signs in itself, or the Mozilla Thunderbird add-on. The choosing and testing is in mailsetup.py.

Letters go out from the mailbox made for these requests, and forms give brokers the address they already hold, so a
broker's "please confirm your email" or "we deleted your data" often lands at that other address. The tool can read
those mailboxes too, the way a mail app does. It only ever looks: nothing is sent from them, and nothing in them is
moved, deleted or marked as read.

Which server reads an address: a table of the big providers, then the domain's own mail record (a domain whose mail
Google runs is read like Gmail), then, if you agree, Thunderbird's public directory of providers (it is sent only the
domain), and last the server name you type."""

import hashlib
import os
import re
import socket
import struct
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from . import errors, storage

GOOGLE = ('imap.gmail.com', 'Google: turn on 2-Step Verification, then make an app password at https://myaccount.google.com/apppasswords')
YAHOO_HELP = 'Many Yahoo accounts no longer show that button. If yours does not, use the Thunderbird add-on instead.'
YAHOO = ('imap.mail.yahoo.com', 'Yahoo: Account security, then "Generate app password": https://login.yahoo.com/account/security' + chr(10) + YAHOO_HELP)
AOL = ('imap.aol.com', 'AOL: Account security, then "Generate app password": https://login.aol.com/account/security')
APPLE = ('imap.mail.me.com', 'Apple: Sign-In and Security, then "App-Specific Passwords": https://account.apple.com')
MICROSOFT = ('outlook.office365.com', 'Outlook.com, Hotmail and Live: Microsoft normally refuses app passwords here and accepts only its own sign-in window. You can try one, but expect to need the Thunderbird add-on.')
PROTON = ('', 'Proton Mail: Proton has no server that takes an app password from this tool. It lets mail apps in only through its paid Bridge program, which works with Thunderbird.')
CLOSED = ('', 'This provider lets no other mail program in, so neither an app password nor Thunderbird can reach this address. Use another address for your letters; a new free Gmail account works well.')
ATT = ('imap.mail.att.net', 'AT&T: make a "secure mail key" in your AT&T profile, under Sign-in info, and use it as the app password')


def usual(name, more=''):
    """The help for a provider that is not known to need one kind of password: said as what to try, not as a fact."""
    return name + ': try the password of your mailbox. If it is refused, look in the account\'s security settings for an "app password".' + (' ' + more if more else '')


# Windows does not have the certificate these servers use until something on the PC needed it; Thunderbird brings its own.
GERMAN = 'If the test says the certificate could not be checked, use the Thunderbird add-on instead.'
GMX_HELP = 'GMX: Settings, then "POP3 & IMAP": allow access; GMX uses your normal password'
ZOHO_HELP = 'Zoho: Settings, Mail Accounts: turn on "IMAP Access" (new free accounts do not have it). With two-step sign-in, make a password under My Account, Security, "App Passwords"; without it, use your normal one.'
VIRGIN_HELP = 'Virgin Media: in My Virgin Media, open Account settings, Account details, Virgin Media Mail, then make an app password'
YANDEX_HELP = 'Yandex: turn on access for mail programs in the mail settings, then make a password under Security, "App passwords"'

# Each provider: ((reading server, where to make the app password), sending server, its port, its domains, the ends of the
# mail records (MX) that say it runs someone's own domain). Reading is always on port 993, encrypted from the start.
# From Mozilla's public directory of providers (https://autoconfig.thunderbird.net) or the provider's own help pages.
# Not here: a provider whose sign-in name is not the full address, or that lets apps in only through its sign-in window.
PROVIDERS = [
    (GOOGLE, 'smtp.gmail.com', 587, 'gmail.com googlemail.com', 'google.com googlemail.com'),
    (YAHOO, 'smtp.mail.yahoo.com', 587,
     'yahoo.com ymail.com rocketmail.com myyahoo.com yahoo.ca yahoo.co.uk yahoo.ie yahoo.fr yahoo.de yahoo.it yahoo.es yahoo.gr yahoo.ro yahoo.pl '
     'yahoo.se yahoo.dk yahoo.no yahoo.com.br yahoo.com.mx yahoo.com.ar yahoo.com.co yahoo.com.au yahoo.co.nz yahoo.co.za yahoo.in yahoo.co.in '
     'yahoo.co.id yahoo.com.my yahoo.com.sg yahoo.com.ph yahoo.com.hk yahoo.com.tw yahoo.com.vn', 'yahoodns.net mail.yahoo.com'),
    (('imap.mail.yahoo.com', 'Cox moved its mail to Yahoo: sign in with your Cox address, then Account security, "Generate app password": https://login.yahoo.com/account/security' + chr(10) + YAHOO_HELP),
     'smtp.mail.yahoo.com', 587, 'cox.net', ''),
    (AOL, 'smtp.aol.com', 587, 'aol.com aim.com verizon.net netscape.net netscape.com compuserve.com cs.com wow.com ygm.com', ''),
    (ATT, 'smtp.mail.att.net', 465, 'att.net sbcglobal.net bellsouth.net ameritech.net pacbell.net swbell.net flash.net nvbell.net prodigy.net snet.net wans.net currently.com', ''),
    (APPLE, 'smtp.mail.me.com', 587, 'icloud.com me.com mac.com', 'icloud.com'),
    (MICROSOFT, 'smtp-mail.outlook.com', 587,
     'outlook.com hotmail.com live.com msn.com windowslive.com passport.com hotmail.co.uk hotmail.ca hotmail.fr hotmail.de hotmail.it hotmail.es hotmail.nl '
     'hotmail.be hotmail.se hotmail.dk hotmail.no hotmail.com.br hotmail.com.ar hotmail.co.jp live.ca live.co.uk live.ie live.fr live.de live.it live.nl live.be '
     'live.se live.dk live.no live.com.au live.com.mx live.cn outlook.ie outlook.fr outlook.de outlook.it outlook.es outlook.dk outlook.jp outlook.com.br '
     'outlook.com.au', 'outlook.com mx.microsoft'),
    (PROTON, '', None, 'proton.me protonmail.com pm.me', 'protonmail.ch'),
    (CLOSED, '', None, 'tuta.com tutanota.com tutanota.de tutamail.com tuta.io keemail.me hey.com', 'tutanota.de hey.com'),

    # Internet providers: USA and Canada
    (('imap.comcast.net', 'Xfinity: in Xfinity Email, Settings, Security, tick "Third Party Access Security", then use your normal Xfinity password. '
      'If Xfinity has moved your address to Yahoo Mail and this is refused, use the Thunderbird add-on.'), 'smtp.comcast.net', 587, 'comcast.net', ''),
    (('mobile.charter.net', usual('Spectrum')), 'mobile.charter.net', 587, 'charter.net spectrum.net', ''),
    (('mail.optimum.net', usual('Optimum')), 'mail.optimum.net', 465, 'optimum.net optonline.net', ''),
    (('imap.earthlink.net', usual('EarthLink')), 'smtpauth.earthlink.net', 587, 'earthlink.net mindspring.com', ''),
    (('mail.centurylink.net', usual('CenturyLink')), 'smtp.centurylink.net', 587, 'centurylink.net embarqmail.com', ''),
    (('imap.bell.net', usual('Bell')), 'smtphm.sympatico.ca', 587, 'bell.net sympatico.ca', ''),

    # Internet providers: United Kingdom, Australia and New Zealand
    (('mail.btinternet.com', usual('BT')), 'mail.btinternet.com', 465, 'btinternet.com', ''),
    (('imap.tools.sky.com', usual('Sky')), 'smtp.tools.sky.com', 465, 'sky.com', ''),
    (('imap.virginmedia.com', VIRGIN_HELP), 'smtp.virginmedia.com', 465, 'virginmedia.com', ''),
    (('imap.ntlworld.com', VIRGIN_HELP), 'smtp.ntlworld.com', 465, 'ntlworld.com', ''),
    (('imap4.blueyonder.co.uk', VIRGIN_HELP), 'smtp.blueyonder.co.uk', 465, 'blueyonder.co.uk', ''),
    (('imap.telstra.com', usual('Telstra')), 'smtp.telstra.com', 465, 'bigpond.com', ''),
    (('imap.xtra.co.nz', usual('Xtra')), 'send.xtra.co.nz', 465, 'xtra.co.nz', ''),

    # Internet providers and free mail: Europe
    (('imap.gmx.com', GMX_HELP), 'mail.gmx.com', 587, 'gmx.com gmx.us', ''),
    (('imap.gmx.net', GMX_HELP + '. ' + GERMAN), 'mail.gmx.net', 587, 'gmx.net gmx.de gmx.at gmx.ch', ''),
    (('secureimap.t-online.de', 'Telekom: make a password for email programs in your account; it is not your normal one. ' + GERMAN), 'securesmtp.t-online.de', 465, 't-online.de', ''),
    (('imap.vodafonemail.de', usual('Vodafone')), 'smtp.vodafonemail.de', 465, 'vodafone.de arcor.de', ''),
    (('imap.orange.fr', usual('Orange')), 'smtp.orange.fr', 465, 'orange.fr wanadoo.fr', ''),
    (('imapmail.libero.it', usual('Libero')), 'smtp.libero.it', 465, 'libero.it', ''),
    (('in.virgilio.it', usual('Virgilio')), 'out.virgilio.it', 465, 'virgilio.it', ''),
    (('imap.ziggo.nl', usual('Ziggo')), 'smtp.ziggo.nl', 587, 'ziggo.nl home.nl', ''),
    (('imap.kpnmail.nl', usual('KPN')), 'smtp.kpnmail.nl', 587, 'kpnmail.nl xs4all.nl', ''),
    (('imaps.bluewin.ch', usual('Swisscom')), 'smtpauths.bluewin.ch', 465, 'bluewin.ch', ''),
    (('imap.poczta.onet.pl', usual('Onet')), 'smtp.poczta.onet.pl', 465, 'onet.pl', ''),
    (('imap.seznam.cz', usual('Seznam')), 'smtp.seznam.cz', 465, 'seznam.cz email.cz', ''),

    # Mail services
    (('imap.mail.com', 'mail.com: Settings, then "POP3 & IMAP": allow access'), 'smtp.mail.com', 587,
     'mail.com email.com usa.com post.com consultant.com engineer.com myself.com dr.com europe.com asia.com iname.com writeme.com cheerful.com techie.com workmail.com', 'mx00.mail.com mx01.mail.com'),
    (('imap.fastmail.com', 'Fastmail: Settings, Privacy & Security, then "App passwords"'), 'smtp.fastmail.com', 587, 'fastmail.com fastmail.fm fastmail.net sent.com', 'messagingengine.com'),
    (('imap.zoho.com', ZOHO_HELP), 'smtp.zoho.com', 587, 'zoho.com zohomail.com', ''),
    (('imap.zoho.eu', ZOHO_HELP), 'smtp.zoho.eu', 587, 'zoho.eu zohomail.eu', ''),
    (('imap.zoho.in', ZOHO_HELP), 'smtp.zoho.in', 587, 'zoho.in zohomail.in', ''),
    (('imappro.zoho.com', ZOHO_HELP), 'smtppro.zoho.com', 587, '', 'zoho.com'),  # a domain of your own has servers of its own there
    (('imappro.zoho.eu', ZOHO_HELP), 'smtppro.zoho.eu', 587, '', 'zoho.eu'),
    (('imappro.zoho.in', ZOHO_HELP), 'smtppro.zoho.in', 587, '', 'zoho.in'),
    (('imap.yandex.com', YANDEX_HELP), 'smtp.yandex.com', 465, 'yandex.com yandex.ru ya.ru yandex.by yandex.kz', 'yandex.net yandex.ru'),
    (('posteo.de', usual('Posteo')), 'posteo.de', 465, 'posteo.de posteo.net', ''),
    (('imap.mailbox.org', usual('mailbox.org')), 'smtp.mailbox.org', 465, 'mailbox.org', 'mailbox.org'),
    (('mail.runbox.com', usual('Runbox')), 'mail.runbox.com', 465, 'runbox.com', 'runbox.com'),
    (('imap.hushmail.com', usual('Hushmail')), 'smtp.hushmail.com', 465, 'hushmail.com hush.com hushmail.me', 'hushmail.com'),
    (('imap.startmail.com', usual('StartMail')), 'smtp.startmail.com', 465, 'startmail.com', 'startmail.com'),
    (('imap.mailfence.com', usual('Mailfence', 'A free account may not let mail programs in.')), 'smtp.mailfence.com', 465, 'mailfence.com', 'mailfence.com'),
    (('imap.naver.com', usual('Naver', 'Turn on IMAP in the mail settings first.')), 'smtp.naver.com', 465, 'naver.com', ''),

    # Companies that run the mail of your own domain
    (('imap.ionos.com', usual('IONOS')), 'smtp.ionos.com', 465, '', 'ionos.com 1and1.com'),
    (('imap.secureserver.net', usual('GoDaddy')), 'smtpout.secureserver.net', 465, '', 'mailstore1.secureserver.net smtp.secureserver.net'),
    (('mail.privateemail.com', usual('Namecheap Private Email')), 'mail.privateemail.com', 465, 'privateemail.com', 'privateemail.com'),
    (('imap.hostinger.com', usual('Hostinger')), 'smtp.hostinger.com', 465, '', 'hostinger.com'),
    (('imap.titan.email', usual('Titan')), 'smtp.titan.email', 465, 'titan.email', 'titan.email'),
    (('imap.dreamhost.com', usual('DreamHost')), 'smtp.dreamhost.com', 465, '', 'dreamhost.com'),
    (('secure.emailsrvr.com', usual('Rackspace')), 'secure.emailsrvr.com', 465, '', 'emailsrvr.com'),
    (('mail.gandi.net', usual('Gandi')), 'mail.gandi.net', 465, '', 'gandi.net'),
    (('ssl0.ovh.net', usual('OVH')), 'ssl0.ovh.net', 465, '', 'ovh.net'),
    (('imap.migadu.com', usual('Migadu')), 'smtp.migadu.com', 465, '', 'migadu.com'),
    (('imap.purelymail.com', usual('Purelymail')), 'smtp.purelymail.com', 465, '', 'purelymail.com'),
]
# Domain: (reading server, help). No server: the provider has none this tool can sign in to.
KNOWN = {domain: read for read, _, _, domains, _ in PROVIDERS for domain in domains.split()}
# Whose servers take a domain's mail, by the end of its mail record (MX).
BY_MAIL_RECORD = [(end, read) for read, _, _, _, ends in PROVIDERS for end in ends.split()]
# The sending server (and its port) that goes with each reading server above, for the address your letters go out from.
SENDING = {read[0]: (smtp, port) for read, smtp, port, _, _ in PROVIDERS if read[0]}
DIRECTORY = 'https://autoconfig.thunderbird.net/v1.1/'


def domain_of(address):
    return str(address).rsplit('@', 1)[-1].strip().lower()


def known(domain):
    """What the table says about a domain: (server, help), or None."""
    return KNOWN.get(domain)


def ask_dns(domain, settings=Path('/etc/resolv.conf')):
    """The same question put straight to the name server this computer uses, where there is no nslookup (most Linux)."""
    try:
        servers = re.findall(r'^\s*nameserver\s+(\S+)', settings.read_text(encoding='utf-8', errors='replace'), re.M)
        name = b''.join(bytes([len(part)]) + part for part in domain.encode('idna').split(b'.')) + b'\0'
    except (OSError, ValueError):
        return []
    for server in servers[:3]:
        ident = os.urandom(2)
        try:
            with socket.socket(socket.AF_INET6 if ':' in server else socket.AF_INET, socket.SOCK_DGRAM) as line:
                line.settimeout(5)
                line.connect((server, 53))
                line.send(ident + struct.pack('>5H', 0x0100, 1, 0, 0, 0) + name + struct.pack('>2H', 15, 1))
                answer = line.recv(4096)
            if answer[:2] == ident:
                return read_dns(answer)
        except (OSError, ValueError, IndexError, struct.error):
            continue
    return []


def read_dns(answer):
    """The mail servers in a name server's answer."""
    def name(at):
        parts, after, hops = [], None, 0
        while answer[at]:
            if answer[at] >= 0xc0:  # the rest is written elsewhere in the answer
                after, at, hops = after or at + 2, struct.unpack('>H', answer[at:at + 2])[0] & 0x3fff, hops + 1
                if hops > 20:
                    raise ValueError('a name that points to itself')
                continue
            parts.append(answer[at + 1:at + 1 + answer[at]].decode('ascii', 'replace'))
            at += 1 + answer[at]
        return '.'.join(parts).lower(), after or at + 1

    questions, answers = struct.unpack('>2H', answer[4:8])
    at, found = 12, []
    for _ in range(questions):
        at = name(at)[1] + 4
    for _ in range(answers):
        at = name(at)[1]
        kind, _, _, size = struct.unpack('>2HIH', answer[at:at + 10])
        if kind == 15:
            found.append((struct.unpack('>H', answer[at + 10:at + 12])[0], name(at + 12)[0]))
        at += 10 + size
    return [server for _, server in sorted(found) if server]


def mail_record(domain, run=subprocess.run):
    """The servers that take this domain's mail, from nslookup or the name server. An empty list when it cannot tell."""
    try:
        done = run(['nslookup', '-type=mx', domain], capture_output=True, text=True, timeout=20,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError):
        return [] if storage.windows() else ask_dns(domain)
    return [name.strip().rstrip('.').lower() for name in re.findall(r'mail exchanger\s*=\s*(?:\d+\s+)?(\S+)', done.stdout or '')]


def by_mail_record(domain, run=subprocess.run):
    for server in mail_record(domain, run):
        for end, found in BY_MAIL_RECORD:
            if server == end or server.endswith('.' + end):
                return found
    return None


HOST = r'[a-z0-9.-]+\.[a-z]{2,}'
OWN_HOST = r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?'  # a server of your own may have a plain name (nas) or be an IP address


def directory_servers(domain, fetch=None):
    """What Thunderbird's public directory gives for a domain: {'imap', 'smtp', 'port'}, each server only when it takes
    an encrypted connection ('' or None when it does not say). Only the domain is sent."""
    fetch = fetch or (lambda url: urllib.request.urlopen(url, timeout=15).read(256 * 1024))  # nosec B310: a fixed https address
    found = {'imap': '', 'smtp': '', 'port': None}
    try:
        root = ElementTree.fromstring(fetch(DIRECTORY + urllib.parse.quote(domain)))
    except Exception:
        return found

    def name(server):
        host = (server.findtext('hostname') or '').replace('%EMAILDOMAIN%', domain).strip().lower()
        return host if re.fullmatch(HOST, host) else ''

    for server in root.iter('incomingServer'):
        if not found['imap'] and server.get('type') == 'imap' and (server.findtext('socketType') or '').upper() == 'SSL' and (server.findtext('port') or '993') == '993':
            found['imap'] = name(server)
    for server in root.iter('outgoingServer'):
        kind, port = (server.findtext('socketType') or '').upper(), (server.findtext('port') or '').strip()
        if not found['smtp'] and server.get('type') == 'smtp' and (kind, port) in (('SSL', '465'), ('STARTTLS', '587')) and name(server):
            found['smtp'], found['port'] = name(server), int(port)
    return found


ASK_PROVIDER = 'Look in your provider\'s security settings for an "app password"; some take your normal password.'


def find_servers(address, online=False, run=subprocess.run, fetch=None):
    """The servers for an address: {'imap', 'smtp', 'port', 'help'}, each '' (or None) when nothing could tell. The
    table first, then the domain's mail record, then (online, only when you agreed) Thunderbird's directory."""
    domain = domain_of(address)
    found = known(domain) or by_mail_record(domain, run)
    if found:
        smtp, port = SENDING.get(found[0], ('', None))
        return {'imap': found[0], 'smtp': smtp, 'port': port, 'help': found[1]}
    return dict(directory_servers(domain, fetch) if online else {'imap': '', 'smtp': '', 'port': None}, help='')


# --- The app passwords, one file each, named by a fingerprint of the address (how it is kept: winsys.save_secret) -------

def secret_file(address):
    return storage.home() / 'mailboxes' / (hashlib.sha256(str(address).strip().lower().encode('utf-8')).hexdigest()[:32] + storage.secret_ending())


def password(address):
    from . import winsys
    return winsys.read_secret(secret_file(address))


def save_password(address, text):
    from . import winsys
    file = secret_file(address)
    file.parent.mkdir(parents=True, exist_ok=True)
    storage.only_you(file.parent, 0o700)
    winsys.save_secret(file, text)


def forget_all():
    """Delete every saved password for reading. Returns how many there were."""
    folder = storage.home() / 'mailboxes'
    gone = 0
    for file in [*folder.glob('*.dpapi'), *folder.glob('*.password')]:
        file.unlink()
        gone += 1
    return gone


# --- Which addresses are read ------------------------------------------------------------------------------------------

def readers(state):
    """address -> {'host', 'last_read', 'problem'} for every other address that is read."""
    return state.setdefault('readers', {})


def add(state, address, host, own=None):
    address = str(address).strip().lower()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address):
        raise errors.Oops('That does not look like an email address.')
    if not re.fullmatch(OWN_HOST if own else HOST, str(host).strip().lower()):
        raise errors.Oops('That does not look like a mail server name, such as imap.example.com.')
    if address == str((state.get('profile') or {}).get('email', '')).lower():
        raise errors.Oops('That is the mailbox for your requests; it is read already.')
    readers(state)[address] = {'host': str(host).strip().lower(), 'last_read': 0, 'problem': '', **({'own': own} if own else {})}
    return readers(state)[address]


def remove(state, address):
    address = str(address).strip().lower()
    gone = readers(state).pop(address, None)
    if address in other_addresses(state.get('profile') or {}):
        set_route(state, address, 'none')
    file = secret_file(address)
    if file.is_file():
        file.unlink()
    return gone is not None


def test_login(host, address, secret, connect=None, main=False, own=None):
    """Sign in and look at the inbox, read-only. Raises errors.Oops saying what went wrong."""
    import imaplib
    from . import inbound, outbound
    try:
        with inbound.reach(connect or imaplib.IMAP4_SSL, host, main=main, own=own) as box:
            box.login(address, secret)
            if box.select('INBOX', readonly=True)[0] != 'OK':
                raise errors.Oops('Signed in, but the inbox would not open.')
    except imaplib.IMAP4.error as problem:
        raise errors.Oops(host + ' said no (' + str(problem)[:120] + '). Check the app password, and that mail apps (IMAP) are allowed in that account\'s settings.')
    except OSError as problem:
        raise errors.Oops('Could not reach ' + host + ' (' + outbound.why(problem) + ').')


def other_addresses(profile):
    """The addresses brokers know you by, other than the mailbox for your requests."""
    mine = str(profile.get('email', '')).strip().lower()
    return [a.strip().lower() for a in str(profile.get('email2') or '').split(',') if a.strip() and a.strip().lower() != mine]


# --- The two ways to reach an address -----------------------------------------------------------------------------------
# Gmail is the only provider known to work with app passwords so far, so it starts there; every other address starts
# with Thunderbird, a mail app the providers let in with their own sign-in window. Either can be chosen for any address.

WAYS = (('direct', 'App Password'), ('thunderbird', 'Mozilla Thunderbird Add-on'))
GMAIL = ('gmail.com', 'googlemail.com')
THUNDERBIRD_HELP = ('Thunderbird (free, from https://www.thunderbird.net) signs in to this address with the provider\'s own window, '
                    'and the Anti Data Broker add-on for it reads and sends for this tool.')


def default_way(address):
    """The way suggested for an address. Only a suggestion: either can be chosen. The add-on works on Windows alone."""
    return 'direct' if domain_of(address) in GMAIL or not storage.windows() else 'thunderbird'


def choices(address):
    """The two ways as shown wherever one is chosen, the suggested one marked: [('direct', 'App Password (default)'), ...]"""
    if not storage.windows():
        return [WAYS[0]]
    return [(how, label + (' (default)' if how == default_way(address) else '')) for how, label in WAYS]


def main_address(state):
    """The address for your requests: the one that sends the letters."""
    return str((state.get('profile') or {}).get('email', '')).strip().lower()


def route(state, address):
    """'direct' (the tool signs in itself, with an app password), 'thunderbird', or 'none' (you chose not to read it)."""
    address = str(address).strip().lower()
    chosen = (state.get('routes') or {}).get(address)
    if chosen == 'thunderbird' and not storage.windows():  # your records were copied here from a Windows PC
        return 'direct'
    if chosen in ('direct', 'thunderbird', 'none'):
        return chosen
    if not storage.windows():
        return 'direct'
    # Set up before the choice was recorded for every address: it stays the way it was.
    found = known(domain_of(address))
    if found == PROTON:
        return 'none'
    if found == MICROSOFT:
        return 'thunderbird'
    if found in (YAHOO, AOL):  # unless an app password for it is saved already: then it is read as before
        saved = (storage.home() / storage.SECRET_NAME) if address == main_address(state) else secret_file(address)
        return 'direct' if saved.is_file() else 'thunderbird'
    return 'direct'


def reached(state, address):
    """route(), but 'none' for one of your other addresses that has no app password set up: nothing reads it."""
    address = str(address).strip().lower()
    how = route(state, address)
    return 'none' if how == 'direct' and address != main_address(state) and address not in (state.get('readers') or {}) else how


def way(state, address):
    """How an address is reached, in words."""
    return {'thunderbird': 'through Thunderbird', 'direct': 'with an app password', 'none': 'not read'}[reached(state, address)]


def set_route(state, address, how):
    if how not in ('direct', 'thunderbird', 'none'):
        raise errors.Oops('An address is reached with an app password or through Thunderbird.')
    if how == 'thunderbird' and not storage.windows():
        raise errors.Oops('The Thunderbird add-on works on Windows only. Use an app password here.')
    state.setdefault('routes', {})[str(address).strip().lower()] = how


def start_new(state, before):
    """After your details were saved: an address that is new starts with its default way, until you choose. `before` is
    the profile as it was. Returns the new addresses. The ones you had keep the way they have."""
    had = own_addresses({'profile': before})
    moved = bool(had) and main_address(state) != had[0]  # another address sends now: it needs a password tested for sending
    new = [a for a in own_addresses(state) if a not in had or (moved and a == main_address(state))]
    for address in new:
        if address not in (state.get('routes') or {}) and address not in readers(state):
            set_route(state, address, default_way(address))
    if moved:  # the saved app password is the earlier address's
        state.setdefault('password_for', had[0])
    return new


def own_addresses(state):
    """The address for your requests, then your other addresses."""
    main = main_address(state)
    return ([main] if main else []) + other_addresses(state.get('profile') or {})


def via_thunderbird(state):
    """Your addresses that are read (and, for the address of your requests, sent from) through Thunderbird."""
    return [a for a in own_addresses(state) if route(state, a) == 'thunderbird']


def main_via_thunderbird(state):
    main = main_address(state)
    return bool(main) and route(state, main) == 'thunderbird'
