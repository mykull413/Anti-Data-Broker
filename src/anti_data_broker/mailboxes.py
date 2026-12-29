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
import re
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree

from . import errors, storage

GOOGLE = ('imap.gmail.com', 'Google: turn on 2-Step Verification, then make an app password at https://myaccount.google.com/apppasswords')
YAHOO = ('imap.mail.yahoo.com', 'Yahoo: Account security, then "Generate app password": https://login.yahoo.com/account/security' + chr(10) +
         'Many Yahoo accounts no longer show that button. If yours does not, use the Thunderbird add-on instead.')
AOL = ('imap.aol.com', 'AOL: Account security, then "Generate app password": https://login.aol.com/account/security')
APPLE = ('imap.mail.me.com', 'Apple: Sign-In and Security, then "App-Specific Passwords": https://account.apple.com')
MICROSOFT = ('outlook.office365.com', 'Outlook.com, Hotmail and Live: Microsoft normally refuses app passwords here and accepts only its own sign-in window. You can try one, but expect to need the Thunderbird add-on.')
PROTON = ('', 'Proton Mail: Proton has no server that takes an app password from this tool. It lets mail apps in only through its paid Bridge program, which works with Thunderbird.')

# Domain: (reading server, where to make the app password). No server: the provider has none this tool can sign in to.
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
# The sending server (and its port) that goes with each reading server above, for the address your letters go out from.
SENDING = {
    'imap.gmail.com': ('smtp.gmail.com', 587), 'imap.mail.yahoo.com': ('smtp.mail.yahoo.com', 587), 'imap.aol.com': ('smtp.aol.com', 587),
    'imap.mail.me.com': ('smtp.mail.me.com', 587), 'outlook.office365.com': ('smtp-mail.outlook.com', 587), 'imap.mail.att.net': ('smtp.mail.att.net', 465),
    'imap.fastmail.com': ('smtp.fastmail.com', 587), 'imap.zoho.com': ('smtp.zoho.com', 587), 'imap.gmx.com': ('mail.gmx.com', 587),
    'imap.gmx.net': ('mail.gmx.net', 587), 'imap.mail.com': ('smtp.mail.com', 587), 'imap.comcast.net': ('smtp.comcast.net', 587),
    'imap.yandex.com': ('smtp.yandex.com', 465),
}
DIRECTORY = 'https://autoconfig.thunderbird.net/v1.1/'


def domain_of(address):
    return str(address).rsplit('@', 1)[-1].strip().lower()


def known(domain):
    """What the table says about a domain: (server, help), or None."""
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
