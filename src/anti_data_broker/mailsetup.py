"""Setting up how one of your email addresses is reached: with an app password, or through the Mozilla Thunderbird add-on.

One set of questions for every place an address is set up or changed: Setup, the "mailbox" and
"readers" commands. The dashboard has the same as boxes on its page (save_typed). An app password is tested before anything is saved. When the
test fails, it says so and offers Thunderbird.

`state`: your records, when the caller holds them and saves them itself; None reads and saves them here, with the
lock held only for the moment of writing, so nothing waits while you look for an app password."""

import base64
import binascii
import re
import sys

from . import errors, inbound, mailboxes, outbound, prompts, storage, tbmail, tbridge, winsys


def look(state):
    return storage.load() if state is None else state


def change(state, act):
    if state is not None:
        return act(state)
    with storage.one_at_a_time():
        current = storage.load()
        done = act(current)
        storage.save(current)
        return done


def typed(question, default='', secret=False):
    """What you typed, or `default` when you only pressed Enter (or nobody is there to type)."""
    try:
        return prompts.read_prompt(question, secret=secret).strip() or default
    except EOFError:
        return default


def yes(question, default=True):
    answer = typed(question + (' [Y/n] ' if default else ' [y/N] ')).lower()
    return answer.startswith('y') if answer else default


def is_main(state, address):
    return address == mailboxes.main_address(look(state))


def in_settings_file():
    """The app password from your settings file, on Linux: it goes before a saved one."""
    return None if storage.windows() else winsys.set_outside()


def saved_password(state, address):
    """The app password saved for this address, or None."""
    if not is_main(state, address):
        return mailboxes.password(address)
    if in_settings_file():
        return in_settings_file()
    if winsys.for_another_address(look(state)):
        return None
    return winsys.read_password()


def in_settings(name):
    """Whether the settings file on Linux has this line. The daily run reads that file by itself; in a terminal you load it."""
    try:
        return not storage.windows() and name + '=' in (storage.home() / 'settings').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False


def missing(state, address):
    """Whether an address is set to an app password that is not on this computer: never typed, or saved on the Windows PC
    your records were copied from, where it stays locked to your Windows account."""
    state = look(state)
    if mailboxes.route(state, address) != 'direct' or not is_main(state, address) and address not in mailboxes.readers(state):
        return False
    return not (saved_password(state, address) or is_main(state, address) and (winsys.set_outside() or in_settings('FDB_SMTP_PASS')))


def choose(state, address):
    """Ask which of the two ways. Enter keeps the one in use, or takes the default for an address not set up yet."""
    now, ways = mailboxes.reached(look(state), address), mailboxes.choices(address)
    if len(ways) == 1:
        return ways[0][0]
    keys = [how for how, _ in ways]
    usual = now if now in keys else mailboxes.default_way(address)
    print('\nHow should the program ' + ('read and send' if is_main(state, address) else 'read') + ' mail for ' + address + '?')
    for number, (how, label) in enumerate(ways, 1):
        print('  ' + str(number) + '. ' + label + (' - chosen now' if how == now else ''))
    while True:
        answer = typed('Type 1 or 2, or press Enter for ' + str(keys.index(usual) + 1) + ': ')
        if not answer:
            return usual
        if answer in ('1', '2'):
            return keys[int(answer) - 1]
        print('Type 1 or 2.')


def ask_server(question, guess, shape=mailboxes.HOST):
    """A mail server name you type, or '' when you want Thunderbird instead."""
    while True:
        host = typed(question + ' [' + guess + ']: ', guess).lower()
        if host in ('t', 'thunderbird') and storage.windows():
            return ''
        if re.fullmatch(shape, host):
            return host
        print('That does not look like a mail server name, such as ' + guess + '.' + (' Type T to use Thunderbird instead.' if storage.windows() else ''))


def found_servers(state, address, given=''):
    """The servers the program can find by itself: {'imap', 'smtp', 'port', 'help', 'typed', 'own'}. What you set, then what
    worked before, comes first. `given`: the reading server, when you named it already."""
    main = is_main(state, address)
    found = dict(mailboxes.find_servers(address), typed=False)
    if main:  # what you set yourself, then what worked before, comes first
        saved = outbound.saved_servers(look(state)['profile'])
        (own_imap, _), (own_smtp, own_port) = outbound.own_server('IMAP'), outbound.own_server('SMTP')
        if own_imap:  # your own server, whoever the domain belongs to
            found['help'] = ''
        found['imap'] = own_imap or saved.get('imap') or found['imap']
        if own_smtp or saved.get('smtp'):
            found.update(smtp=own_smtp or saved['smtp'], port=None if own_smtp else saved.get('port'))
        found['own'] = outbound.own_settings(look(state)['profile'])
        if own_port.isdecimal():
            found['port'] = int(own_port)
    else:
        reader = mailboxes.readers(look(state)).get(address) or {}
        found['own'] = {} if given else reader.get('own') or {}
        given = given or reader.get('host', '')
    found['imap'] = given or found['imap']
    return found


def servers(state, address, given=''):
    """The servers to sign in to. Any the program cannot find, you are asked for; None when you would rather use Thunderbird."""
    main, domain, found = is_main(state, address), mailboxes.domain_of(address), found_servers(state, address, given)
    if found['help']:
        print('\n' + found['help'] + ('\n(The Thunderbird add-on works on Windows only.)' if 'Thunderbird' in found['help'] and not storage.windows() else ''))
    if found['imap'] and (found['smtp'] or not main):
        return found
    if not found['help'] and yes('\nThe program does not know the mail server of ' + domain + '. Look it up in Thunderbird\'s public list of providers? Only "'
                                               + domain + '" is sent, not your address.', False):
        listed = mailboxes.directory_servers(domain)
        found['imap'] = found['imap'] or listed['imap']
        if not found['smtp']:
            found.update(smtp=listed['smtp'], port=listed['port'])
        if not listed['imap']:
            print('That list does not have it either.')
    need_imap, need_smtp = not found['imap'], main and not found['smtp']
    if need_imap or need_smtp:
        found['asked'] = True
        guess = dict(found, imap=found['imap'] or 'imap.' + domain, smtp=found['smtp'] or 'smtp.' + domain)
        if wants_own(state, address, found):  # then every setting is asked for together
            return own_settings(state, address, guess)
        print('\nThe program needs the name of your provider\'s mail server. The provider\'s help pages list it: search for its name\n'
              'and "' + ' and '.join(['IMAP'] * need_imap + ['SMTP'] * need_smtp) + ' server". Press Enter to try the name in brackets'
              + (', or type T to use Thunderbird instead:\nit finds the servers itself.' if storage.windows() else '.'))
        found['typed'] = True
    if need_imap:
        found['imap'] = ask_server('Reading (IMAP) server', 'imap.' + domain)
        if not found['imap']:
            return None
    if need_smtp:
        found['smtp'] = ask_server('Sending (SMTP) server', re.sub(r'^imap(?=[.-])', 'smtp', found['imap']))
        if not found['smtp']:
            return None
    return found


def ask_port(question, usual):
    while True:
        text = typed(question + ' [' + str(usual) + ']: ', str(usual))
        if re.fullmatch(r'\d{1,5}', text) and 1 <= int(text) <= 65535:
            return int(text)
        print('A port is a number between 1 and 65535.')


def ask_security(question, usual):
    while True:
        answer = typed(question + ', ssl or starttls [' + usual + ']: ', usual).lower().replace(' ', '')
        if answer in ('ssl', 'tls', 'ssl/tls'):
            return 'ssl'
        if answer == 'starttls':
            return answer
        print('Type ssl or starttls. The program never signs in without encryption.')


def ask_certificate(saved):
    """The text of the certificate file you name, or what was saved before."""
    print('Did you make the server\'s certificate yourself? Then type where its file is, such as ' + ('D:\\mail.crt' if storage.windows() else '~/mail.crt') + '.\n'
          + ('Press Enter to keep the one saved now, or type - to stop using it.' if saved else 'If not, or if you are not sure, press Enter.'))
    while True:
        file = typed('Certificate file: ').strip('"')
        if file in ('', '-'):
            return '' if file else saved
        try:
            return outbound.read_certificate(file)
        except errors.Oops as problem:
            print(str(problem) + ' Try another file, or press Enter to go on without it.')


def own_settings(state, address, found):
    """A mail server of your own: its names, ports, encryption, sign-in name and certificate, each with what it is now or
    what is usual. None when you would rather use Thunderbird."""
    main, now = is_main(state, address), found.get('own') or {}
    print('\nPress Enter to keep what is in brackets.')
    found = dict(found, typed=True, help='')
    found['imap'] = ask_server('Reading (IMAP) server', found['imap'], mailboxes.OWN_HOST)
    if not found['imap']:
        return None
    own = {'imap_port': ask_port('Reading port', now.get('imap_port') or 993)}
    own['imap_security'] = ask_security('Reading encryption', now.get('imap_security') if now.get('imap_port') == own['imap_port'] else 'starttls' if own['imap_port'] == 143 else 'ssl')
    if main:
        found['smtp'] = ask_server('Sending (SMTP) server', found['smtp'] or found['imap'], mailboxes.OWN_HOST)
        if not found['smtp']:
            return None
        own['smtp_port'] = found['port'] = ask_port('Sending port', now.get('smtp_port') or found['port'] or 587)
        own['smtp_security'] = ask_security('Sending encryption', now.get('smtp_security') if now.get('smtp_port') == own['smtp_port'] else 'ssl' if own['smtp_port'] == 465 else 'starttls')
    name = typed('Sign-in name [' + (now.get('user') or address) + ']: ', now.get('user') or address)
    own.update({'user': name} if name != address else {})
    certificate = ask_certificate(now.get('certificate', ''))
    own.update({'certificate': certificate} if certificate else {})
    return dict(found, own=own)


def wants_own(state, address, found):
    """Asked about a server that is not one of the big providers', and about any that was given settings of its own before."""
    return can_change(state, address) and bool(found.get('own') or not found['help'] and found['imap'] not in mailboxes.SENDING) and yes(
        '\nDoes this mail server need settings of its own, such as another port, a sign-in name that is not your email\n'
        'address, or a certificate you made yourself? Most do not.', bool(found.get('own')))


def test(state, address, found, secret):
    """Sign in to the reading server, read-only, and for the address of your requests to the sending server too.
    Nothing is sent. Raises errors.Oops saying what went wrong."""
    main, own = is_main(state, address), found.get('own') or {}
    try:
        if not main:
            mailboxes.test_login(found['imap'], own.get('user') or address, secret, own=own)
        else:
            mailboxes.test_login(found['imap'], *inbound.own_login(address, secret, own), main=True, own=own)
            found['port'] = outbound.test_login(found['smtp'], found['port'], outbound.setting('SMTP', 'USER') or own.get('user') or address, secret, own)
    except UnicodeError:
        raise errors.Oops('That password has characters a mail server does not take. An app password is plain letters and digits.') from None


def keep(state, address, found, secret):
    """The test passed: save the password, the servers and the choice."""
    main, own = is_main(state, address), found.get('own') or {}
    if main:
        if secret != in_settings_file():  # that one is there already
            winsys.save_password(secret)
    else:
        mailboxes.save_password(address, secret)

    def act(current):
        mailboxes.set_route(current, address, 'direct')
        if main:
            current['profile']['servers'] = {'for': address, 'imap': found['imap'], 'smtp': found['smtp'], 'port': found['port'], **({'own': own} if own else {})}
            current['password_for'] = address
        else:
            mailboxes.add(current, address, found['imap'], own)
    change(state, act)


def can_change(state, address):
    """Whether other servers can be typed here: not while the settings file or the environment names them."""
    return not (is_main(state, address) and (outbound.own_server('IMAP')[0] or outbound.own_server('SMTP')[0]))


# --- The dashboard: the same, with everything typed on its page --------------------------------------------------------

def page_settings(state, address):
    """What the dashboard shows beside an address: the servers and settings in use (or known), and whether a password is
    saved, never the password. Nothing is looked up online: the page asks for this every time it is drawn."""
    main, known = is_main(state, address), mailboxes.known(mailboxes.domain_of(address))
    saved = outbound.saved_servers(state.get('profile') or {}) if main else mailboxes.readers(state).get(address) or {}
    own, (smtp, port) = saved.get('own') or {}, mailboxes.SENDING.get(known[0], ('', None)) if known else ('', None)
    imap = saved.get('imap' if main else 'host') or (known[0] if known else '')
    out = {'saved': bool(saved_password(state, address)), 'known': bool(imap), 'help': known[1] if known else '', 'google': known == mailboxes.GOOGLE, 'closed': known == mailboxes.CLOSED,
           'fixed': not can_change(state, address), 'imap': imap, 'imap_port': own.get('imap_port') or 993, 'user': own.get('user', ''), 'certificate': bool(own.get('certificate'))}
    out['imap_security'] = own.get('imap_security') or 'ssl'
    if main:
        out.update(smtp=saved.get('smtp') or smtp, smtp_port=own.get('smtp_port') or saved.get('port') or port or 587)
        out['smtp_security'] = own.get('smtp_security') or ('ssl' if out['smtp_port'] == 465 else 'starttls')
    return out


def typed_servers(state, address, found, typed):
    """The server settings typed on the page, checked."""
    main = is_main(state, address)
    if not can_change(state, address):
        raise errors.Oops('Your settings file names the mail servers of this address. Change them there, or take those lines out.')
    text = lambda key: str(typed.get(key) or '').strip()
    found, own = dict(found, help=''), {}
    for kind, words in (('imap', 'Reading (IMAP)'), ('smtp', 'Sending (SMTP)'))[:2 if main else 1]:
        found[kind] = text(kind).lower()
        if not re.fullmatch(mailboxes.OWN_HOST, found[kind]):
            raise errors.Oops('Type the name of the ' + words + ' server, such as ' + kind + '.' + mailboxes.domain_of(address) + '.')
        if not re.fullmatch(r'[0-9]{1,5}', text(kind + '_port')) or not 1 <= int(text(kind + '_port')) <= 65535:
            raise errors.Oops(words + ' port: a number between 1 and 65535.')
        if text(kind + '_security') not in ('ssl', 'starttls'):
            raise errors.Oops(words + ' encryption: ssl or starttls. The program never signs in without encryption.')
        own.update({kind + '_port': int(text(kind + '_port')), kind + '_security': text(kind + '_security')})
    if main:
        found['port'] = own['smtp_port']
    if text('user') and text('user').lower() != address:
        own['user'] = text('user')
    certificate = '' if typed.get('no_certificate') else (found.get('own') or {}).get('certificate', '')
    if text('certificate'):
        try:
            certificate = outbound.certificate_text(base64.b64decode(text('certificate'), validate=True))
        except binascii.Error:
            raise errors.Oops('That certificate file could not be read.') from None
    return dict(found, own={**own, **({'certificate': certificate} if certificate else {})})


def save_typed(given):
    """Test what was typed on the dashboard for one address, and save it when it works: {'address', 'password', 'servers',
    'lookup'}. An empty password means the saved one; without 'servers', those in use or known are kept."""
    address, state = str(given.get('address') or '').strip().lower(), storage.load()
    if address not in mailboxes.own_addresses(state):
        raise errors.Oops('That is not one of your addresses. Add it above and press Save my details first.')
    if mailboxes.known(mailboxes.domain_of(address)) == mailboxes.CLOSED:
        raise errors.Oops(mailboxes.CLOSED[1])
    secret = winsys.without_gaps(str(given.get('password') or '')) or saved_password(state, address)
    if not secret:
        raise errors.Oops('Type the password first.')
    if re.search(r'[\x00-\x1f\x7f]', secret):
        raise errors.Oops('That password has characters a mail server does not take.')
    main, domain = is_main(state, address), mailboxes.domain_of(address)
    if given.get('servers'):
        now = outbound.own_settings(state['profile']) if main else (mailboxes.readers(state).get(address) or {}).get('own') or {}
        found = typed_servers(state, address, {'own': now}, given['servers'])
    else:
        found = found_servers(state, address)
        if given.get('lookup') and not found['help'] and not (found['imap'] and (found['smtp'] or not main)):
            listed = mailboxes.directory_servers(domain)
            found['imap'] = found['imap'] or listed['imap']
            if not found['smtp']:
                found.update(smtp=listed['smtp'], port=listed['port'])
        if not found['imap'] or main and not found['smtp']:
            raise errors.Oops(found['help'] or 'The program does not know the mail server of ' + domain + '. Open Server settings and fill it in: your provider\'s help pages list it.')
    instead = ' You can also choose the Mozilla Thunderbird Add-on for this address.' if storage.windows() else ''
    try:
        test(None, address, found, secret)
    except errors.Oops as problem:
        raise errors.Oops('It did not work, so nothing was changed. ' + str(problem) + instead) from None
    keep(None, address, found, secret)
    print('It works. ' + address + (' sends your letters and gets the replies.' if main else ' is read. Nothing is ever sent from it.'))
    if not storage.windows():
        print('The password is in a file that only you can open. It is not encrypted.')
    if main and in_settings_file() and secret != in_settings_file():
        print('But the FDB_SMTP_PASS line in your settings file is used before it. Take that line out, so that the new one counts.')


GOOGLE_STEPS = ('  1. Sign in to that Google account in your browser.\n'
                '  2. Turn on 2-Step Verification:  https://myaccount.google.com/signinoptions/twosv\n'
                '  3. Create an app password:       https://myaccount.google.com/apppasswords\n'
                '     Name it ' + winsys.APP_NAME + ' and copy the 16-letter code it shows.')


def app_password(state, address, server=''):
    """Set an address up with an app password: the servers, the password, a test, and Thunderbird when it fails.
    Returns 'direct', 'thunderbird' (you chose it instead), or None: left as it was."""
    main = is_main(state, address)
    print('\nAn app password is a code you make in your email account\'s security settings, just for this program. It is not\n'
          'your normal password. Gmail is the only provider known to work so far, but you can try one for any address.')
    found = servers(state, address, server)
    if found and not found.get('asked'):
        found = own_settings(state, address, found) if wants_own(state, address, found) else dict(found, own={})
    secret = saved_password(state, address) if found else None
    if secret and secret != in_settings_file() and yes('An app password is already saved for ' + address + '. Replace it?', False):
        secret = None
    tried = ''
    while found:
        if not secret:
            if found['imap'] == mailboxes.GOOGLE[0]:
                print(GOOGLE_STEPS)
            elif not found['help']:
                print(mailboxes.ASK_PROVIDER if not found.get('own') else 'Use the password of your mailbox on that server, or an app password if it has them.')
            print('Paste it below (right-click pastes). Nothing shows as you type; that is normal. It is saved encrypted, so only\n'
                  'your Windows account on this PC can read it. No app password? Just press Enter.' if storage.windows() else
                  'Paste it below. Nothing shows as you type; that is normal. It is saved in a file that only your user account can\n'
                  'open, but not encrypted. No app password? Just press Enter.')
            secret = winsys.without_gaps(typed('App password for ' + address + (' (Enter for the one you just tried)' if tried else '') + ': ', secret=True)) or tried
        if secret:
            print('Testing it: signing in to ' + found['imap'] + (' and ' + found['smtp'] if main else '') + '. Nothing is sent or changed...')
            try:
                test(state, address, found, secret)
            except errors.Oops as problem:
                print('\nThe app password did not work for ' + address + '.\n' + str(problem))
            else:
                keep(state, address, found, secret)
                print('It works. ' + address + (' sends and reads with its app password.' if main else ' is read with its app password. Nothing is ever sent from it.'))
                if main and in_settings_file() and secret != in_settings_file():
                    print('But the FDB_SMTP_PASS line in your settings file is used before it. Take that line out, so that the new one counts.')
                return 'direct'
            tried, secret = secret, None
        else:
            print('\nNo app password was typed.')
        if not storage.windows():
            if not yes('Try again?', False):
                print('No app password is set up yet. When you have one: python3 anti_data_broker.py mailbox ' + address)
                return None
            if can_change(state, address) and yes('Change the server settings first?', False):
                found = own_settings(state, address, found)
            else:
                tried = ''
            continue
        leave = '4' if can_change(state, address) else '3'
        print('\nThe Mozilla Thunderbird Add-on can do this instead, and needs no app password.\n'
              '  1. Use the Mozilla Thunderbird Add-on for ' + address + '\n  2. Try an app password again'
              + ('\n  3. Change the server settings' if can_change(state, address) else '') + '\n  ' + leave + '. Leave it as it was')
        answer = ''
        while answer not in ('1', '2', '3', leave):
            answer = typed('Type a number from 1 to ' + leave + ', or press Enter for 1: ', '1')
        if answer == leave:
            print('Nothing was changed. ' + address + ' is set to be reached this way: ' + mailboxes.way(look(state), address) + '.')
            return None
        if answer == '1':
            break
        if answer == '3':
            found = own_settings(state, address, found)
        else:
            tried = ''
    return use_thunderbird(state, address)


def use_thunderbird(state, address):
    change(state, lambda current: mailboxes.set_route(current, address, 'thunderbird'))
    return 'thunderbird'


def set_up(state, address, how='', server=''):
    """Choose (unless `how` says) and set up one address. Returns 'direct', 'thunderbird', or None when left as it was."""
    if not server and mailboxes.known(mailboxes.domain_of(address)) == mailboxes.CLOSED:
        print('\n' + address + ': ' + mailboxes.CLOSED[1])
        return None
    how = how or choose(state, address)
    return app_password(state, address, server) if how == 'direct' else use_thunderbird(state, address)


SECOND_PERSON = 'For a second person on this PC, use a Windows account of their own, or choose App Password for every address here.'


def may_connect():
    """Whether Thunderbird may be connected to this copy: yes, unless another copy has it and you do not say so."""
    other = tbridge.other_copy()
    if not other:
        return True
    print('\n' + tbridge.taken_by(other) + '\n' + SECOND_PERSON)
    if not sys.stdin or not sys.stdin.isatty():  # a dashboard button started this: there is nobody to ask
        print(tbridge.TAKE_IT)
        return False
    if yes('Connect Thunderbird to this copy instead? The other copy then cannot use it', False):
        print('If Thunderbird is open, close it completely and open it again: it stays connected to the other copy until then.')
        return True
    print('Nothing was changed in Thunderbird: the other copy keeps it.')
    return False


def thunderbird_steps(state, address):
    """After an address was given to Thunderbird outside Setup: what is left to do there, once."""
    if not may_connect():
        return
    tbridge.register()
    xpi, main, known = tbridge.build_xpi(), is_main(state, address), mailboxes.known(mailboxes.domain_of(address))
    tbmail.poke()  # an add-on already there learns of it now
    print('\n' + address + ' now ' + ('sends and reads' if main else 'is read') + ' through the Mozilla Thunderbird Add-on.')
    if address not in ((look(state).get('thunderbird') or {}).get('accounts') or []):
        print('To finish, once:\n'
              '  1. In Thunderbird 153 or later (free, from https://www.thunderbird.net), add ' + address + ': Account Settings, then\n'
              '     Add Mail Account. It signs in with ' + ('Google\'s' if known == mailboxes.GOOGLE else 'your provider\'s') + ' own window.\n' + tbridge.JUNK_STEP +
              '  2. Install the add-on if it is not there yet (or to update it): Add-ons Manager, the gear, Install Add-on From File:\n     ' + str(xpi) + '\n'
              + ('  3. On the page the add-on opens in Thunderbird, press Allow sending: your letters go out there.\n' if main else '') +
              '  ' + ('4' if main else '3') + '. Restart Thunderbird. The dashboard, in "Your info and Settings", then says the add-on is connected.')
    if known == mailboxes.PROTON:
        print(mailboxes.PROTON[1])
    if main:
        print('Then run "tbtest" to send a test letter to yourself through it.')


def offer(state, address):
    """Whether to read one of your other addresses, and how. Read only."""
    print('')
    if yes('Read replies sent to ' + address + '?', mailboxes.route(look(state), address) != 'none'):
        return set_up(state, address)
    change(state, lambda current: mailboxes.set_route(current, address, 'none'))
    print(address + ' is not read.')
    return None


NEW = []  # addresses that came new when your details were saved: asked about once the command lets go of your records


def main_to_thunderbird():
    """After the dashboard saved another sending address that goes through Thunderbird: what is left to do there."""
    new, NEW[:] = list(NEW), []
    for address in new:
        thunderbird_steps(None, address)


def follow_up():
    """After "setup" on its own: how to reach each new address, and each whose app password is not on this computer. The
    others are listed, and gone over again if you want."""
    new, NEW[:] = list(NEW), []
    state = storage.load()
    lost = [address for address in mailboxes.own_addresses(state) if address not in new and missing(state, address)]
    fine = [address for address in mailboxes.own_addresses(state) if address not in new + lost]
    for address in new:
        ask_again(address)
    for address in lost:
        print('\nNo app password is saved on this computer for ' + address + ', so it cannot ' + ('send your letters or read the replies.' if is_main(None, address) else 'be read.'))
        if yes('Set it up now?') and set_up(None, address) == 'thunderbird':
            thunderbird_steps(None, address)
    if fine:
        print('\nYour email settings:\n' + '\n'.join('  ' + address + ': ' + ('sends and reads ' if is_main(None, address) and mailboxes.reached(state, address) != 'none' else '')
                                                      + mailboxes.way(state, address) for address in fine))
        if yes('Change any of these?', False):
            for address in fine:
                ask_again(address)


def ask_again(address):
    if (set_up(None, address) if is_main(None, address) else offer(None, address)) == 'thunderbird':
        thunderbird_steps(None, address)
