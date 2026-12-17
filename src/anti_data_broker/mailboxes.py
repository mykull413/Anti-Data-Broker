"""Your other email addresses, read only: the ones brokers know you by.

Letters go out from the mailbox made for these requests, and forms give brokers the address they already hold, so a
broker's "please confirm your email" or "we deleted your data" often lands at that other address. The tool can read
those mailboxes too, the way a mail app does (IMAP), with an app password of their own. It only ever looks: nothing
is sent from them, and nothing in them is moved, deleted or marked as read.

Which server reads an address: a table of the big providers, then the domain's own mail record (a domain whose mail
Google runs is read like Gmail), then, if you agree, Thunderbird's public directory of providers (it is sent only the
domain), and last the server name you type."""

import hashlib
import os
import re
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree

from . import errors, storage

GOOGLE = ('imap.gmail.com', 'Google: turn on 2-Step Verification, then make an app password at https://myaccount.google.com/apppasswords')
YAHOO = ('imap.mail.yahoo.com', 'Yahoo: Account security, then "Generate app password": https://login.yahoo.com/account/security' + chr(10) +
         'Many Yahoo accounts no longer show that button. If yours does not, Yahoo will not let this tool read it: press Enter to skip it.')
AOL = ('imap.aol.com', 'AOL: Account security, then "Generate app password": https://login.aol.com/account/security')
APPLE = ('imap.mail.me.com', 'Apple: Sign-In and Security, then "App-Specific Passwords": https://account.apple.com')
MICROSOFT = 'Outlook.com, Hotmail and Live addresses cannot be read yet: Microsoft no longer accepts app passwords, only its own sign-in window.'
PROTON = 'Proton Mail addresses cannot be read: Proton lets mail apps in only through its paid Bridge program.'

# Domain: (reading server, where to make the app password), or a reason it cannot be read.
KNOWN = {
    'gmail.com': GOOGLE, 'googlemail.com': GOOGLE,
    'yahoo.com': YAHOO, 'ymail.com': YAHOO, 'rocketmail.com': YAHOO, 'yahoo.co.uk': YAHOO, 'yahoo.ca': YAHOO,
    'aol.com': AOL, 'verizon.net': AOL, 'aim.com': AOL,
    'att.net': ('imap.mail.att.net', 'AT&T: make a "secure mail key" in your AT&T profile, under Sign-in info'),
    'sbcglobal.net': ('imap.mail.att.net', 'AT&T: make a "secure mail key" in your AT&T profile, under Sign-in info'),
    'bellsouth.net': ('imap.mail.att.net', 'AT&T: make a "secure mail key" in your AT&T profile, under Sign-in info'),
    'icloud.com': APPLE, 'me.com': APPLE, 'mac.com': APPLE,
    'fastmail.com': ('imap.fastmail.com', 'Fastmail: Settings, Privacy & Security, then "App passwords"'),
    'zoho.com': ('imap.zoho.com', 'Zoho: My Account, Security, then "App Passwords"'),
    'gmx.com': ('imap.gmx.com', 'GMX: Settings, then "POP3 & IMAP": allow access; GMX uses your normal password'),
    'gmx.net': ('imap.gmx.net', 'GMX: Settings, then "POP3 & IMAP": allow access; GMX uses your normal password'),
    'mail.com': ('imap.mail.com', 'mail.com: Settings, then "POP3 & IMAP": allow access'),
    'comcast.net': ('imap.comcast.net', 'Xfinity: Settings, then "Third party access security": allow it'),
    'yandex.com': ('imap.yandex.com', 'Yandex: Security, then "App passwords"'),
    'outlook.com': MICROSOFT, 'hotmail.com': MICROSOFT, 'live.com': MICROSOFT, 'msn.com': MICROSOFT,
    'proton.me': PROTON, 'protonmail.com': PROTON, 'pm.me': PROTON,
}
# Whose servers take a domain's mail, by the end of its mail record (MX).
BY_MAIL_RECORD = [('google.com', GOOGLE), ('googlemail.com', GOOGLE), ('yahoodns.net', YAHOO), ('outlook.com', MICROSOFT),
                  ('protonmail.ch', PROTON), ('zoho.com', ('imap.zoho.com', 'Zoho: My Account, Security, then "App Passwords"')),
                  ('messagingengine.com', ('imap.fastmail.com', 'Fastmail: Settings, Privacy & Security, then "App passwords"')),
                  ('icloud.com', APPLE)]
DIRECTORY = 'https://autoconfig.thunderbird.net/v1.1/'


def domain_of(address):
    return str(address).rsplit('@', 1)[-1].strip().lower()


def known(domain):
    """What the table says about a domain: (server, help), a reason it cannot be read, or None."""
    return KNOWN.get(domain)


def mail_record(domain, run=subprocess.run):
    """The servers that take this domain's mail, from Windows' own nslookup. An empty list when it cannot tell."""
    try:
        done = run(['nslookup', '-type=mx', domain], capture_output=True, text=True, timeout=20,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError):
        return []
    return [name.strip().rstrip('.').lower() for name in re.findall(r'mail exchanger\s*=\s*(\S+)', done.stdout or '')]


def by_mail_record(domain, run=subprocess.run):
    for server in mail_record(domain, run):
        for end, found in BY_MAIL_RECORD:
            if server == end or server.endswith('.' + end):
                return found
    return None


def from_directory(domain, fetch=None):
    """The reading server Thunderbird's public directory gives for a domain, when it takes an encrypted connection
    (port 993). Only the domain is sent."""
    fetch = fetch or (lambda url: urllib.request.urlopen(url, timeout=15).read(256 * 1024))  # nosec B310: a fixed https address
    try:
        page = fetch(DIRECTORY + urllib.parse.quote(domain))
        root = ElementTree.fromstring(page)
    except Exception:
        return None
    for server in root.iter('incomingServer'):
        if server.get('type') == 'imap' and (server.findtext('socketType') or '').upper() == 'SSL' and (server.findtext('port') or '993') == '993':
            host = (server.findtext('hostname') or '').replace('%EMAILDOMAIN%', domain).strip().lower()
            if re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', host):
                return (host, 'Look in your provider\'s security settings for an "app password"; some take your normal password.')
    return None


def find_server(address, online=False, run=subprocess.run, fetch=None):
    """(server, help) for reading this address, a reason it cannot be read (a string), or None when nothing could tell."""
    domain = domain_of(address)
    return known(domain) or by_mail_record(domain, run) or (from_directory(domain, fetch) if online else None)


# --- The app passwords, one encrypted file each, named by a fingerprint of the address --------------------------------

def secret_file(address):
    return storage.home() / 'mailboxes' / (hashlib.sha256(str(address).strip().lower().encode('utf-8')).hexdigest()[:32] + '.dpapi')


def password(address):
    from . import winsys
    return winsys.read_secret(secret_file(address))


def save_password(address, text):
    from . import winsys
    file = secret_file(address)
    file.parent.mkdir(parents=True, exist_ok=True)
    winsys.save_secret(file, text)


def forget_all():
    """Delete every saved password for reading. Returns how many there were."""
    folder = storage.home() / 'mailboxes'
    gone = 0
    for file in folder.glob('*.dpapi') if folder.is_dir() else []:
        file.unlink()
        gone += 1
    return gone


# --- Which addresses are read ------------------------------------------------------------------------------------------

def readers(state):
    """address -> {'host', 'last_read', 'problem'} for every other address that is read."""
    return state.setdefault('readers', {})


def add(state, address, host):
    address = str(address).strip().lower()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address):
        raise errors.Oops('That does not look like an email address.')
    if not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', str(host).strip().lower()):
        raise errors.Oops('That does not look like a mail server name, such as imap.example.com.')
    if address == str((state.get('profile') or {}).get('email', '')).lower():
        raise errors.Oops('That is the mailbox for your requests; it is read already.')
    readers(state)[address] = {'host': str(host).strip().lower(), 'last_read': 0, 'problem': ''}
    return readers(state)[address]


def remove(state, address):
    address = str(address).strip().lower()
    gone = readers(state).pop(address, None)
    file = secret_file(address)
    if file.is_file():
        file.unlink()
    return gone is not None


def test_login(host, address, secret, connect=None):
    """Sign in and look at the inbox, read-only. Raises errors.Oops saying what went wrong."""
    import imaplib
    from . import inbound
    try:
        with inbound.reach(connect or imaplib.IMAP4_SSL, host) as box:
            box.login(address, secret)
            if box.select('INBOX', readonly=True)[0] != 'OK':
                raise errors.Oops('Signed in, but the inbox would not open.')
    except imaplib.IMAP4.error as problem:
        raise errors.Oops(host + ' said no (' + str(problem)[:120] + '). Check the app password, and that mail apps (IMAP) are allowed in that account\'s settings.')
    except OSError as problem:
        raise errors.Oops('Could not reach ' + host + ' (' + str(problem)[:120] + ').')


def other_addresses(profile):
    """The addresses brokers know you by, other than the mailbox for your requests."""
    mine = str(profile.get('email', '')).strip().lower()
    return [a.strip().lower() for a in str(profile.get('email2') or '').split(',') if a.strip() and a.strip().lower() != mine]


# --- Which addresses go through Thunderbird ----------------------------------------------------------------------------
# Some providers let in only their own sign-in window (Microsoft), and many Yahoo and AOL accounts can no longer make an
# app password. Thunderbird is a mail app those providers accept, and our add-on for it reads and sends for the tool.

THUNDERBIRD_HELP = ('Thunderbird (free, from https://www.thunderbird.net) signs in to this address with the provider\'s own window, '
                    'and the Anti Data Broker add-on for it reads and sends for this tool.')


def route(state, address):
    """'direct' (the tool signs in itself, with an app password), 'thunderbird', or 'none' (Proton: no mail app gets in)."""
    address = str(address).strip().lower()
    found = known(domain_of(address))
    if found == PROTON:
        return 'none'
    if found == MICROSOFT:
        return 'thunderbird'
    chosen = (state.get('routes') or {}).get(address)
    if chosen in ('direct', 'thunderbird'):
        return chosen
    if found in (YAHOO, AOL):  # unless an app password for it is saved already: then it is read as before
        main = address == str((state.get('profile') or {}).get('email', '')).strip().lower()
        saved = (storage.home() / storage.SECRET_NAME) if main else secret_file(address)
        return 'direct' if saved.is_file() else 'thunderbird'
    return 'direct'


def can_choose(address):
    """Whether you may pick for this address: Microsoft's go through Thunderbird only, and no mail app reaches Proton's."""
    return known(domain_of(address)) not in (MICROSOFT, PROTON)


def way(state, address):
    """How an address is reached, in words."""
    return {'thunderbird': 'through Thunderbird', 'direct': 'with an app password', 'none': 'not at all'}[route(state, address)]


def set_route(state, address, how):
    if how not in ('direct', 'thunderbird'):
        raise errors.Oops('An address is read directly or through Thunderbird.')
    state.setdefault('routes', {})[str(address).strip().lower()] = how


def own_addresses(state):
    """The address for your requests, then your other addresses."""
    profile = state.get('profile') or {}
    main = str(profile.get('email', '')).strip().lower()
    return ([main] if main else []) + other_addresses(profile)


def via_thunderbird(state):
    """Your addresses that are read (and, for the address of your requests, sent from) through Thunderbird."""
    return [a for a in own_addresses(state) if route(state, a) == 'thunderbird']


def main_via_thunderbird(state):
    main = str((state.get('profile') or {}).get('email', '')).strip().lower()
    return bool(main) and route(state, main) == 'thunderbird'
