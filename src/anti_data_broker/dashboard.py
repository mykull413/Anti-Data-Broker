"""The dashboard: one page in your browser with where everything stands and a button for every command.

It is a small web server on this computer only (127.0.0.1), reachable by nothing else on the network. Every request
to it must carry a random key made when it starts, so a website you visit cannot press its buttons for you. The
buttons run the same commands as the command line, one at a time; the ones that need you to type (setup, the
menu) open in a console window of their own."""

import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from . import VERSION, addresses, clock, commands, errors, extension, formcheck, formfill, formwatch, history, keep, laws, mailboxes, mailopen, mailsetup, manage, person, records, replies, roster, rounds, storage, tbridge, templates, tracker, updater, winsys


PACKAGE_PARENT = Path(__file__).resolve().parent.parent  # the folder that holds the anti_data_broker package
PROJECT = PACKAGE_PARENT.parent if (PACKAGE_PARENT.parent / 'anti_data_broker.py').is_file() else Path.home()
RUN_TIMEOUT = 900  # seconds; a long send can take a while, at two seconds an email

# What the buttons may run, and what each one takes. Nothing else is ever run.
INT, TEXT, REF, FLAG = 'int', 'text', 'ref', 'flag'
COMMANDS = {
    'status': {}, 'extension': {}, 'inbox': {}, 'saved': {}, 'chase': {}, 'more': {}, 'brokers': {},
    'letters': {'limit': INT, 'match': TEXT},
    'send': {'limit': INT},
    'auto': {'limit': INT, 'send': FLAG, 'inbox': FLAG},
    'forms': {'limit': INT},
    'sent': {'ref': REF}, 'noid': {'ref': REF, 'address': TEXT}, 'notmine': {'ref': REF, 'address': TEXT}, 'checkform': {'ref': REF}, 'confirmed': {'ref': REF}, 'expired': {'ref': REF}, 'opened': {'ref': REF},
    'ignore': {'ref': REF, 'text': TEXT}, 'unignore': {'text': TEXT}, 'stranger': {'key': TEXT, 'answer': TEXT}, 'link': {'ref': REF, 'address': TEXT, 'undo': FLAG},
    'skip': {'text': TEXT, 'undo': FLAG},
    'business': {'switch': TEXT}, 'registered': {'switch': TEXT}, 'reask': {'days': INT}, 'update': {'switch': TEXT}, 'openmail': {'program': TEXT},
    'add': {'name': TEXT, 'email': TEXT, 'website': TEXT},
    'theirs': {'ref': REF, 'number': TEXT},
    'reply': {'ref': REF, 'text': TEXT},  # this and 'saved' have no button for now: replies are read from the mailbox
    'again': {'ref': REF, 'address': TEXT}, 'undo': {'text': TEXT},
    'broken': {'ref': REF, 'address': TEXT, 'blocked': FLAG}, 'notlisted': {'ref': REF}, 'refuses': {'ref': REF, 'undo': FLAG}, 'unreachable': {'ref': REF, 'undo': FLAG},
    'message': {'ref': REF, 'said': TEXT}, 'pagedeleted': {'ref': REF}, 'redo': {'ref': REF}, 'each': {'ref': REF},
    'setstatus': {'ref': REF, 'status': TEXT, 'email': TEXT, 'fresh': FLAG, 'keep': FLAG}, 'toform': {'ref': REF, 'email': TEXT},
    'formlink': {'ref': REF, 'url': TEXT}, 'newemail': {'ref': REF, 'address': TEXT},
    'use': {'detail': TEXT, 'where': TEXT, 'on': TEXT},
    'mailbox': {'address': TEXT, 'how': TEXT},
    'thunderbird-here': {}, 'details': {}, 'mail-password': {}, 'schedule': {'at': TEXT, 'limit': INT, 'switch': TEXT},
}
WINDOWS = {'setup': ['setup'], 'menu': []}  # these need you at the keyboard


def arguments(command, given):
    """The command line for one button, from what the page sent. Refuses anything not on the list."""
    if command not in COMMANDS:
        raise errors.Oops('Not a dashboard command: ' + str(command)[:40])
    takes, given = COMMANDS[command], dict(given or {})
    value = {}
    for key, kind in takes.items():
        raw = given.get(key)
        if raw in (None, '', False):
            continue
        if kind == INT:
            try:
                value[key] = str(max(1, min(500, int(raw))))
            except (TypeError, ValueError):
                raise errors.Oops(key + ' must be a number.') from None
        elif kind == FLAG:
            value[key] = bool(raw)
        elif kind == REF:
            ref = str(raw).strip().lower()
            if not ref.startswith('req-') or not all(c in '0123456789abcdef' for c in ref[4:]) or len(ref) != 12:
                raise errors.Oops('That is not a request reference (req-1a2b3c4d).')
            value[key] = ref
        else:
            value[key] = ' '.join(str(raw).split()) if key != 'text' or command != 'reply' else str(raw)
            if len(value[key]) > (200000 if command == 'reply' else 300):
                raise errors.Oops(key + ' is too long.')
    if command == 'theirs':
        if 'ref' not in value or not value.get('number'):
            raise errors.Oops('Give the reference and their number.')
        return ['list', '--theirs', value['ref'], value['number']]
    if command == 'use':
        if value.get('detail') not in dict(person.DETAILS) or value.get('where') not in person.PLACES_USED or value.get('on') not in ('on', 'off'):
            raise errors.Oops('Choose a detail, letters or forms, and on or off.')
        return ['use', value['detail'], value['where'], value['on']]
    if command == 'mailbox':  # only this way: an app password comes with mail-password, off the command line
        if not value.get('address') or value['address'].startswith('-') or value.get('how') not in ('thunderbird', 'none'):
            raise errors.Oops('Choose one of your addresses and how to reach it.')
        return ['mailbox', value['address'], value['how']]
    if command == 'schedule':
        if value.get('switch') in ('on', 'off'):
            return ['schedule', value['switch']]
        if not re.fullmatch(r'\d\d:\d\d(?:,\d\d:\d\d)*', value.get('at', '')) or 'limit' not in value:
            raise errors.Oops('Give the times and the most new letters per run.')
        return ['schedule', value['at'], value['limit']]
    if command == 'update':
        if value.get('switch', '') not in ('', 'check', 'on', 'off', 'lists-on', 'lists-off'):
            raise errors.Oops('Update: check, on, off, lists-on or lists-off.')
        return ['update'] + ([value['switch']] if value.get('switch') else [])
    if command == 'openmail':
        if value.get('program') not in dict(mailopen.choices()):
            raise errors.Oops('Pick what opens your emails from the list.')
        return ['openmail', value['program']]
    if command == 'reask':
        if 'days' not in value:
            raise errors.Oops('Give the number of days.')
        return ['reask', value['days']]
    if command in ('business', 'registered'):
        if value.get('switch') not in ('on', 'off'):
            raise errors.Oops({'business': 'Work-contact sellers', 'registered': 'Registered brokers only'}[command] + ': on or off.')
        return [command, value['switch']]
    if command == 'add':
        if not value.get('name'):
            raise errors.Oops('A broker needs a name.')
        return ['add', value['name'], value.get('email', '')] + ([value['website']] if value.get('website') else [])
    if command in ('sent', 'noid', 'notmine', 'checkform', 'confirmed', 'expired', 'opened', 'broken', 'notlisted', 'refuses', 'unreachable', 'pagedeleted', 'redo', 'each') and 'ref' not in value:
        raise errors.Oops('Pick a request first.')
    if command in ('setstatus', 'toform'):
        if 'ref' not in value or command == 'setstatus' and value.get('status') not in manage.STATUSES:
            raise errors.Oops('Pick a request and its status.' if command == 'setstatus' else 'Pick a request first.')
        if value.get('email', '').startswith('-'):
            raise errors.Oops('Pick one of your email addresses.')
        return [command, value['ref']] + ([value['status']] if command == 'setstatus' else []) + (['--email', value['email']] if value.get('email') else []) + [
            '--' + key for key in ('fresh', 'keep') if value.get(key)]
    if command in ('formlink', 'newemail'):
        given = value.get('url' if command == 'formlink' else 'address', '')
        if 'ref' not in value or not given or given.startswith('-'):
            raise errors.Oops('Type the address of their form.' if command == 'formlink' else 'Type their privacy email address.')
        return [command, value['ref'], given]
    if command == 'message':
        if 'ref' not in value or value.get('said') not in tracker.MESSAGE_SAID:
            raise errors.Oops('Pick a request and what the message said.')
        return ['message', value['ref'], value['said']]
    if command == 'again':
        if 'ref' not in value:
            raise errors.Oops('Pick a request first.')
        return ['again', value['ref']] + ([value['address']] if value.get('address') else [])
    if command == 'undo':
        if not re.fullmatch(r'[0-9a-f]{8}', value.get('text', '')):
            raise errors.Oops('Pick a change to undo.')
        return ['undo', value['text']]
    if command == 'unignore':
        if not value.get('text'):
            raise errors.Oops('Say which broker.')
        return ['ignore', value['text'], '--undo']
    if command == 'stranger':
        if not re.fullmatch(r'[0-9a-f]{12}', value.get('key', '')) or value.get('answer') not in ('theirs', 'not'):
            raise errors.Oops('Pick an email and say whether it is theirs.')
        return ['stranger', value['key'], value['answer']]
    if command == 'link':
        if 'ref' not in value:
            raise errors.Oops('Pick the broker the email is from.')
        if not re.fullmatch(r'[^\s-]\S*', value.get('address', '')):
            raise errors.Oops('Type the address the email came from.')
        return ['link', value['address'], value['ref']] + (['--undo'] if value.get('undo') else [])
    if command == 'ignore':  # a request's broker, or one picked from the list by its key
        which = value.get('ref') or value.get('text', '')
        if not which or which.startswith('-'):
            raise errors.Oops('Pick a request or a broker first.')
        return ['ignore', which]
    if command == 'skip' and not value.get('text'):
        raise errors.Oops('Type part of the broker names to skip.')
    line = [command]
    for key, kind in takes.items():
        if key not in value or command == 'reply':
            continue
        if kind == FLAG:
            line.append('--' + key)
        elif kind == INT or (command == 'letters' and key == 'match'):
            line += ['--' + key, value[key]]
        else:
            line.append(value[key])
    return line


LAUNCHER = PACKAGE_PARENT.parent / 'anti_data_broker.py'
NO_WINDOW = 0x08000000 if os.name == 'nt' else 0  # a button's command runs out of sight; its output comes back here


def tool_command(line, console=False):
    """How to start the tool itself with these words: the same Python, the same copy of the code. Through the
    launcher where there is one: it finds the code by itself, on any Python (the one in the program folder ignores
    PYTHONPATH). `console`: python.exe, for a window someone types in, even when the dashboard runs windowless."""
    here = Path(sys.executable)
    python = here.with_name('python.exe') if console and here.name.lower() == 'pythonw.exe' and here.with_name('python.exe').is_file() else here
    return [str(python)] + ([str(LAUNCHER)] if LAUNCHER.is_file() else ['-m', 'anti_data_broker']) + list(line)


def child_env():
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
    env['PYTHONPATH'] = str(PACKAGE_PARENT) + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    return env


running = threading.Lock()
DAILY = {'run': None, 'looked': False}  # the daily task's time and limit: asking Windows is slow, so it is asked once, and after a change


# Each dashboard tab holds one connection open for as long as it is there. 'open' counts them; 'since' is when a tab was
# last there or on its way (None until the first one: a browser can be slow to start).
TABS = {'open': 0, 'since': None}
tabs = threading.Lock()
TAB_GONE = 15  # seconds with no tab before the dashboard stops: a reload, or its shortcut, takes less


def tab_here(change=0):
    """A tab opened (1), closed (-1), or asked for something (0)."""
    with tabs:
        TABS['open'] += change
        if change or TABS['since'] is not None:
            TABS['since'] = time.monotonic()


def nobody_here():
    """True when every tab has been closed for a while and no button's work is still running."""
    with tabs:
        return TABS['since'] is not None and not TABS['open'] and time.monotonic() - TABS['since'] >= TAB_GONE and not running.locked()


def stop_when_left(server, every=1):
    """Closing the last tab, its window or the browser stops the dashboard, so it isn't left running out of sight."""
    while not nobody_here():
        time.sleep(every)
    server.shutdown()


def look_up_daily():
    try:
        DAILY.update(run=winsys.daily_run(), looked=True)
    except (OSError, subprocess.SubprocessError):
        DAILY.update(run=None, looked=True)


def details_given(given):
    """What the page sent to save in your details, as the text the command reads."""
    changed = {key: value for key, value in dict(given or {}).items() if key in commands.EDITABLE}
    if not changed:
        raise errors.Oops('Nothing was changed.')
    if any(not isinstance(value, bool if key == 'reply_only' else str) or len(str(value)) > 2000 for key, value in changed.items()):
        raise errors.Oops('Those details could not be read.')
    return json.dumps(changed)


def password_given(given):
    """An app password and its mail servers, as typed on the page, for the command that tests and saves them. Like your
    details it is handed over unseen, never on the command line."""
    given = {key: value for key, value in dict(given or {}).items() if key in ('address', 'password', 'servers', 'lookup')}
    if not isinstance(given.get('address'), str) or not isinstance(given.get('password', ''), str) or len(given.get('password', '')) > 500 or not isinstance(given.get('servers') or {}, dict):
        raise errors.Oops('That password could not be read.')
    return json.dumps(given)


def through_thunderbird(main=False):
    """Your address for requests (main) or any of yours goes through Thunderbird, which needs no password here."""
    try:
        state = storage.load()
    except Exception:
        return False
    return mailboxes.main_via_thunderbird(state) if main else bool(mailboxes.via_thunderbird(state))


def take_up_password():
    """An app password saved since this dashboard started is used from now on, without starting it again."""
    winsys.with_saved_password()


SAVE_ONE = 'Type it in "Your info and Settings", under '


def other_password():
    """What to do when the only saved password is that of the address that sent before, or ''."""
    return ('The saved one belongs to the address your letters went out from before. Type the new one beside your new address, in "Your info and Settings".'
            if winsys.for_another_address() else '')


def run(command, given, runner=subprocess.run):
    """Run one button's command and return what it printed. One at a time: the tool keeps a lock of its own as well."""
    line = arguments(command, given)
    given = dict(given or {})
    take_up_password()
    if command == 'send' or command == 'auto' and given.get('send'):
        if not os.environ.get('FDB_SMTP_PASS') and not through_thunderbird(main=True):
            raise errors.Oops('No app password in this dashboard, so it cannot send. ' + (other_password() or (
                              'Start the dashboard with its shortcut on your desktop, which reads your saved password, or let the daily run send.'
                              if storage.windows() else SAVE_ONE + mailboxes.main_address(storage.load()))))
    if command == 'inbox' or command == 'auto' and given.get('inbox'):
        if not os.environ.get('FDB_SMTP_PASS') and not through_thunderbird():
            raise errors.Oops('No app password in this dashboard, so it cannot read your mailbox. ' + (other_password() or (
                              'Start it with its shortcut.' if storage.windows() else SAVE_ONE + mailboxes.main_address(storage.load()))))
    reply_file = None
    typed = {'input': details_given(given)} if command == 'details' else {'input': password_given(given)} if command == 'mail-password' else {'stdin': subprocess.DEVNULL}
    env = child_env()
    if command == 'mail-password' and env.get('FDB_SMTP_PASS') == winsys.LOADED:
        env.pop('FDB_SMTP_PASS', None)  # the saved one, taken up above: not a setting of yours that goes before it
    if command == 'reply':
        text = str((given or {}).get('text') or '')
        if not text.strip():
            raise errors.Oops('Paste the broker\'s reply first.')
        handle, reply_file = tempfile.mkstemp(prefix='reply-', suffix='.txt', dir=str(storage.home()))
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            out.write(text)
        line = ['reply'] + ([arguments('sent', {'ref': given['ref']})[1]] if given.get('ref') else []) + [reply_file]  # a bad reference is refused here
    if not running.acquire(timeout=1):
        raise errors.Oops('Another button is still at work. Wait for it to finish.')
    started = time.strftime('%Y-%m-%dT%H:%M:%S')
    try:
        done = runner(tool_command(line), cwd=str(PROJECT), env=env, **typed, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT, timeout=RUN_TIMEOUT, encoding='utf-8', errors='replace', creationflags=NO_WINDOW)
        output = (done.stdout or '').strip() or '(nothing printed)'
        if command == 'schedule':
            look_up_daily()
        if command == 'mail-password':
            take_up_password()
        if command == 'auto':  # Run daily task now does what the scheduled run does, the update check included
            said = updater.after_run()
            output += ('\n\n' + said) if said else ''
            log_run(started, line, output, 'exit code ' + str(done.returncode))
        return {'command': ' '.join(line[:1] + [w for w in line[1:] if w != reply_file]), 'code': done.returncode, 'output': output}
    except subprocess.TimeoutExpired:
        output = 'It took longer than ' + str(RUN_TIMEOUT // 60) + ' minutes and was stopped. Whatever it finished is recorded.'
        if command == 'auto':
            log_run(started, line, output, 'stopped')
        return {'command': line[0], 'code': 1, 'output': output}
    finally:
        running.release()
        if reply_file:
            try:
                os.remove(reply_file)
            except OSError:
                pass


def log_run(started, line, output, ended):
    """Run daily task now goes in the daily run's log, as the scheduled run does."""
    try:
        with open(storage.daily_log(), 'a', encoding='utf-8') as out:
            out.write('==== ' + started + '  ' + ' '.join(line) + '\n' + output + '\n==== ' + ended + '\n')
    except OSError:  # the run itself is done, and its output is on the page
        pass


def open_window(name):
    """Start an interactive command in a console window of its own, in the project folder."""
    if name not in WINDOWS:
        raise errors.Oops('Not a dashboard window: ' + str(name)[:40])
    line = list(WINDOWS[name])
    words = ' '.join(line)
    if os.name != 'nt':
        return {'command': name, 'code': 0, 'output': 'Run this in a terminal: python3 anti_data_broker.py ' + words}
    script = ('$env:PYTHONPATH = ' + ps_quote(str(PACKAGE_PARENT)) + '; Set-Location -LiteralPath ' + ps_quote(str(PROJECT)) + '; & '
              + ' '.join(ps_quote(part) for part in tool_command(line, console=True)))
    subprocess.Popen(['powershell.exe', '-NoExit', '-NoProfile', '-Command', script], cwd=str(PROJECT), creationflags=subprocess.CREATE_NEW_CONSOLE)
    return {'command': name, 'code': 0, 'output': 'Opened in a new window: ' + (words or 'the menu') + '. Come back here and press Refresh when you are done.'}


def ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def open_page(name):  # no button for now: see pages.HAND_PAGES
    if name not in ('send.html', 'forms.html'):
        raise errors.Oops('Not a page of the tool: ' + str(name)[:40])
    page = storage.home() / 'outbox' / name
    if not page.exists():
        raise errors.Oops('That page has not been written yet. Press Write new letters first.')
    webbrowser.open(page.resolve().as_uri())
    return {'command': 'open ' + name, 'code': 0, 'output': 'Opened ' + name + ' in your browser.'}


def next_run():
    """When Task Scheduler runs the daily task next, or why it will not."""
    if os.name != 'nt' or not shutil.which('schtasks'):
        return ''
    try:
        mine = winsys.my_tasks()
    except (OSError, subprocess.SubprocessError):
        return ''
    for name in mine:
        try:
            found = subprocess.run(['schtasks', '/Query', '/TN', name, '/FO', 'LIST'], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace', timeout=10,
                                   creationflags=NO_WINDOW)  # no console may flash up
        except (OSError, subprocess.SubprocessError):
            return ''
        if found.returncode == 0:
            break
    else:
        return 'No daily task. Run Setup to create one.'
    lines = {}
    for line in found.stdout.splitlines():  # a task with several times is listed once for each: the first one is the next
        if ':' in line:
            lines.setdefault(*line.split(':', 1))
    status = lines.get('Status', '').strip()
    if status == 'Disabled':
        return 'Off. Turn it on in the dashboard, under Your info and Settings.'
    return (lines.get('Next Run Time', '').strip() + (' (' + status + ')' if status and status != 'Ready' else '')).strip()


def latest_log(lines=60):
    """The newest run in the newest log; the runs before it stay in the file."""
    folder = storage.home() / 'logs'
    logs = sorted(folder.glob('auto-*.log')) if folder.is_dir() else []
    if not logs:
        return {'name': '', 'text': ''}
    raw = logs[-1].read_bytes()
    text = raw.decode('utf-16', 'replace') if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else raw.decode('utf-8-sig', 'replace')
    shown = text.replace('\x00', '').splitlines()
    starts = [n for n, line in enumerate(shown) if re.match(r'==== \d{4}-\d\d-\d\dT', line)]
    return {'name': logs[-1].name, 'text': '\n'.join(shown[starts[-1] if starts else 0:][-lines:])}


def what_to_send(state, request):
    """The button that sends what they ask for, and exactly what goes: {'label', 'what'}; None where there is nothing to send."""
    keys, mine = tracker.can_send(state, request), person.used_in(state.get('profile') or {}, 'letters')
    said = [person.ONLY_WHEN_ASKED[key] + ' (' + (templates.postal(mine) if key == 'street' else mine[key]) + ')' for key in keys]
    return {'label': SEND_WORDS['_'.join(keys)], 'what': ' and '.join(said)} if keys else None


def your_info(profile):
    """Your details for the Your info box: each one saved, and whether it goes into letters and into forms."""
    rows = [{'key': 'name', 'label': 'Name', 'value': profile.get('name', ''), 'fixed': True},
            {'key': 'email', 'label': 'Sends from', 'value': profile.get('email', ''), 'fixed': True}]
    for key, label in person.DETAILS:
        rows.append({'key': key, 'label': label, 'value': profile.get(key, ''), 'letters': person.uses(profile, key, 'letters'), 'forms': person.uses(profile, key, 'forms'),
                     'locked': key == 'email2' and bool(profile.get('reply_only'))})
    return rows


def your_choices(profile):
    """The other choices beside your details: whose law your letters use, and how your addresses are given."""
    return {'place': profile.get('place', ''), 'places': [[key, value[0]] for key, value in laws.PLACES.items()], 'reply_only': bool(profile.get('reply_only')),
            'alias_domain': profile.get('alias_domain', ''), 'alias': bool(profile.get('alias_domain') or os.environ.get('FDB_ADVANCED'))}


def copy_values(profile):
    """What the copy buttons beside a form give you, in the order forms ask for it."""
    if not profile:
        return []
    values, middle = formfill.bookmark_values(profile)
    pairs = [('Full name', values['name']), ('First', values['first']), ('Middle', middle), ('Last', values['last'])]
    pairs += [('Email' if n == 0 else 'Email ' + str(n + 1), e) for n, e in enumerate(person.lookup_emails(person.used_in(profile, 'forms')))]
    pairs += [('Street', values['street address']), ('City', values['city']), ('State', values['region']), ('ZIP', values['postal code']),
              ('Country', values['country']), ('Phone', values['phone number']), ('Birthday', values['date of birth']), ('Advertising ID', values['advertising ID'])]
    return [[label, value] for label, value in pairs if value]


# One line on what each request status means, for the dropdown under a row.
STATE_NOTES = {
    'draft': 'The letter is written and goes out with the next send (the daily run, or Send waiting letters).',
    'form': 'They take requests only through their own form. It is waiting in the Form Submission Tool.',
    'form_waiting': 'They take requests only through their own form. It is waiting in the Form Submission Tool.',
    'verify_email': 'They sent a "confirm your email" link or code to one of your addresses. It is waiting in the Email Confirmation Tool. The program never clicks links for you.',
    'message': 'They left a message about your request in their own portal. It is waiting in the Message Tool: open it, read it, then press what it said.',
    'sent': 'Your request went out. They have until the due date to answer; the tool chases them if they go quiet.',
    'acknowledged': 'They confirmed they got it, but have not said it is done. The deadline still runs.',
    'answered': 'They made an excuse, such as asking for ID, and the tool answered it. Waiting for them again.',
    'answer_waiting': 'The tool wrote an answer to their reply. It goes out with the next send.',
    'refused': 'They refused even after the tool answered back. A final notice gives them 7 days; after that they move to Refused to Delete.',
    'opted_out': 'They did not delete you, but they say they opted you out: your data should no longer be sold or shared, though they may keep it. The program sends them nothing more and waits for nothing. To try them again, such as after a new law in your state, press Manage.',
    'wont_delete': 'They refuse to delete you: because of the state you live in, or by refusing twice and letting the final notice run out. You can complain about them: open Filing a Complaint, above the list, to see how. The program sends them nothing more and waits for nothing. To try them again, press Manage.',
    'bounced': 'The email to them bounced, so the address no longer works. The next inbox check looks on their website for another address or a form, so there is nothing for you to do yet.',
    'unreachable': 'No known address or form of theirs works, so there is nothing for you to do. Their website is looked at again each month.',
    'done': 'They say your data is deleted. The tool asks again later, because brokers buy the same data again. Program settings has the number of days.',
    'no_record': 'They say they hold nothing on you. The tool asks again later, in case that changes. Program settings has the number of days.',
    'id_wall': 'Their only way to opt out wants a photo ID and there is no email to write to. Complain to the regulator.',
    'late': 'Their deadline has passed and it is not settled. The next daily run writes them one reminder, or press Chase late brokers.',
    'reminded': 'Their deadline has passed, and they get one reminder. If it is not settled within 14 days of when the reminder went, they move to Refused to Delete, where you can complain about them.',
    'silent': 'They never finished your request, even after a reminder. You can complain about them: open Filing a Complaint, above the list, to see how. If they still write, the request opens again by itself. To send them another reminder, press Manage, then Try Them Again.',
    'ignored': 'You chose to ignore this broker: the program sends it nothing and leaves its replies alone. Unignore it from the Ignored box.',
}


# The Status column says it the way the boxes at the top do, one at a time.
STATUS_WORDS = {'verify_email': 'Confirmation', 'message': 'Message to Read', 'sent': 'Sent; Waiting', 'late': 'Overdue', 'draft': 'Letter to Send', 'answer_waiting': 'Reply to Send', 'form': 'Form',
                'form_waiting': 'Form', 'id_wall': 'Form wants ID', 'acknowledged': 'Answered; "Received"', 'answered': 'Answered; Gave Excuse',
                'done': 'Answered; "Data Deleted"', 'no_record': 'Answered; "No Data"', 'refused': 'Refused Twice', 'wont_delete': 'Refused to Delete', 'bounced': "Can't Be Reached", 'unreachable': "Can't Be Reached", 'ignored': 'Ignored'}


ASK_WORDS = {'wants_ad_id': ' (wants your ad ID)', 'wants_work': ' (wants your work details)',
             'wants_street': ' (wants your street address)', 'wants_phone': ' (wants your phone number)', 'wants_street_phone': ' (wants your address and phone)'}
SEND_WORDS = {'ad_id': 'Send My Ad ID', 'street': 'Send My Street Address', 'phone': 'Send My Phone Number', 'street_phone': 'Send My Address and Phone'}


REACH_WORDS = {'new': ' (New Address Found)', 'look': ' (Checking Website)', 'end': ' (Dead End)'}


def reach(row):
    """How things stand with a broker that can't be reached: 'new' has another address to write to, 'look' waits for the
    next inbox check to look on their website, 'end' has nothing left to try. '' for any other."""
    if row['state'] == 'unreachable':
        return 'end'
    if row['state'] != 'bounced':
        return ''
    return 'new' if row.get('better') or row.get('to') and row.get('dead_all') and not row.get('dead') else 'look'


def status_words(row):
    """The Status column's words for a request row."""
    key = 'late' if row['overdue'] else 'form_waiting' if row['form_waiting'] else row['state']
    over, count = row.get('emails_done') or (0, 0)
    more = '' if count < 2 else ' (' + row['place'] + ')' if row['place'] and row['state'] in ('form', 'verify_email', 'message') else ' (' + str(over) + ' of ' + str(count) + ' emails done)' if row['state'] in ('sent', 'acknowledged', 'answered') else ''
    return STATUS_WORDS.get(key, row['words']) + REACH_WORDS.get(reach(row), '') + (ASK_WORDS.get(row.get('asks')) or (' (log in to delete)' if row.get('log_in') else ' (Opt-out Only)' if row.get('opted_out') else '')) + more


def state_note(row):
    """The explanation for a request row's status."""
    if row['state'] == 'bounced' and row.get('better'):
        return 'The email to them bounced, so the address no longer works. Their website gives ' + row['better'] + ' for privacy matters: press Manage, then Write Again, to send your letter there.'
    if reach(row) == 'new':  # you saved another address for them since
        return 'The email to them bounced, but there is another address on record now, ' + row['to'] + ': press Manage, then Write Again, to send your letter there.'
    if row['state'] == 'unreachable':
        tried = [address + (' (bounced ' + day + ')' if day else ' (bounced)') for address, day in (row.get('dead_all') or {}).items()]
        return (('You said they cannot be reached. ' if row.get('by_you') else 'There is no known way to reach them. ') + ('Tried: ' + ', '.join(tried) + '. ' if tried else '')
                + ('You said their form cannot be used. ' if row.get('no_form') else '') + 'Nothing is left for you to do. Their website is looked at again each month, and they come back to your list if it '
                'gives another address or form. If you find an address yourself, press Manage, then Write Again.')
    if row.get('asks'):
        return 'They ask for ' + records.ASKS[row['asks']] + '. The program never sends it by itself: it would tell them something new about you. Decide in the Message Tool: send it, answer them yourself, or say no.'
    if row.get('log_in'):
        return 'They only delete it when you ask from inside your account with them. The Message Tool opens their website: log in, ask there, then press what they said.'
    if row['opted_out']:
        return STATE_NOTES['opted_out']
    if row['silent']:
        return STATE_NOTES['silent']
    return STATE_NOTES['reminded' if row['reminded'] else 'late'] if row['overdue'] else STATE_NOTES['form_waiting'] if row['form_waiting'] else STATE_NOTES.get(row['state'], '')


def can_do(state, request, queued):
    """Which of the Manage buttons fit a request as it stands: the same rules the commands behind them check."""
    if request['broker'] in state.get('skip', []):
        return []
    now, closed = request['state'], request['state'] in ('done', 'no_record')
    refuses, gone = now == 'wont_delete', now == 'unreachable'
    waiting = records.form_waiting(request)
    out = ['submitted'] if waiting else ['sent'] if now == 'draft' or queued else []
    out += ['confirmed', 'expired'] if now == 'verify_email' else []
    out += ['broken', 'blocked', 'noid', 'notmine'] if not closed and not refuses and not gone and (waiting or request.get('via') == 'form') else []
    out += ['notlisted', 'retry' if refuses else 'refuses'] if not closed else []
    out += ['reachable'] if gone and (request.get('unreachable') or {}).get('by_you') else ['unreachable'] if not closed and not refuses and not gone else []
    out += ['checkform'] if not closed and not refuses and formcheck.request_form(state, request) and not formcheck.last_page(request) else []
    out += ['redo'] if request.get('via') == 'form' and now in ('sent', 'acknowledged', 'answered', 'message', 'verify_email', 'refused') and not waiting and formcheck.known_form(state, request) and not formcheck.unusable_form(request) else []
    out += ['toform'] if not waiting and formcheck.request_form(state, request) else []
    out += ['each'] if not refuses and not gone and state.get('profile') and not tracker.why_not_each(state, request) else []
    out += ['again'] if not closed and (now != 'draft' or waiting) else []
    return out + ['theirs']


def broker_statuses(state, latest):
    """Every broker on the list and where it stands for you. `latest` is the newest request row for each broker key."""
    profile = state.get('profile') or {}
    skipped, out = set(state.get('skip', [])), []
    for key, broker in state['brokers'].items():
        row = latest.get(key)
        note = state_note(row) if row else ''
        # A short status for the table (the same words the requests table uses), and the why for the row's dropdown.
        if key in skipped:
            status, kind, note = 'Ignored', 'ignored', STATE_NOTES['ignored']
        elif row:
            status, kind = row['status'], 'late' if row['overdue'] else 'form' if row['form_waiting'] else 'new_address' if row['reach'] == 'new' else row['state']
        elif broker.get('same_as'):
            status, kind, note = 'Covered by Another', 'skip', 'The same company as ' + (state['brokers'].get(broker['same_as']) or {}).get('name', 'another on the list') + ': your request to that one covers it.'
        elif roster.turned_off(state, broker) == 'business':
            status, kind, note = 'Work Contacts: Off', 'skip', 'It sells the contact details of people at work. You turned these off; to turn them back on, open Your info and Settings and look under Program settings.'
        elif roster.turned_off(state, broker) == 'registered' and (not profile.get('place') or laws.covers(broker.get('only'), profile['place'])):
            status, kind, note = 'Not Registered: Off', 'skip', 'It is on no government registry of data brokers, and you chose to write only to those that are. To change that, open Your info and Settings and look under Program settings.'
        elif profile.get('place') and not laws.covers(broker.get('only'), profile['place']):
            status, kind, note = "Doesn't Collect Data on You", 'skip', 'It works only in places other than the one you chose in Your info and Settings.'
        elif broker.get('email'):
            status, kind, note = 'Not Written to Yet', 'todo', 'The daily run writes to it soon, 40 a day.'
        elif addresses.form_url(broker):
            status, kind, note = 'Form Only, Not Added', 'todo', 'It takes requests only by form. The daily run adds it to your Forms, up to 40 a day.'
        else:
            status, kind, note = 'No Email or Form', 'skip', 'No email address or form on record, so there is no way to write to it.'
        out.append({'key': key, 'ref': row['ref'] if row else '', 'company': broker['name'], 'status': status, 'kind': kind, 'note': note,
                    'sent': row['sent'] if row else '', 'due': row['due'] if row else '', 'theirs': row['theirs'] if row else '',
                    'to': broker.get('email', ''), 'site': addresses.web_address(broker.get('website')) or '',
                    'form': row['form'] if row else '', 'queued': row['queued'] if row else [], 'request': row})
    out.sort(key=lambda b: b['company'].lower())
    for b in out:
        b['request'] = bool(b['request'])
    return out


def confirm_queue(state, rows):
    """The "confirm your email" requests waiting for you, newest email first, as their links expire: the link if it was
    safe to keep, and the email it came in."""
    out = []
    for row in rows:
        if row['state'] != 'verify_email':
            continue
        request = state['requests'][row['ref']]
        asked = [r for r in reversed(request.get('replies') or []) if r.get('kind') == 'click_link']
        mail = asked[0] if asked else {}
        more = row['verify_more'] if row['verify_link'] else []  # they sent more than one, each with a link of its own
        others = []
        for _, said in (request.get('verify_more') or []) if more else []:
            others += [r['file'] for r in asked[1:] if r.get('file') and r['file'] not in others and replies.subject_says(r.get('subject', '')) == said][:1]
        out.append({'ref': row['ref'], 'company': row['company'], 'mailbox': rounds.address(request), 'link': row['verify_link'], 'more': more, 'more_files': others, 'at': mail.get('at', 0), 'file': mail.get('file', ''),
                    'day': clock.day(mail['at']) + ' (' + ago(mail['at']) + ')' if mail.get('at') else '', 'from': mail.get('from', ''), 'subject': mail.get('subject', ''),
                    'code': (request.get('verify_code') or ['', ''])[0], 'lasts': (request.get('verify_code') or ['', ''])[1], 'form': formcheck.request_form(state, request) or '',
                    'access': bool(request.get('verify_access')), 'late': tracker.code_ran_out(request), 'portal': request.get('message_link', '') if request.get('verify_access') else '', 'to_read': request.get('before_verify') == 'message',
                    'reply': (request.get('verify_reply') or ['', ''])[0], 'reply_by': (request.get('verify_reply') or ['', ''])[1],
                    'came_to': keep.sent_to(state, row['ref'], mail['file']) if request.get('verify_reply') and mail.get('file') else '',
                    'opt_out': bool(request.get('verify_opt_out')), 'better': row['better'], 'dead': row['dead'], 'dead_all': row['dead_all'], 'by_form': bool(request.get('via') == 'form' or request.get('before_verify') == 'form')})
    out.sort(key=lambda e: (-e['at'], e['company'].lower()))
    return out


def message_queue(state, rows):
    """The messages waiting in brokers' portals, oldest first: the link if it was safe to keep, and the email that told of it."""
    out = []
    for row in rows:
        if row['state'] != 'message':
            continue
        request = state['requests'][row['ref']]
        mails = [r for r in request.get('replies') or [] if r.get('kind') == ('wants_details' if request.get('asks') in ('wants_street', 'wants_phone', 'wants_street_phone') else request.get('asks') or ('log_in' if request.get('log_in') else 'new_message'))]
        mail = mails[-1] if mails else {}
        out.append({'ref': row['ref'], 'company': row['company'], 'mailbox': rounds.address(request) or request.get('log_in') and request.get('log_in_as') or '', 'link': request.get('message_link', ''), 'log_in': bool(request.get('log_in')), 'asks': records.ASKS.get(request.get('asks'), ''), 'can_say_no': tracker.can_say_no(state, request), 'send': what_to_send(state, request), 'at': mail.get('at', 0), 'file': mail.get('file', ''),
                    'day': clock.day(mail['at']) + ' (' + ago(mail['at']) + ')' if mail.get('at') else '', 'from': mail.get('from', ''), 'subject': mail.get('subject', '')})
    out.sort(key=lambda e: (e['at'], e['company'].lower()))
    return out


def complaint_list(state, rows):
    """The brokers you can complain about, each with your letter, to go with the complaint. You file it yourself."""
    states = {row['ref']: row['state'] for row in rows}
    return [{'ref': c['ref'], 'state': states[c['ref']], 'company': c['broker'], 'why': c['why'], 'regulator': c['regulator'], 'how': c['how'], 'include': c['include'],
             'letter': state['requests'][c['ref']].get('body', '') if state['requests'][c['ref']].get('sent_at') else ''}
            for c in sorted(tracker.complaints(state), key=lambda c: c['broker'].lower()) if c['ref'] in states]


def warned(state, ref):
    """What was found ahead of you for one form: warnings from its page, and a better address after a bounce."""
    request = state['requests'].get(ref) or {}
    unsure = formwatch.not_a_form(state, request) if request and not request.get('named_form') else ''
    went_in = [line[:10] for line in request.get('log', []) if re.search(r'\bform submitted\b', line, re.I)] if request.get('reminded') else []
    last = formcheck.last_page(request) if request else ''
    left = ['This is the last page of their form, from the link they mailed you on ' + clock.day(request['last_page'][1]) + '. Such links often stop working within a day. If it has, fill in their first form again on their website and they send a new one.'] if last else []
    return {'again': went_in[-1] if went_in else '', 'before': request.get('asked_before', ''),
            'warnings': left + (['This is the page for opting out that their emails link, as their first form could not be used. This may be the same form. If you cannot use it either, say so again under "Something\'s wrong...".'] if request.get('form_tried') else []) + [formwatch.WARNINGS[k] for k in (request.get('warned') or {}).get('kinds', []) if k in formwatch.WARNINGS] + ([unsure] if unsure else []),
            'named': request.get('named_form', ''),  # the main button when all there is of their own is a home page or a policy
            'named_first': bool(request.get('named_form') and not formcheck.known_form(state, request)),
            'better': records.better_address(state, request) if request else '', 'dead': records.dead_address(state, request) if request else '',
            'dead_all': records.dead_addresses(state, request) if request else {}}


def stamp():
    """Changes whenever something the page shows may have: your records, the daily run's log, the program itself, the
    date. The page asks for this every few seconds and gathers everything only when it is different. It also changes
    every ten minutes, so that "5 min ago" does not go stale."""
    folder = storage.home() / 'logs'
    logs = sorted(folder.glob('auto-*.log')) if folder.is_dir() else []
    seen = [clock.day(clock.now()), int(clock.now() // 600), updater.running_old(), DAILY['looked'], *(DAILY['run'] or {}).values()]
    for file in [storage.home() / 'state.json'] + logs[-1:]:
        try:
            found = file.stat()
            seen += [file.name, found.st_mtime_ns, found.st_size]
        except OSError:
            seen.append('')
    return '-'.join(str(part) for part in seen)


def snapshot():
    """Everything the page shows, read from the saved state. Reading only: nothing is changed."""
    take_up_password()
    as_of = stamp()  # before reading: a change made meanwhile shows at the next look
    state = storage.load()
    roster.leave_platforms(state)  # for this look only: the next run saves it
    profile = state.get('profile') or {}
    now = clock.now()
    queued = {}
    for item in state.get('mail', []):
        queued.setdefault(item['ref'], []).append(item['label'])
    rows, latest, ignored, letters = [], {}, set(state.get('skip', [])), keep.all_written()
    # An open request comes last, so that it has the last word for its broker over a finished one, even before it goes out.
    for request in sorted(state['requests'].values(), key=lambda r: (r['state'] not in rounds.CLOSED, r.get('sent_at') or 0)):
        broker = state['brokers'].get(request['broker']) or {}
        waiting_form = records.form_waiting(request)
        rows.append({'ref': request['ref'], 'key': request['broker'], 'can': can_do(state, request, queued.get(request['ref'])), 'company': broker.get('name', request['broker']), 'state': request['state'],
                     'now': request['state'], 'letter': manage.letter_waits(request), 'about': rounds.address(request), 'form_page': formcheck.request_form(state, request) if broker else '',
                     'words': tracker.STATE_WORDS.get(request['state'], request['state']),
                     'place': rounds.place(request), 'emails_done': rounds.closed(request),
                     'emails': [[r['email'], tracker.STATE_WORDS.get(r['state'], r['state'])] for r in request.get('rounds') or [] if not r.get('extra')],
                     'sent': clock.day(request['sent_at']) if request.get('sent_at') else '', 'due': clock.day(request['due_at']) if request.get('due_at') else '',
                     'overdue': bool(request['state'] in ('sent', 'acknowledged', 'answered') and request.get('due_at') and request['due_at'] < now),
                     'reminded': bool(request.get('reminded')), 'silent': records.silent(request), 'opted_out': request['state'] == 'wont_delete' and bool((request.get('before_refusal') or {}).get('opted_out')),
                     'asks': request.get('asks', '') if request['state'] == 'message' else '', 'log_in': bool(request.get('log_in')) and request['state'] == 'message',
                     'theirs': request.get('their_ref', ''), 'to': broker.get('email', ''), 'queued': queued.get(request['ref'], []),
                     'form': formcheck.request_form(state, request) if waiting_form else '', 'form_waiting': waiting_form,
                     'verify_link': request.get('verify_link', '') if str(request.get('verify_link', '')).lower().startswith('https://') else '',
                     'verify_more': [u for u, _ in request.get('verify_more') or [] if str(u).lower().startswith('https://')],
                     'verify_code': (request.get('verify_code') or [''])[0], 'verify_access': bool(request.get('verify_access')), 'verify_reply': (request.get('verify_reply') or [''])[0],
                     'better': records.better_address(state, request) if broker else '', 'dead': records.dead_address(state, request) if broker else '',
                     'dead_all': records.dead_addresses(state, request) if broker else {}, 'no_form': bool(formcheck.unusable_form(request)),
                     'next': {button: tracker.after_wall(state, request, kind) for button, kind in (('notmine', 'not_resident'), ('broken', 'form_broken'), ('blocked', 'site_blocked'), ('noid', 'wants_id'))} if broker and waiting_form else {}, 'by_you': bool((request.get('unreachable') or {}).get('by_you')),
                     'last': (request.get('log') or [''])[-1], 'log': request.get('log', []), 'views': [], 'extra': []})
        rows[-1]['views'], rows[-1]['extra'] = keep.views(request, letters.get(request['ref'], {}))
        if request['state'] in ('answered', 'done', 'no_record') and any(label.startswith('answer-') for label in rows[-1]['queued']):
            rows[-1].update(state='answer_waiting', words=tracker.STATE_WORDS['answer_waiting'])
        if request['broker'] in ignored:
            rows[-1].update(state='ignored', overdue=False, form_waiting=False, form='')
        rows[-1]['note'], rows[-1]['status'], rows[-1]['reach'] = state_note(rows[-1]), status_words(rows[-1]), reach(rows[-1])
        latest[request['broker']] = rows[-1]
    rows.sort(key=lambda r: (r['company'].lower(), r['ref']))
    counts = {}
    for row in rows:
        key = 'form' if row['form_waiting'] else row['state']
        counts[key] = counts.get(key, 0) + 1
    return {
        'stamp': as_of,
        'profile': {'name': profile.get('name', ''), 'sender': profile.get('email', ''), 'lookup': person.lookup_emails(profile) if profile else [],
                    'location': ', '.join(profile[k] for k in ('city', 'region', 'country') if profile.get(k)),
                    'law': laws.LAW_NAME.get(profile.get('place'), '') if profile.get('place') else '', 'reply_only': bool(profile.get('reply_only'))},
        'brokers': {'known': len(state['brokers']), 'with_email': sum(1 for b in state['brokers'].values() if b.get('email')), 'business': roster.work_contacts_on(state), 'registered': roster.registered_only(state), 'registered_warning': roster.registered_warning(state)},
        'counts': counts, 'overdue': sum(1 for r in rows if r['overdue']), 'to_send': len(records.unsent(state)), 'requests': rows, 'all_brokers': broker_statuses(state, latest),
        'queue': [dict({k: e[k] for k in ('ref', 'company', 'url', 'body', 'own_browser', 'email', 'place')}, unread=bool(e['email'] and mailboxes.reached(state, e['email']) == 'none'), **warned(state, e['ref'])) for e in formfill.own_browser_queue(state)] if profile else [],
        'confirms': confirm_queue(state, rows),
        'messages': message_queue(state, rows),
        'complaints': complaint_list(state, rows),
        'bookmark': formfill.bookmarklet(state) if profile else '',
        'extension': {'ready': extension.ready(state), 'folder': str(extension.folder()), 'version': extension.MANIFEST['version'], 'away': extension.over_ssh(),
                      'here': storage.windows() and not extension.over_ssh(), 'copy': extension.copy_command(), 'details': formfill.fill_data(state) if profile else None},
        'copy': copy_values(profile),
        'info': your_info(profile), 'choices': your_choices(profile), 'daily': DAILY['run'], 'daily_looked': DAILY['looked'],
        'ignored': sorted(({'key': key, 'name': state['brokers'][key]['name'], 'ref': (latest.get(key) or {}).get('ref', '')} for key in ignored if key in state['brokers']),
                          key=lambda b: b['name'].lower()),
        'strangers': [{'key': s['key'], 'ref': s['ref'], 'company': (state['brokers'].get((state['requests'].get(s['ref']) or {}).get('broker')) or {}).get('name', s['ref']),
                       'sender': s.get('sender', ''), 'subject': s.get('subject', ''), 'day': clock.day(s['at']) if s.get('at') else '',
                       'file': next((r['file'] for r in state['requests'][s['ref']].get('replies') or [] if r['key'] == keep.key(s['ident'])), '')}
                      for s in state.get('strangers', []) if s['ref'] in state['requests'] and state['requests'][s['ref']]['broker'] not in ignored],
        'linked': sorted(({'company': latest[key]['company'], 'ref': latest[key]['ref'], 'sender': said}
                          for key, senders in (state.get('also_from') or {}).items() if key in latest for said in senders), key=lambda s: (s['company'].lower(), s['sender'])),
        'others': roster.apps(),
        'mail': mail_panel(state),
        'thunderbird': thunderbird_panel(state),
        'changes': history.recent(state),
        'reask': {'days': tracker.again_days(state)},
        'open_mail': {'now': mailopen.chosen(state), 'choices': mailopen.choices()},
        'update': {'version': VERSION, 'auto': updater.is_on(state), 'lists': roster.auto_lists(state), 'help': 'https://github.com/' + updater.repo() + '/issues' if updater.repo() else '', 'source': bool(updater.repo()), 'restart': updater.running_old()},
        'mail_on': bool(os.environ.get('FDB_SMTP_PASS')) or mailboxes.main_via_thunderbird(state), 'log': latest_log(), 'today': clock.day(now),
    }


def ago(when):
    gone = max(0, clock.now() - when)
    return ('just now' if gone < 120 else str(int(gone // 60)) + ' min ago' if gone < 7200 else
            str(int(gone // 3600)) + ' hours ago' if gone < 2 * clock.DAY else str(int(gone // clock.DAY)) + ' days ago')


def mail_panel(state):
    """Each of your addresses: how it is reached now, the two ways it can be, when it was last read and what is wrong.
    One read without being in your details (readers add) is listed with nothing to choose."""
    main, readers, own = mailboxes.main_address(state), state.get('readers') or {}, mailboxes.own_addresses(state)
    through, rows = (state.get('thunderbird') or {}).get('addresses') or {}, []
    for address in own + sorted(a for a in readers if a not in own and mailboxes.route(state, a) != 'none'):
        how, reader = mailboxes.reached(state, address), readers.get(address) or {}
        read = ((through.get(address) or {}) if how == 'thunderbird' else reader).get('last_read')
        problem = reader.get('problem', '') if how == 'direct' else ''
        if how == 'direct' and address == main and (not os.environ.get('FDB_SMTP_PASS') or state.get('password_for', address) != address):
            problem = 'No app password is saved for it yet.'
        elif address != main and mailsetup.missing(state, address):
            problem = 'No app password is saved for it on this computer.'
        rows.append({'address': address, 'main': address == main, 'how': how, 'choices': mailboxes.choices(address) if address in own else [],
                     'usual': mailboxes.default_way(address), 'setup': mailsetup.page_settings(state, address), 'problem': problem, 'read': ago(read) if read else ''})
    return rows


def thunderbird_panel(state):
    """The Thunderbird add-on, when any address goes through it: when it last spoke, and what is wrong."""
    found = tbridge.status(state)
    if not found:
        return None
    return {'seen': ago(found['seen_at']) if found['seen_at'] else '', 'problem': found['problem'], 'waiting': found['waiting'], 'connect': found['connect'], 'other': found['other']}


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'fdb-dashboard'
    key = ''
    origin = ''
    restart = False

    def log_message(self, *args):  # quiet: the console shows only the address
        pass

    def allowed(self, given):
        """This computer, this server's own address (not a name some website pointed at 127.0.0.1), and the key."""
        host_ok = self.headers.get('Host', '') == self.origin.split('//', 1)[1]
        came_from = self.headers.get('Origin')
        return host_ok and (came_from is None or came_from == self.origin) and secrets.compare_digest(str(given or ''), self.key)

    def answer(self, code, body, kind='application/json'):
        data = body.encode('utf-8') if isinstance(body, str) else json.dumps(body).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def hold_tab(self):
        """A tab's connection (a WebSocket, which browsers don't count towards their few connections per site). Nothing
        is said on it: it ends when the tab is closed, reloaded or crashes."""
        accept = base64.b64encode(hashlib.sha1((self.headers.get('Sec-WebSocket-Key', '') + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode('ascii', 'replace'),
                                               usedforsecurity=False).digest()).decode('ascii')
        self.close_connection = True
        tab_here(1)
        try:
            self.wfile.write(('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: '
                              + accept + '\r\n\r\n').encode('ascii'))
            while True:
                got = self.connection.recv(1024)
                if not got or got[0] & 15 == 8:  # hung up, or said goodbye
                    break
        except OSError:
            pass
        finally:
            tab_here(-1)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        if url.path == '/' and not query.get('t') and self.headers.get('Host', '') == self.origin.split('//', 1)[1]:
            return self.answer(200, AGAIN, 'text/html')  # a reload: the tab that had the page still has its key
        if not self.allowed((query.get('t') or [''])[0] if url.path in ('/', '/api/tab') else self.headers.get('X-Key')):
            if url.path == '/':
                return self.answer(403, GONE, 'text/html')
            return self.answer(403, {'error': 'Open the dashboard from its own window or shortcut.'})
        if url.path == '/api/tab' and self.headers.get('Upgrade', '').lower() == 'websocket':
            return self.hold_tab()
        tab_here()
        if url.path == '/':
            return self.answer(200, PAGE, 'text/html')
        if url.path == '/api/state':
            try:
                return self.answer(200, snapshot())
            except errors.Oops as problem:
                return self.answer(200, {'error': str(problem), 'stamp': stamp()})
        if url.path == '/api/extension':  # for a browser on another computer: the page writes them into the folder you chose there
            state = storage.load()
            return self.answer(200, {'files': extension.files(state) if state.get('profile') else {}})
        if url.path == '/api/stamp':
            return self.answer(200, {'stamp': stamp()})
        return self.answer(404, {'error': 'Not here.'})

    def do_POST(self):
        if not self.allowed(self.headers.get('X-Key')) or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            return self.answer(403, {'error': 'Not allowed.'})
        try:
            length = int(self.headers.get('Content-Length') or 0)
            asked = json.loads(self.rfile.read(min(length, 400000)) or b'{}')
            what, given = str(asked.get('do', '')), asked.get('args') or {}
            if what == 'restart':  # the program was updated: a new dashboard starts with it, in a new tab
                Handler.restart = True
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return self.answer(200, {'command': 'restart', 'code': 0, 'output': 'The dashboard is restarting.'})
            if what == 'stop':  # after this answer: the page shows it has stopped, and the program ends
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return self.answer(200, {'command': 'stop', 'code': 0, 'output': 'The dashboard has stopped.'})
            if what == 'window':
                return self.answer(200, open_window(str(given.get('name', ''))))
            if what == 'page':
                return self.answer(200, open_page(str(given.get('name', ''))))
            if what == 'seen':  # the browser button said hello: remember its version, for Status
                return self.answer(200, {'command': 'seen', 'code': 0, 'output': extension_seen(str(given.get('version', '')))})
            if what == 'view':  # a saved letter or reply, in your mail program or the page's own reader
                return self.answer(200, {'command': 'view', 'code': 0, **keep.open_saved(storage.load(), given.get('ref', ''), str(given.get('name', '')), bool(given.get('program')))})
            return self.answer(200, run(what, given))
        except errors.Oops as problem:
            return self.answer(200, {'command': '', 'code': 1, 'output': str(problem)})
        except (ValueError, TypeError):
            return self.answer(400, {'command': '', 'code': 1, 'output': 'That request could not be read.'})


# The page takes its key out of the address bar once read, so it is not left in history or bookmarks; it keeps it for
# its own tab only. A reload asks for "/" bare: this page, with no data in it, finds the key the tab kept and goes back
# in. A tab that never had it (or a dashboard started again since, on a new key) gets GONE.
GONE = ('<!DOCTYPE html><meta charset="utf-8"><title>Anti Data Broker Dashboard</title>'
        '<p style="font:16px system-ui;margin:40px">This dashboard page has expired. '
        + ('Open the dashboard again from its desktop shortcut.' if storage.windows() else 'Use the address the dashboard command printed last.') + '</p>')
AGAIN = GONE.replace('<p ', '<script>try{const k=sessionStorage.getItem("adbKey");if(k)location.replace("/?t="+encodeURIComponent(k))}catch(x){}</script><p ', 1)


def stop_running():
    """Stop this data folder's dashboard if it is running (uninstalling). True when one was stopped."""
    try:
        known = json.loads((storage.home() / 'dashboard.json').read_text(encoding='utf-8'))
        origin = 'http://127.0.0.1:' + str(int(known['port']))
        asked = urllib.request.Request(origin + '/api/run', data=json.dumps({'do': 'stop'}).encode('utf-8'), method='POST',
                                       headers={'X-Key': str(known['key']), 'Content-Type': 'application/json'})
        with urllib.request.urlopen(asked, timeout=5) as answer:  # nosec B310: this computer only
            return answer.status == 200
    except (OSError, ValueError, KeyError, TypeError):
        return False


def extension_seen(version):
    """Remember which version of the browser button the dashboard last saw loaded. Busy (a run holds the records): skip it, the next look will do."""
    version = ''.join(c for c in version if c.isdigit() or c == '.')[:20]
    if not version:
        return ''
    try:
        with storage.one_at_a_time(wait=0):
            state = storage.load()
            if (state.get('extension_seen') or {}).get('version') != version:
                state['extension_seen'] = {'version': version, 'at': int(clock.now())}
                storage.save(state)
    except errors.Oops:
        pass
    return version


def running_already():
    """The address of a dashboard of this data folder that is already running, or None. The shortcut starts one with
    no window: a second click opens that one again instead of starting another out of sight."""
    try:
        known = json.loads((storage.home() / 'dashboard.json').read_text(encoding='utf-8'))
        origin, key = 'http://127.0.0.1:' + str(int(known['port'])), str(known['key'])
        asked = urllib.request.Request(origin + '/api/state', headers={'X-Key': key})
        with urllib.request.urlopen(asked, timeout=3) as answer:  # nosec B310: this computer only
            if answer.status == 200:
                return origin + '/?t=' + key
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def serve(port=0, open_browser=True):
    person.need_profile(storage.load())
    earlier = None if port else running_already()
    if earlier:
        print('The dashboard is already running. Open: ' + earlier)
        if open_browser:
            webbrowser.open(earlier)
        return
    server = http.server.ThreadingHTTPServer(('127.0.0.1', int(port)), Handler)
    Handler.key = secrets.token_urlsafe(24)
    Handler.origin = 'http://127.0.0.1:' + str(server.server_address[1])
    address = Handler.origin + '/?t=' + Handler.key
    known = storage.home() / 'dashboard.json'
    known.write_text(json.dumps({'port': server.server_address[1], 'key': Handler.key, 'pid': os.getpid()}), encoding='utf-8')
    storage.only_you(known, 0o600)
    print('The dashboard is running on this computer only.' + chr(10) + ('It can send and read mail with your saved app password.' + chr(10)
          if os.environ.get('FDB_SMTP_PASS') else 'It sends and reads mail through Thunderbird.' + chr(10) if through_thunderbird(main=True)
          else 'No app password here: sending and reading mail are off. ' + ('Run Setup.cmd to save one.' if storage.windows()
                else 'To save one: python3 anti_data_broker.py mailbox') + chr(10))
          + 'Open: ' + address + chr(10) + 'Close its tab, press Stop on the page, close this window, or press Ctrl+C, to stop it.')
    threading.Thread(target=look_up_daily, daemon=True).start()
    TABS.update(open=0, since=None)
    threading.Thread(target=stop_when_left, args=(server,), daemon=True).start()
    if open_browser:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            if json.loads(known.read_text(encoding='utf-8')).get('key') == Handler.key:
                known.unlink()
        except (OSError, ValueError):
            pass
        if Handler.restart:  # the updated program, in a process of its own: it opens its own tab
            subprocess.Popen(winsys.program('dashboard', windowless=True), cwd=str(winsys.launcher().parent), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                             creationflags=(0x00000008 | NO_WINDOW) if os.name == 'nt' else 0)  # DETACHED_PROCESS


PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="anti-data-broker-dashboard" content="1"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Anti Data Broker Dashboard</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#16181d;--muted:#5d6472;--line:#e2e5ea;--accent:#1f5fd6;--good:#147a3d;--warn:#a15c00;--bad:#b42318;--chip:#eef1f5}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--card:#1b1e23;--ink:#e8eaee;--muted:#9aa3b2;--line:#2c3139;--accent:#6ea0ff;--good:#4cc27a;--warn:#f0a23a;--bad:#ff6b5e;--chip:#252a31}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}
header{padding:20px 28px 8px;display:flex;flex-wrap:wrap;gap:8px 28px;align-items:baseline}
h1{font-size:22px;margin:0}h2{font-size:15px;margin:0 0 10px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.who{color:var(--muted)}.who b{color:var(--ink)}
main{padding:8px 28px 40px;display:grid;gap:18px;grid-template-columns:minmax(0,1fr) 360px}
@media (max-width:1100px){main{grid-template-columns:minmax(0,1fr)}}
main>*{display:grid;gap:18px;align-content:start;grid-template-columns:minmax(0,1fr)}.wide{overflow-x:auto}
details[open] .hint{display:none}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;cursor:pointer}
.tile .n{font-size:26px;font-weight:650;font-variant-numeric:tabular-nums}.tile .l{color:var(--muted);font-size:13px}
.tile.on{outline:2px solid var(--accent)}
.tile:hover{border-color:var(--accent)}
.good .n{color:var(--good)}.warn .n{color:var(--warn)}.bad .n{color:var(--bad)}
button,.btn{font:inherit;border:1px solid var(--line);background:var(--chip);color:var(--ink);border-radius:7px;padding:6px 11px;cursor:pointer}
button:hover{border-color:var(--accent)}button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
button:disabled{opacity:.5;cursor:wait}
.group{margin-bottom:16px}.group:last-child{margin-bottom:0}.row{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0}
input,select,textarea{font:inherit;color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:7px;padding:6px 8px}
input.num{width:64px}textarea{width:100%;min-height:90px;resize:vertical}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.03em}
tr.req{cursor:pointer}tr.req:hover{background:var(--chip)}td.ref,td.theirs{font-family:ui-monospace,Consolas,monospace;font-size:12px;color:var(--muted)}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;background:var(--chip);font-size:12px}td.theirs,tr.req td:first-child{overflow-wrap:anywhere}td.theirs{min-width:90px}tr.req td:first-child{min-width:120px}
.pill.done,.pill.no_record{color:var(--good)}.pill.verify_email,.pill.message{color:var(--warn);font-weight:600}.pill.new_address{color:var(--warn);font-weight:600}.pill.form,.pill.id_wall,.pill.draft{color:var(--warn)}.pill.refused,.pill.wont_delete,.pill.bounced,.pill.unreachable,.pill.late{color:var(--bad)}.pill.skip{color:var(--muted)}.pill.todo{color:var(--accent)}
.detail td{background:var(--chip);overflow-wrap:anywhere;word-break:break-word}.log{margin:6px 0;font-size:13px}.logline{display:flex;gap:8px;align-items:center;justify-content:space-between;padding:2px 6px;border-bottom:1px solid var(--line);white-space:pre-wrap;overflow-wrap:anywhere}.logline:hover,.logline:focus-within{background:color-mix(in srgb,var(--accent) 18%,transparent);box-shadow:inset 3px 0 var(--accent)}.logline button.view{padding:1px 10px;font-size:12px;flex:none}.loghead{margin-top:10px;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}.detail pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:6px 0;font-size:13px}.detail a{overflow-wrap:anywhere}
pre.out{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--bg);border:1px solid var(--line);border-radius:7px;padding:10px;max-height:360px;overflow:auto;font-size:13px;margin:0}
.row[hidden]{display:none}#infobox h3{font-size:15px;margin:18px 0 4px}#infobox h3:first-of-type{margin-top:12px}.info input:not([type=checkbox]),.info select{width:100%;box-sizing:border-box}.mailline{display:flex;gap:6px;margin-bottom:6px}.info .mailline input{flex:1;min-width:0}.info .changed{border-color:var(--accent)}
.mailcard{border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin:10px 0}.mailcard [hidden]{display:none}.mailcard details{margin-top:6px}.mailcard summary{cursor:pointer}.mailcard .wide1{flex:0 0 150px}.out2{white-space:pre-wrap;overflow-wrap:anywhere;margin-top:6px}.out2.ok{color:var(--good)}
.muted{color:var(--muted)}.small{font-size:13px}.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.busy{display:none;align-items:center;gap:10px;margin:0 0 8px;font-size:13px;color:var(--muted)}.busy.on{display:flex}
.busybar{position:relative;flex:1;height:6px;border-radius:3px;background:var(--chip);overflow:hidden}
.busybar::after{content:"";position:absolute;top:0;left:-35%;width:35%;height:100%;border-radius:3px;background:var(--accent);animation:slide 1.4s ease-in-out infinite}
@keyframes slide{to{left:100%}}
@media (prefers-reduced-motion:reduce){.busybar::after{animation:none;left:0;width:100%;opacity:.5}}
.err{color:var(--bad)}a{color:var(--accent)}
a.btn{text-decoration:none;display:inline-block}a.btn[hidden]{display:none}a.bm{background:var(--accent);border-color:var(--accent);color:#fff;cursor:grab}
.fname{font-size:18px;font-weight:650}.badge{display:inline-block;margin-left:8px;padding:1px 8px;border-radius:99px;font-size:12px;background:var(--chip);color:var(--warn)}
.chips{display:flex;flex-wrap:wrap;gap:3px;margin:8px 0}.chips button{font-size:10.5px;line-height:1.2;padding:1px 6px;min-height:0;border-radius:5px}
.manage{margin:8px 0;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card)}.manage .row>.muted{flex:0 0 125px}
td.act{padding:4px 8px;text-align:right}td.act button{padding:2px 10px;font-size:12px}
dialog.mail{color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:10px;padding:0;width:min(720px,94vw);max-height:88vh;overflow:auto}
dialog.mail>*{margin:6px 16px}dialog.mail .fhead{position:sticky;top:0;background:var(--card);margin:0;padding:12px 16px 6px}dialog.mail::backdrop{background:rgba(0,0,0,.5)}
dialog.mail pre.out{max-height:none;margin:10px 16px 16px;font-family:inherit;font-size:14px}
.fhead{display:flex;flex-wrap:wrap;align-items:center;gap:8px}.fhead button.nav{padding:2px 10px;font-size:12px}
</style></head><body>
<header><h1>Anti Data Broker Dashboard</h1><div class="who" id="who">Loading...</div><button style="margin-left:auto" onclick="stopIt()" title="Close the dashboard program%REOPEN%">Stop the dashboard</button></header>
<main>
<section>
  <div class="card" id="updated" hidden><b>Anti Data Broker was updated.</b> Restart the dashboard to use the new version. <button class="primary" onclick="restartIt()">Restart the dashboard</button></div>
  <details class="card" id="infobox"><summary style="cursor:pointer"><h2 style="margin:0;display:inline">Your info and Settings</h2> <span class="muted small hint">(click to show)</span></summary>
    <h3>Your details</h3>
    <div class="muted small" style="margin:4px 0 8px">Saved on this computer only. Change anything here, then press Save my details. Leave a box empty to not save that detail; just your state is fine. Tick where each one is used: in the letters brokers are sent, and in the forms the browser button fills in. The ones with a note under them go in no letter until a broker asks. Your name and sending address always go: brokers need them to find and answer you.</div>
    <table id="info" class="info"></table>
    <div class="row"><button class="primary savebtn" onclick="saveDetails()" disabled>Save my details</button><button class="dropbtn" onclick="dropEdits()" disabled>Cancel changes</button><span class="small infonote" role="status"></span></div>
    <h3>Your email addresses</h3>
    <div class="muted small">Any email address works. Choose how the program reaches each one; (default) is only our suggestion. To add one, press + New email and then Save my details: its settings then show below.</div>
    <table id="infomail" class="info"></table>
    <div class="row"><button class="primary savebtn" onclick="saveDetails()" disabled>Save my details</button><button class="dropbtn" onclick="dropEdits()" disabled>Cancel changes</button><span class="small infonote" role="status"></span></div>
    <div id="nomail" class="muted small" hidden>None set up yet.</div><div id="readers" class="small"></div><div id="tbfoot" class="small"></div>
    <h3>Program settings</h3>
    <div class="row"><label title="On: the daily run installs a newer version of the program when there is one"><input type="checkbox" id="setauto" onchange="go('update',{switch:this.checked?'on':'off'})"> Auto update</label></div>
    <div class="row"><label title="Off: your broker lists stay as they are until you press Update broker lists or Check for updates"><input type="checkbox" id="setlists" onchange="go('update',{switch:this.checked?'lists-on':'lists-off'})"> Auto update - broker lists</label></div>
    <div class="row"><label title="On: companies that sell work contacts get your letters too"><input type="checkbox" id="setwork" onchange="go('business',{switch:this.checked?'on':'off'})"> Write to work-contact brokers</label></div>
    <div class="row"><label title="On: only brokers on a government registry get new letters. Brokers people reported, such as many people-search sites, are left out. The ones you added yourself always get one"><input type="checkbox" id="setreg" onchange="regOnly(this)"> Write to registered brokers only</label></div>
    <div class="row"><label for="ra" title="Brokers buy the same data again, so one that deleted yours, or had none, is asked again after this long">Ask brokers again after</label><input class="num" id="ra" oninput="reaskEdited=true;reaskSay()"><span>days</span><button id="rsave" onclick="saveReask()" disabled>Save</button><button id="rdrop" onclick="reaskEdited=false;settingsBox()" disabled>Cancel changes</button></div>
    <div class="muted small" id="rnote"></div>
    <div class="row" id="mailrow" hidden><label for="setmail" title="What the View and View Email buttons open an email in. The built-in reader shows it as text in this page">Open emails with</label><select id="setmail" onchange="go('openmail',{program:this.value})"></select></div>
    <div id="dailyrow" hidden><h3>Daily task</h3>
    <div class="row"><label title="Off: Windows does not start it. Its times are kept for when you turn it on again"><input type="checkbox" id="don" onchange="switchDaily(this)"> Enabled</label></div>
    <div class="muted small" id="doffnote" hidden>It is off: no letters, reminders or answers go out and no replies are read, unless you press Run daily task now.</div>
    <div class="row" style="align-items:flex-start"><span>Run at</span><div id="dtimes"></div></div>
    <div class="row"><label for="dm">Most new letters per run</label><input class="num" id="dm" oninput="dailyEdited=true;dailySay()"><button id="dsave" onclick="saveDaily()" disabled>Save</button><button id="ddrop" onclick="dailyEdited=false;settingsBox()" disabled>Cancel changes</button></div>
    <div class="muted small" id="dtotal"></div></div>
    <div class="muted small" id="dailynone" hidden>%NODAILY%</div></details>
  <div class="card"><h2>Daily run log <span class="muted" id="logname"></span></h2><div class="row" id="dailyoff" hidden><b style="color:var(--warn)">The daily task is off.</b> <button onclick="go('schedule',{switch:'on'})">Turn it on</button></div><pre class="out" id="log"></pre></div>
  <div class="tiles" id="tiles"></div>
  <div class="card" id="formsbox" hidden>
    <div class="bar"><h2 style="margin:0;flex:1">Form Submission Tool <span class="muted" id="fcount"></span></h2>
      <button id="extbtn" onclick="go('extension')">Show the setup steps</button></div>
    <div class="muted small" id="exthelp"></div>
    <div class="muted small" id="bmline" style="margin-top:4px">Don&#39;t want to use the extension? Drag this to your bookmarks bar instead, you have to do it for each form: <a class="btn bm" id="bm" href="#" title="Drag this to your bookmarks bar">&#9998; Fill this form</a></div>
    <div class="small" id="fhow" style="margin-top:6px">Directions: 1. Press Open Form 2. Fill and submit their form 3. Return here and press Form Submitted, or Data Deleted if their page says your data is deleted.</div>
    <div class="small">If you can&#39;t submit a form or they ask for uploads like your ID, use the Something&#39;s Wrong dropdown.</div>
    <div id="fcur" style="margin-top:12px"></div>
  </div>
  <div class="card" id="confirmbox" hidden>
    <h2 style="margin:0">Email Confirmation Tool <span class="muted" id="ccount"></span></h2>
    <div class="small" style="margin-top:6px">Directions: 1. Press Open Confirmation Link 2. Finish on their page, some have one more button to press 3. Return here and press I Confirmed It, or Data Deleted if their page says your data is deleted.</div>
    <div class="small">These links can expire, so the newest emails come first. If a link doesn&#39;t work, use the Something&#39;s Wrong dropdown.</div>
    <div id="ccur" style="margin-top:12px"></div>
  </div>
  <div class="card" id="messagebox" hidden>
    <h2 style="margin:0">Message Tool <span class="muted" id="mcount"></span></h2>
    <div class="small" style="margin-top:6px">Directions: 1. Press Open Their Portal 2. Read their message, and answer it there if they ask you something 3. Return here and press what it said.</div>
    <div class="small">If they ask for something new about you instead, such as where you work, it says so here and you decide.</div>
    <div class="small">If their portal emails you an access code, press Check inbox: the code shows under Confirmations. These codes run out quickly, often in 15 minutes.</div>
    <div id="mcur" style="margin-top:12px"></div>
  </div>
  <details class="card" id="complainbox" hidden><summary style="cursor:pointer"><h2 style="margin:0;display:inline">Filing a Complaint <span class="muted" id="pcount"></span></h2> <span class="muted small hint">(click to show)</span></summary>
    <div class="small" style="margin-top:6px">The program can do nothing more with these brokers, but you can complain about them. You file each complaint yourself: the program never files one or sends anything for you.</div>
    <div id="pcur" style="margin-top:12px"></div>
  </details>
  <div class="card">
    <div class="bar"><h2 style="margin:0;flex:1" id="listname">Requests</h2>
      <input id="q" placeholder="Search company or reference" style="min-width:220px">
      <select id="f"><option value="">All Requests</option></select>
      <button onclick="load()">Refresh</button></div>
    <div class="muted small" id="othersnote" style="margin-bottom:8px" hidden>Social media, shops, big tech and phone companies. They are not data brokers, so the program never writes to them. Use these links to opt out, download your data or delete your account yourself. Some ask you to sign in first. Download anything you want to keep before you delete an account.</div>
    <div class="wide"><table><thead><tr id="heads"></tr></thead><tbody id="rows"></tbody></table></div>
    <div class="muted small" id="shown"></div>
  </div></section>
<aside>
  <div class="card"><h2>Output</h2><div class="busy" id="busy" role="status"><div class="busybar"></div><span id="busytext"></span></div><pre class="out" id="out">Press a button. What it prints shows up here.</pre></div>
  <div class="card">
    <div class="group"><h2>Tools</h2>
      <div class="row"><button class="primary" onclick="go('auto',{limit:v('al'),send:true,inbox:true},'Write, send and read mail now: the same as the daily run?')">Run daily task now</button></div>
      <div class="row"><label for="al">Max letters</label><input class="num" id="al" value="40"></div>
      <div class="row"><button onclick="go('inbox')">Check inbox for replies</button><button onclick="go('chase')">Chase late brokers</button><button onclick="go('status')">Status</button></div>
      <div class="row"><button onclick="go('letters',{limit:v('ll')})">Write new letters</button></div>
      <div class="row"><label for="ll">Max letters</label><input class="num" id="ll" value="20"></div>
      <div class="row"><button onclick="go('send',{limit:v('sl')},'Send the letters waiting to go?')">Send waiting letters</button></div>
      <div class="row"><label for="sl">Max letters</label><input class="num" id="sl" value="40"></div>
    </div>
    <div class="group"><h2>Link Unknown Sender</h2>
      <div class="muted small">Possible broker replies from unrecognized addresses.<br>Press View Email to check who sent each one before you answer. Don&#39;t click links in an email you don&#39;t trust.</div>
      <div id="strangers" class="small"></div>
      <div class="muted small" style="margin-top:10px">Got a reply the program missed?<br>Enter the sender's email and select the broker. We'll link future emails from that address and re-check your inbox.</div>
      <div class="row"><input id="la" placeholder="Sender's email" style="width:190px"><input id="lb" list="lbs" placeholder="Broker" style="width:190px"><datalist id="lbs"></datalist><button onclick="linkIt()">Add</button></div>
      <div id="linked" class="small"></div>
    </div>
    <div class="group"><h2>User log</h2>
      <div class="muted small">Your latest actions. If possible an Undo button will show next to the action to undo.</div>
      <div id="changes" class="small"></div>
    </div>
    <div class="group"><h2>Add new broker</h2>
      <div class="muted small">Add a data broker that isn't on our lists. List updates never change or remove the ones you add.</div>
      <div class="row"><input id="an" placeholder="Broker name" style="width:190px"><input id="ae" placeholder="Privacy email (optional)" style="width:190px"></div>
      <div class="row"><input id="aw" placeholder="Website (optional)" style="width:190px"><button onclick="addIt()">Add broker</button></div>
    </div>
    <div class="group"><h2>Ignored</h2>
      <div class="muted small">Brokers the program ignores and doesn't send to.</div>
      <div class="row"><input id="ib" list="ibs" placeholder="Broker" style="width:190px"><datalist id="ibs"></datalist><button onclick="ignoreIt()">Ignore</button></div>
      <div id="ignored" class="small"></div>
    </div>
    <div class="group"><h2>Help and updates</h2>
      <!-- Off for now; the command behind it still works: <button onclick="go('more')">Free official steps</button> -->
      <div class="row"><a class="btn" id="gethelp" target="_blank" rel="noopener noreferrer" title="Opens the project's Issues page on GitHub, where you can report a problem or ask a question" hidden>Get help</a><button onclick="go('brokers')" title="Get the newest broker lists now">Update broker lists</button><button onclick="go('update',{},'Get the newest lists, and install a newer version of the program if there is one?')">Check for updates</button></div>
      <div class="muted small" id="version" style="margin-top:6px"></div>
      <div class="muted small" id="helpnote" style="margin-top:6px" hidden>Get help opens a public page on GitHub. Leave out your address, phone number and other personal details.</div>
    </div>
  </div>
</aside>
</main>
<script>
const KEY=new URLSearchParams(location.search).get('t');history.replaceState(null,'','/');
try{sessionStorage.setItem('adbKey',KEY)}catch(x){}  // this tab only: a reload finds it (see AGAIN)
let data=null,filter='',open=null,managing=null,typed={},formAt=0,confirmRef='',messageRef='';
let seenSaid='';function sayButton(){const v=document.documentElement.dataset.adbButton;if(v&&v!==seenSaid){seenSaid=v;api('/api/run',{do:'seen',args:{version:v}}).catch(()=>{})}}
document.addEventListener('adb-button',()=>{sayButton();if(data){handOver();queue();settleButton()}});setTimeout(sayButton,1500);  // the browser button said hello after the page was drawn
const TILES=[['brokers','All brokers',''],['','All Requests',''],['sent','Sent; Waiting',''],['late','Overdue','bad'],['draft','Letters to Send','warn'],['answer_waiting','Replies to Send','warn'],['form','Forms','warn'],['verify_email','Confirmations','warn'],['message','Messages to Read','warn'],['ignored','Ignored',''],
  ['acknowledged','Answered; "Received"',''],['answered','Answered; Gave Excuse',''],['done','Answered; "Data Deleted"','good'],['no_record','Answered; "No Data"','good'],['refused','Refused Twice','bad'],['wont_delete','Refused to Delete','bad'],['unreachable',"Can't Be Reached",'bad'],['id_wall','Form wants ID','bad'],['others','Non-Data Brokers','']];
const $=id=>document.getElementById(id),v=id=>$(id).value.trim();
const el=(tag,props,...kids)=>{const e=document.createElement(tag);Object.assign(e,props||{});for(const k of kids)e.append(k);return e};
async function api(path,body){const r=await fetch(path,{method:body?'POST':'GET',headers:Object.assign({'X-Key':KEY},body?{'Content-Type':'application/json'}:{}),body:body?JSON.stringify(body):undefined});return r.json()}
async function restartIt(){try{await api('/api/run',{do:'restart'})}catch(e){}document.body.innerHTML='<p style="padding:28px">The dashboard is restarting with the new version. It opens in a new tab in a few seconds; you can close this one.</p>'}
async function stopIt(){if(!confirm('Stop the dashboard? The daily run carries on. Open it again %AGAIN%.'))return;try{await api('/api/run',{do:'stop'})}catch(e){}document.body.innerHTML='<p style="padding:28px">The dashboard has stopped. You can close this tab, and open it again %AGAIN%.</p>'}
async function load(quiet){
  let now;try{now=await api('/api/state')}catch(e){$('who').textContent='The dashboard has stopped. Start it again %AGAIN%.';return}
  if(quiet&&inUse())return;  // opened or highlighted while this was fetched: the next look draws it
  data=now;
  if(data.update){$('updated').hidden=!data.update.restart}
  if(data.error){$('who').textContent=data.error;return}
  const p=data.profile;$('who').innerHTML='';
  infoBox();settingsBox();
  $('who').append((p.law?p.law:''),
    el('span',{className:data.mail_on?'':'err',textContent:data.mail_on?' · mail on':' · no app password: sending and inbox off'}));
  handOver();settleButton();
  tiles();rows();queue();confirms();messages();complaints();readersPanel();ignoredPanel();changesPanel();strangersPanel();linkedPanel();
  $('logname').textContent=data.log.name;$('log').textContent=data.log.text||'No daily run yet.';
}
// Another list: the page already has it, so nothing is fetched. What changed since comes with the next look.
function show(key){filter=key;if(!data||data.error)return;tiles();rows();queue();confirms();messages();complaints()}
function tiles(){
  const t=$('tiles');t.innerHTML='';
  const tile=(key,label,cls,n)=>{const d=el('div',{className:'tile '+cls+(filter===key?' on':'')},el('div',{className:'n',textContent:n}),el('div',{className:'l',textContent:label}));d.onclick=()=>show(filter===key?'':key);t.append(d)};
  const total={brokers:data.all_brokers.length,others:data.others.length,'':data.requests.length,late:data.overdue,ignored:data.ignored.length};
  total.unreachable=(data.counts.bounced||0)+(data.counts.unreachable||0);const rewrite=data.requests.filter(r=>r.reach==='new').length;
  for(const [k,l,c] of TILES)tile(k,k==='unreachable'&&rewrite?l+' ('+rewrite+' to rewrite)':l,k==='late'&&!data.overdue?'':c,k in total?total[k]:data.counts[k]||0);
  const f=$('f');if(f.options.length<2){for(const [k,l] of TILES)if(k)f.append(el('option',{value:k,textContent:l}))}
  f.value=filter;
}
const REQUEST_HEADS=['Company','Status','Sent','Due','Their no.','Ref',''],OTHER_LINKS=['Opt out','Privacy requests','Delete your account','Download your data','Privacy policy'];
// Dragging over a row highlights its text to copy; only a plain click opens or closes it.
let downAt=[0,0],markedAt=0;
document.addEventListener('mousedown',e=>{downAt=[e.clientX,e.clientY]},true);
document.addEventListener('selectionchange',()=>{markedAt=Date.now()});
const highlighted=()=>{const s=getSelection();return !!s&&!s.isCollapsed&&!!s.toString().trim()};
const dragged=e=>e.detail>0&&(Math.hypot(e.clientX-downAt[0],e.clientY-downAt[1])>5||highlighted());
// A drop-down you opened: redrawing the page would close it. Picking something or leaving it ends that, and one left open holds the page for two minutes.
let picking=null,openedAt=0;
const opens=e=>{const s=e.target.closest&&e.target.closest('select');picking=!s||e.key==='Escape'||e.key==='Tab'?null:s;openedAt=Date.now()};
document.addEventListener('mousedown',opens,true);document.addEventListener('keydown',opens,true);
document.addEventListener('change',e=>{if(e.target===picking)picking=null},true);
const inUse=()=>highlighted()&&Date.now()-markedAt<120000||!!picking&&picking===document.activeElement&&Date.now()-openedAt<120000;
// The page redraws itself when something changed: what you are typing in a Manage box stays, and so does the cursor.
function rows(){
  const at=document.activeElement,what=at&&at.dataset&&at.dataset.typed,from=what&&at.selectionStart,to=what&&at.selectionEnd;
  drawRows();
  const again=what&&document.querySelector('[data-typed="'+what+'"]');if(again){again.focus();if(from!=null)again.setSelectionRange(from,to)}
}
function manageCell(id){
  const on=managing===id&&open===id,b=el('button',{textContent:'Manage',title:'Change its status, write again or ignore it'});b.setAttribute('aria-expanded',on);
  b.onclick=e=>{e.stopPropagation();typed={};open=managing=on?null:id;rows()};return el('td',{className:'act'},b);
}
function manageBox(company,key,r,ignored){
  const box=el('div',{className:'manage'}),can=(r&&r.can)||[],ref=r&&r.ref;
  const button=(text,run)=>{const b=el('button',{textContent:text});b.onclick=run;return b};
  const line=(label,...kids)=>{if(kids.length)box.append(el('div',{className:'row'},el('span',{className:'muted small',textContent:label}),...kids))};
  const field=(name,hint,start)=>{const i=el('input',{placeholder:hint,value:name in typed?typed[name]:start||''});i.dataset.typed=name;i.setAttribute('aria-label',hint);i.style.width='230px';i.oninput=()=>{typed[name]=i.value};return i};
  const run=(command,args,ask)=>go(command,args,ask&&company+': '+ask).then(done=>{if(done&&!done.code){typed={};rows()}});
  const some=list=>list.filter(([k])=>can.includes(k)).map(([k,text,ask,command])=>button(text,()=>run(command||k,{ref},ask)));
  if(ignored){line('Ignored',button('Unignore',()=>run('unignore',{text:key},'unignore it? The program carries on with it.')));return box}
  // A drop-down that keeps what you picked when the page redraws.
  const choose=(name,label,options)=>{const s=el('select',{title:label});s.dataset.typed=name;s.setAttribute('aria-label',label);
    for(const [value,text] of options)s.append(el('option',{value,textContent:text}));
    if(name in typed)s.value=typed[name];if(s.selectedIndex<0)s.selectedIndex=0;s.addEventListener('change',()=>{typed[name]=s.value});return s};
  line('Next step',...some([['submitted','Form Submitted','record its form as submitted?','sent'],['sent','Mark as Sent','record what is waiting to go as already sent by you?'],
    ['confirmed','I Confirmed My Email','you opened their link and confirmed your email?']]),
    ...(can.includes('retry')?[button('Try Them Again',()=>run('refuses',{ref,undo:true},'put this request back where it was? The program carries on with it.'))]:[]),
    ...(can.includes('reachable')?[button('Try Them Again',()=>run('unreachable',{ref,undo:true},'put this request back where it was? The program carries on with it.'))]:[]));
  if(r){
    const several=r.emails.length>1,mine=r.emails.map(([mail])=>[mail,mail]),
      whose=several?choose('whose','Which email address',[...mine.filter(([m])=>m===r.about),...mine.filter(([m])=>m!==r.about),['','All of them']]):null;
    if(whose)line('Email address',whose,el('span',{className:'muted small',textContent:'For Change status and Put Back in Forms'}));
    const status=choose('status','New status',[['','Choose a status...'],...Object.entries(SETTABLE).filter(([k])=>several||k!==r.now)]);
    const time=choose('time','Their deadline',[['','Keep their deadline'],['fresh','Start a new deadline']]);
    const still=el('input',{type:'checkbox',checked:!!typed.still});still.onchange=()=>{typed.still=still.checked};
    const stillBox=el('label',{className:'small'},still,' Still send '+r.queued.map(l=>l.startsWith('answer-')?'the answer':l==='final-notice'?'the final notice':'the '+l).join(' and ')+' waiting to go');
    const save=button('Save Status',()=>{const to=status.value,all=ASIDE.includes(to),keep=!stillBox.hidden&&still.checked;
      run('setstatus',{ref,status:to,email:whose&&!all?whose.value:'',fresh:!time.hidden&&time.value==='fresh',keep},
        'change the status to '+SETTABLE[to]+(whose&&!all&&whose.value?' for '+whose.value:'')+'? Nothing is sent to them.'+(r.letter||r.queued.length&&!keep?' What is waiting to go to them is set aside.':''))});
    const fit=()=>{const to=status.value;save.disabled=!to;time.hidden=!WAITS.includes(to);stillBox.hidden=!to||ASIDE.includes(to)||!r.queued.length};
    status.addEventListener('change',fit);fit();
    line('Change status',status,time,stillBox,save);
    const form=[];
    if(/^https:\/\//i.test(r.form_page)){const a=el('a',{className:'btn',href:r.form_page,target:'_blank',rel:'noopener noreferrer',textContent:'Open Form',title:r.form_page});
      a.onclick=()=>opened(ref);form.push(a)}
    if(can.includes('toform'))form.push(button('Put Back in Forms',()=>run('toform',{ref,email:whose?whose.value:''},'put its form back in Forms'+(whose&&whose.value?' for '+whose.value:'')+', to fill it in again?'+(r.letter||r.queued.length?' What is waiting to go to them is set aside.':'')+' Undo puts it back.')));
    form.push(...some([['each','One Form per Email',ONE_EACH],['checkform','Check What It Asks For']]));
    line('Form',...form);
    const url=field('url','https:// address of the right form');line('Correct form link',url,button('Save Link',()=>run('formlink',{ref,url:url.value.trim()})));
    const wrongs=[...(can.includes('expired')?[['expired',"Their link expired or doesn't work",'ask them again, so they send a new link?']]:[]),...WRONG.filter(([k])=>k!=='again'&&k!=='refuses'&&can.includes(k))];
    if(wrongs.length){const wrong=el('select',{title:"Something's wrong"});wrong.setAttribute('aria-label',wrong.title);
      for(const [k,text] of [['','Choose what happened...'],...wrongs])wrong.append(el('option',{value:k,textContent:text}));
      wrong.onchange=()=>{const k=wrong.value,ask=(wrongs.find(w=>w[0]===k)||[])[2];wrong.value='';if(!k)return;
        if(k==='expired'||CLOSES.includes(k))return run(k,{ref},ask);byMail(k,r,ask,run)};
      line("Something's wrong",wrong)}
    const to=field('address','Their privacy email',r.better);
    line('Their email',to,button('Save Address',()=>run('newemail',{ref,address:to.value.trim()})),
      ...(can.includes('again')?[button('Write Again',()=>{const a=to.value.trim();run('again',{ref,address:a},'write the deletion letter again'+(a?', to '+a:'')+'? It goes out with the next send, and their time to answer starts again then.'+bouncedOn(r,a))})]:[]));
    const no=field('number','Their own case number',r.theirs);line('Case number',no,button('Save Number',()=>run('theirs',{ref,number:no.value.trim()})));
  }
  if(!r)box.append(el('div',{className:'muted small',textContent:'Nothing has been written to this broker yet, so there is no status to change.'}));
  line('Broker',button('Ignore',()=>run('ignore',{text:key},'ignore this broker? The program sends it nothing more and leaves its replies alone. You can unignore it later.')));
  return box;
}
function drawRows(){
  const q=v('q').toLowerCase(),body=$('rows'),others=filter==='others';body.innerHTML='';let n=0;
  $('listname').textContent=others?'Non-Data Brokers':'Requests';$('othersnote').hidden=!others;$('q').placeholder=others?'Search company':'Search company or reference';
  $('heads').replaceChildren(...(others?['Company',...OTHER_LINKS]:REQUEST_HEADS).map(h=>el('th',{textContent:h})));
  if(others){
    const link=(url,text)=>{const a=el('a',{href:url,target:'_blank',rel:'noopener noreferrer',textContent:text,title:url});a.onclick=e=>e.stopPropagation();return a},safe=url=>/^https:\/\//i.test(url||'');
    for(const c of data.others){if(q&&!c.name.toLowerCase().includes(q))continue;n++;
      const id='o:'+c.name,tr=el('tr',{className:'req'},el('td',{textContent:c.name}));
      for(const label of OTHER_LINKS){const found=c.links.find(l=>l[0]===label&&safe(l[1]));tr.append(el('td',{},found?link(found[1],'Open'):'—'))}
      tr.onclick=e=>{if(dragged(e))return;open=open===id?null:id;rows()};body.append(tr);
      if(open===id){const td=el('td',{colSpan:6},el('div',{className:'small',textContent:c.email?'Privacy email: '+c.email:'No privacy email on record'}));
        for(const [label,url] of [['Website',c.website],...c.links])if(safe(url))td.append(el('div',{className:'small'},label+': ',link(url,url)));
        body.append(el('tr',{className:'detail'},td))}
    }
    $('shown').textContent=n+' of '+data.others.length+' companies shown';return}
  if(filter==='brokers'||filter==='ignored'){
    for(const b of data.all_brokers){if(filter==='ignored'&&b.kind!=='ignored')continue;if(q&&!(b.company.toLowerCase().includes(q)||b.ref.includes(q)))continue;n++;
      const id='b:'+b.key,req=b.request?data.requests.find(r=>r.ref===b.ref):null;
      const tr=el('tr',{className:'req'},el('td',{textContent:b.company}),el('td',{},el('span',{className:'pill '+b.kind,textContent:b.status})),
        el('td',{textContent:b.sent||'—'}),el('td',{textContent:b.due||'—'}),el('td',{className:'theirs',textContent:b.theirs||''}),el('td',{className:'ref',textContent:b.ref}),manageCell(id));
      tr.onclick=e=>{if(dragged(e))return;open=open===id?null:id;managing=null;rows()};
      body.append(tr);
      if(open===id){const td=el('td',{colSpan:7});
        if(managing===id)td.append(manageBox(b.company,b.key,req,b.kind==='ignored'));
        if(b.note)td.append(el('div',{className:'small',textContent:b.note}));
        td.append(el('div',{className:'small',textContent:(b.to?'Email: '+b.to:'No email on record')+(b.queued.length?' · waiting to go: '+b.queued.join(', '):'')}));
        if(/^https?:\/\//i.test(b.site))td.append(el('div',{className:'small'},'Website: ',el('a',{href:b.site,target:'_blank',rel:'noopener noreferrer',textContent:b.site})));
        if(/^https:\/\//i.test(b.form))td.append(el('div',{className:'small'},'Form: ',el('a',{href:b.form,target:'_blank',rel:'noopener noreferrer',textContent:b.form})));
        for(const [mail,how] of (req&&req.emails)||[])td.append(el('div',{className:'small',textContent:mail+': '+how}));
        if(req)td.append(el('div',{className:'loghead',textContent:'Log'}),logLines(req));body.append(el('tr',{className:'detail'},td))}
    }
    $('shown').textContent=n+' of '+data.all_brokers.length+' brokers shown';return}
  // Can't Be Reached: the ones you can write to again come first.
  const order={new:0,look:1,end:2},list=filter==='unreachable'?[...data.requests].sort((a,b)=>(order[a.reach]||0)-(order[b.reach]||0)):data.requests;
  for(const r of list){
    const key=r.form_waiting?'form':r.state==='bounced'?'unreachable':r.state;
    if(filter==='late'?!r.overdue:filter&&key!==filter)continue;
    if(q&&!(r.company.toLowerCase().includes(q)||r.ref.includes(q)))continue;
    n++;
    const tr=el('tr',{className:'req'},el('td',{textContent:r.company}),el('td',{},el('span',{className:'pill '+(r.overdue?'late':r.reach==='new'?'new_address':key),textContent:r.status})),
      el('td',{textContent:r.sent||'—'}),el('td',{textContent:r.due||'—'}),el('td',{className:'theirs',textContent:r.theirs||''}),el('td',{className:'ref',textContent:r.ref}),manageCell(r.ref));
    tr.onclick=e=>{if(dragged(e))return;open=open===r.ref?null:r.ref;managing=null;rows();
      if(filter==='verify_email'){skipped.delete(r.ref);confirmRef=r.ref;confirms()}  // and that one comes up in the tool
      if(filter==='message'){skipped.delete(r.ref);messageRef=r.ref;messages()}};
    body.append(tr);
    if(open===r.ref){const td=el('td',{colSpan:7});
      if(managing===r.ref)td.append(manageBox(r.company,r.key,r,r.state==='ignored'));
      if(r.note)td.append(el('div',{className:'small',textContent:r.note}));
      td.append(el('div',{className:'small',textContent:(r.to?'Email: '+r.to:'No email on record')+(r.queued.length?' · waiting to go: '+r.queued.join(', '):'')}));
      for(const [mail,how] of r.emails)td.append(el('div',{className:'small',textContent:mail+': '+how}));
      if(r.form){td.append(el('div',{className:'small'},'Form: ',el('a',{href:r.form,target:'_blank',rel:'noopener noreferrer',textContent:r.form})))}
      if(r.state==='verify_email'&&filter!=='verify_email'){const ok=el('button',{textContent:'I confirmed it'});ok.onclick=e=>{e.stopPropagation();go('confirmed',{ref:r.ref},r.company+': you confirmed your email with their link or code?')};
        td.append(el('div',{className:'row'},/^https:\/\//i.test(r.verify_link)?el('a',{className:'btn primary',href:r.verify_link,target:'_blank',rel:'noopener noreferrer',textContent:'Open link'}):el('span',{className:'small',textContent:r.verify_reply?'Reply to their email with the word '+r.verify_reply+'.':r.verify_code?'Their code: '+r.verify_code+'. Type it into '+(r.verify_access?'their portal.':'the page where you filled in their form.'):'No safe link on record: open their email yourself.'}),ok));
        for(const u of r.verify_link?r.verify_more:[])td.append(el('div',{className:'row'},el('a',{className:'btn primary',href:u,target:'_blank',rel:'noopener noreferrer',textContent:'Open their other link'})));
        if(r.verify_link)td.append(el('div',{className:'small muted',textContent:'Goes to: '+r.verify_link}))}
      td.append(el('div',{className:'loghead',textContent:'Log'}),logLines(r));body.append(el('tr',{className:'detail'},td))}
  }
  $('shown').textContent=n+' of '+data.requests.length+' shown';
}
const skipped=new Set();let showSetup=false;
function ignoredPanel(){
  const list=$('ibs');list.innerHTML='';for(const b of data.all_brokers)if(b.kind!=='ignored')list.append(el('option',{value:b.company}));
  const box=$('ignored'),was=box.querySelector('details');box.innerHTML='';
  if(!data.ignored.length){box.append(el('div',{className:'muted',textContent:'None.'}));return}
  const all=el('details',{open:!!(was&&was.open)},el('summary',{textContent:'Brokers you ignore ('+data.ignored.length+')'}));box.append(all);
  for(const b of data.ignored){const u=el('button',{textContent:'Unignore'});u.onclick=()=>go('unignore',{text:b.key},'Unignore '+b.name+'? The tool carries on with it.');
    all.append(el('div',{className:'row'},el('span',{textContent:b.name}),u))}
}
function addIt(){
  const name=v('an'),email=v('ae'),website=v('aw');
  if(!name){$('out').textContent="Type the broker's name.";return}
  go('add',{name,email,website},'Add '+name+'? '+(email?'The daily run will send your deletion letter to '+email+'.':website?'With no email address, it goes to your Forms.':'With no email address or website, nothing can be sent to it.')).then(r=>{if(r&&!r.code)for(const id of ['an','ae','aw'])$(id).value=''});
}
function ignoreIt(){
  const typed=v('ib').toLowerCase(),b=typed&&data.all_brokers.find(b=>b.kind!=='ignored'&&b.company.toLowerCase()===typed);
  if(!b){$('out').textContent='Pick a broker from the list first.';return}
  go('ignore',{text:b.key},'Ignore '+b.company+'? The program sends it nothing more.').then(r=>{if(r&&!r.code)$('ib').value=''});
}
let allActions=false;  // User log: the newest 10, or all that are kept
function changesPanel(){
  const box=$('changes'),was=box.querySelector('details'),kept=data.changes,last=allActions?kept:kept.slice(0,10);box.innerHTML='';
  if(!last.length){box.append(el('div',{className:'muted',textContent:'None yet.'}));return}
  const all=el('details',{open:!!(was&&was.open)},el('summary',{textContent:'Your actions ('+(last.length<kept.length?last.length+' of ':'')+kept.length+')'}));box.append(all);
  for(const c of last){
    const name=el('a',{href:'#',textContent:c.name});name.onclick=e=>{e.preventDefault();filter='';$('f').value='';$('q').value=c.name;rows()};
    const row=el('div',{className:'row'},el('span',{className:'muted',textContent:c.when+' '}),name,el('span',{textContent:': you '+c.what+'.'}));
    if(c.can_undo){const u=el('button',{textContent:'Undo'});u.onclick=()=>go('undo',{text:c.id},c.name+': undo "'+c.what+'"? The request goes back to how it was before.');row.append(u)}
    else row.append(el('span',{className:'muted',textContent:c.undone?' (undone)':' (changed since)'}));
    all.append(row)}
  if(kept.length>10){const more=el('button',{textContent:allActions?'Show Fewer':'Show All '+kept.length});more.onclick=()=>{allActions=!allActions;changesPanel()};all.append(more)}
}
function linkedPanel(){
  const list=$('lbs');list.innerHTML='';for(const r of data.requests)if(r.sent||r.form_waiting)list.append(el('option',{value:r.company+' · '+r.ref}));
  const box=$('linked'),was=box.querySelector('details'),open=was&&was.open;box.innerHTML='';if(!data.linked.length)return;
  const all=el('details',{open:!!open},el('summary',{textContent:'Senders you linked ('+data.linked.length+')'}));
  for(const s of data.linked){const off=el('button',{textContent:'Unlink'});off.onclick=()=>go('link',{ref:s.ref,address:s.sender,undo:true},'Stop counting mail from '+s.sender+' as '+s.company+"'s?");
    all.append(el('div',{className:'row'},el('b',{textContent:s.company}),el('span',{className:'muted',textContent:s.sender}),off))}
  box.append(all);
}
function linkIt(){
  const from=v('la'),typed=v('lb'),ref=(typed.match(/req-[0-9a-f]{8}/i)||[''])[0].toLowerCase();
  const found=data.requests.filter(r=>(r.sent||r.form_waiting)&&(ref?r.ref===ref:r.company.toLowerCase()===typed.toLowerCase()));
  if(!from){$('out').textContent='Type the address the email came from.';return}
  if(found.length!==1){$('out').textContent=found.length?'You have more than one request to that broker: pick one from the list.':'Pick the broker from the list. It has the brokers you have written to and those whose form is on your list.';return}
  go('link',{ref:found[0].ref,address:from},'Count mail from '+from+' as '+found[0].company+"'s from now on, and check your inbox for it?").then(r=>{if(r&&!r.code){$('la').value='';$('lb').value=''}});
}
function strangersPanel(){
  const box=$('strangers');box.innerHTML='';
  if(!data.strangers.length){box.append(el('div',{className:'muted',textContent:'None waiting.'}));return}
  for(const s of data.strangers){const from=s.sender.split('@').pop();
    const yes=el('button',{className:'primary',textContent:"It's theirs"});yes.onclick=()=>go('stranger',{key:s.key,answer:'theirs'},'Count mail from '+from+' as '+s.company+"'s from now on, and read this email again to set its status?");
    const no=el('button',{textContent:'Not theirs'});no.onclick=()=>go('stranger',{key:s.key,answer:'not'},'Set this email aside for good?');
    const see=el('button',{textContent:'View Email',title:'Open the saved email'});see.onclick=()=>view(s.ref,s.file);
    box.append(el('div',{},el('b',{textContent:s.company}),' · from '+s.sender+(s.day?' · '+s.day:''),el('div',{className:'muted',textContent:s.subject}),el('div',{className:'row'},...(s.file?[see]:[]),yes,no)))}
}
// Each address has a box of its own, made once and only refreshed: what you are typing stays when the page draws itself again.
// A password goes to the program once, to be tested and saved there. The page never gets one back.
const mailCards={};
const mailTyping=()=>Object.values(mailCards).some(c=>c.busy||c.pass.value||c.touched);
function helpText(text){return text.split(/(https:\/\/[^\s]+[^\s.,;:])/).map((part,n)=>n%2?el('a',{href:part,textContent:part,target:'_blank',rel:'noopener noreferrer'}):part)}
function mailCard(m){
  const c={touched:false,picked:false,busy:false},id='m'+Math.random().toString(36).slice(2),box=el('div',{className:'mailcard'});
  const labelled=(text,input,more)=>{input.id=input.id||id+text.replace(/\W/g,'');return el('div',{className:'row'},el('label',{htmlFor:input.id,textContent:text,className:'wide1'}),input,...(more||[]))};
  const now=el('div',{className:'muted'}),problem=el('div',{className:'err'}),pick=el('select',{title:'How the program reaches '+m.address}),use=el('button',{textContent:'Use this'});
  const direct=el('div',{}),help=el('div',{className:'muted',style:'white-space:pre-line;margin:4px 0'}),said=el('div',{className:'out2'});said.setAttribute('role','status');
  const pass=c.pass=el('input',{type:'password',autocomplete:'new-password',spellcheck:false,style:'width:230px'}),seen=el('input',{type:'checkbox'}),test=el('button',{className:'primary',textContent:'Test and save'});
  pass.setAttribute('autocapitalize','off');
  const hide=()=>{seen.checked=false;pass.type='password'};
  seen.onchange=()=>{pass.type=seen.checked?'text':'password'};pass.onkeydown=e=>{if(e.key==='Enter'&&!test.disabled)test.click()};
  // The mail servers, closed until they are needed.
  const text=(wide,hint)=>el('input',{type:'text',autocomplete:'off',spellcheck:false,placeholder:hint||'',style:'width:'+wide+'px'}),f={};
  const more=el('details',{}),fixed=el('div',{className:'muted',textContent:'Your settings file names the mail servers of this address, so they are changed there.'}),rows=el('div',{});
  const edited=()=>{c.touched=true;undo.disabled=false};
  const line=(kind,words)=>{
    f[kind]=text(200,kind+'.example.com');f[kind+'_port']=text(60);f[kind+'_port'].inputMode='numeric';
    const s=f[kind+'_security']=el('select',{},el('option',{value:'ssl',textContent:'ssl'}),el('option',{value:'starttls',textContent:'starttls'}));
    f[kind+'_port'].setAttribute('aria-label',words+' port');s.setAttribute('aria-label',words+' encryption');
    const ports=kind==='imap'?{ssl:'993',starttls:'143'}:{ssl:'465',starttls:'587'};
    s.onchange=()=>{const p=f[kind+'_port'];if(!p.value||Object.values(ports).includes(p.value))p.value=ports[s.value];edited()};  // a port of your own stays
    rows.append(labelled(words+' server',f[kind],['port',f[kind+'_port'],s]))};
  line('imap','Reading (IMAP)');if(m.main)line('smtp','Sending (SMTP)');
  f.user=text(200,m.address);rows.append(labelled('Sign-in name',f.user,[el('span',{className:'muted',textContent:'Only if it is not your email address'})]));
  const file=el('input',{type:'file',accept:'.crt,.cer,.pem'}),drop=el('input',{type:'checkbox'}),dropRow=el('label',{},drop,' Stop using the certificate saved now');
  rows.append(labelled('Certificate file',file,[el('span',{className:'muted',textContent:'Only if you made the server\'s certificate yourself'})]),dropRow);
  for(const k of ['imap','imap_port','smtp','smtp_port','user'])if(f[k])f[k].oninput=edited;
  file.onchange=drop.onchange=edited;
  const undo=el('button',{textContent:'Cancel changes',disabled:true});undo.onclick=()=>{c.touched=false;c.refresh(c.m)};
  rows.append(el('div',{className:'row'},undo));
  more.append(el('summary',{textContent:'Server settings'}),el('div',{className:'muted',textContent:'Most people can leave these alone. Your mail provider\'s help pages list them. Mail is always encrypted.'}),fixed,rows);
  const look=el('input',{type:'checkbox'}),lookRow=el('label',{},look,' Look the servers up in Thunderbird\'s public list. Only "'+m.address.split('@').pop()+'" is sent, not your address.');
  direct.append(help,labelled('App password',pass,[el('label',{},seen,' Show password'),test]),lookRow,more,said);
  box.append(el('b',{textContent:m.address}),now,problem,el('div',{className:'row'},pick,use),direct);
  const say=()=>{const way=pick.value,here=way==='direct';direct.hidden=!here||c.m.setup.closed;use.hidden=here||way===c.m.how;test.disabled=c.busy;test.textContent=c.busy?'Testing...':'Test and save'};
  pick.onchange=()=>{c.picked=pick.value!==c.m.how;say()};
  use.onclick=async()=>{const r=await (pick.value==='none'?go('mailbox',{address:m.address,how:'none'},'Stop reading replies sent to '+m.address+'?'):go('mailbox',{address:m.address,how:'thunderbird'},m.address+': use the Mozilla Thunderbird Add-on from now on?'));
    if(r&&!r.code){c.picked=false;c.refresh(c.m)}};
  const tell=(words,bad)=>{said.textContent=words;said.className='out2'+(bad?' err':' ok')};
  test.onclick=async()=>{
    const args={address:m.address,password:pass.value,lookup:!lookRow.hidden&&look.checked};
    if(!pass.value&&!c.m.setup.saved){tell('Type the password first.',true);pass.focus();return}
    if(c.touched){args.servers={no_certificate:drop.checked};for(const k in f)args.servers[k]=f[k].value;
      const cert=file.files[0];if(cert){if(cert.size>100000){tell('That file is too big to be a certificate.',true);return}
        args.servers.certificate=btoa(String.fromCharCode(...new Uint8Array(await cert.arrayBuffer()).slice(0,60000)))}}
    c.busy=true;say();said.className='out2 muted';said.textContent='Signing in to test it. Nothing is sent or changed. This can take a minute.';
    let r;try{r=await api('/api/run',{do:'mail-password',args})}catch(e){r={code:1,output:'The dashboard did not answer. Is it still running?'}}
    c.busy=false;tell(r.output,r.code);
    if(r.code){if(!c.m.setup.known)more.open=true;say();return}
    pass.value='';hide();c.touched=c.picked=false;await load()};
  c.refresh=m=>{
    c.m=m;const s=m.setup;
    now.textContent=m.how==='none'?'Not read':(m.main?'Sends your letters and gets the replies':'Read only')+(m.read?', read '+m.read:m.main&&m.how==='direct'?'':', not read yet');
    problem.textContent=m.problem;problem.hidden=!m.problem;
    pick.parentNode.hidden=!m.choices.length;
    if(!c.picked){pick.replaceChildren(...m.choices.map(([how,label])=>el('option',{value:how,textContent:label})),...(m.main?[]:[el('option',{value:'none',textContent:"Don't read it"})]));
      pick.value=m.how==='none'?m.usual:m.how;if(m.how==='none'&&pick.value!=='direct')c.picked=false}
    if(!m.choices.length)pick.value='';
    pass.placeholder=s.saved?'Saved. Type to replace it':'';
    help.replaceChildren(...(s.google?helpText('Gmail takes an app password, not your normal one. First turn on 2-Step Verification: https://myaccount.google.com/signinoptions/twosv\nThen make the app password: https://myaccount.google.com/apppasswords'):
      helpText(s.help||'Use an app password if your provider has them. Some take your normal password.')));
    lookRow.hidden=s.known||!!s.help;fixed.hidden=!s.fixed;rows.hidden=s.fixed;
    if(!c.touched){for(const k in f)f[k].value=s[k]||'';file.value='';drop.checked=false;undo.disabled=true}
    dropRow.hidden=!s.certificate;say()};
  c.box=box;return c}
function readersPanel(){
  const box=$('readers'),foot=$('tbfoot'),t=data.thunderbird,here=data.mail.map(m=>m.address);
  for(const a in mailCards)if(!here.includes(a)){mailCards[a].box.remove();delete mailCards[a]}
  $('nomail').hidden=!!data.mail.length;
  data.mail.forEach((m,n)=>{
    if(mailCards[m.address]&&mailCards[m.address].main!==m.main){mailCards[m.address].box.remove();delete mailCards[m.address]}  // another address sends now
    const c=mailCards[m.address]||(mailCards[m.address]=Object.assign(mailCard(m),{main:m.main}));
    c.refresh(m);if(box.children[n]!==c.box)box.insertBefore(c.box,box.children[n]||null)});
  foot.innerHTML='';
  if(!t)return;
  foot.append(el('div',{className:'muted',textContent:'Thunderbird add-on: '+(t.seen?'connected '+t.seen:'not connected yet')}));
  if(t.waiting)foot.append(el('div',{textContent:'Waiting for Thunderbird to send: '+t.waiting+(t.waiting==1?' letter':' letters')}));
  if(t.problem)foot.append(el('div',{className:'err',textContent:t.problem}));
  if(t.connect){const take=el('button',{textContent:'Connect Thunderbird to this copy'});
    take.onclick=()=>go('thunderbird-here',{},t.other?'Connect Thunderbird to this copy? The copy in '+t.other+' then cannot read or send through it.':'');
    foot.append(el('div',{className:'row'},take))}
}
// Their page said it is deleted: the step you are on counts as done too, and the request closes.
function pageDeleted(e,move){const b=el('button',{textContent:'Data Deleted',title:'Their page said your data is deleted'});
  b.onclick=()=>{if(!confirm(e.company+': their page said your data is deleted? This records '+(move?'that you confirmed it':'the form as submitted')+' and closes the request.'))return;if(move)move();go('pagedeleted',{ref:e.ref})};return b}
// The browser button. On the computer the program runs on, it reads its own folder there. In a browser on another computer
// (over SSH) that folder is a copy: this page hands it the newest forms and details, and writes a newer version of its
// files into the folder you chose, which the browser remembers.
const older=(a,b)=>{const x=String(a).split('.').map(Number),y=String(b).split('.').map(Number);for(let i=0;i<Math.max(x.length,y.length);i++)if((x[i]||0)!==(y[i]||0))return (x[i]||0)<(y[i]||0);return false};
const button=()=>document.documentElement.dataset.adbButton||'';
function handOver(){const x=data&&data.extension;if(x&&x.details&&button())document.dispatchEvent(new CustomEvent('adb-details',{detail:JSON.stringify(x.details)}))}
function opened(ref){const d=data.extension.details;
  if(d&&d.forms.some(f=>f.ref===ref)){d.opened={ref,at:Math.floor(Date.now()/1000)};handOver()}  // at once: their form opens in front of this page
  api('/api/run',{do:'opened',args:{ref}}).catch(()=>{})}
const BUTTON='Anti Data Broker form filler',BUTTONFOLDER='Anti Data Broker extension';
const shelf=(mode,act)=>new Promise((ok,no)=>{const o=indexedDB.open('anti-data-broker',1);o.onupgradeneeded=()=>o.result.createObjectStore('kept');o.onerror=()=>no(o.error);
  o.onsuccess=()=>{const t=o.result.transaction('kept',mode),r=act(t.objectStore('kept'));t.oncomplete=()=>{o.result.close();ok(r.result)};t.onerror=t.onabort=()=>{o.result.close();no(t.error)}}});
async function theirManifest(folder){try{return JSON.parse(await (await (await folder.getFileHandle('manifest.json')).getFile()).text())}catch(x){return null}}
async function buttonFolder(picked){  // the button's own folder, an empty one, or a new one for it inside the folder you chose: nothing else in there is touched
  const there=await theirManifest(picked);if(there&&there.name===BUTTON)return picked;
  for(const name of ['browser-extension',BUTTONFOLDER]){try{const inside=await picked.getDirectoryHandle(name),its=await theirManifest(inside);if(its&&its.name===BUTTON)return inside}catch(x){}}
  if((await picked.keys().next()).done)return picked;
  return picked.getDirectoryHandle(BUTTONFOLDER,{create:true})}
async function writeButton(folder){
  const {files}=await api('/api/extension'),names=Object.keys(files||{}).filter(n=>n!=='manifest.json');
  if(!names.length)throw Error('there are no files to write yet. Run setup first');
  const there=await theirManifest(folder);if(there&&older(JSON.parse(files['manifest.json']).version,there.version))throw Error('that folder holds a newer version already');
  for(const name of [...names,'manifest.json']){const out=await (await folder.getFileHandle(name,{create:true})).createWritable();await out.write(files[name]);await out.close()}}  // the version last: the button reloads itself once it sees a newer one
const tries=n=>{try{if(n===undefined)return +sessionStorage.getItem('adbTries')||0;n?sessionStorage.setItem('adbTries',n):sessionStorage.removeItem('adbTries')}catch(x){return 9}};
let settling=false,settled=false;
// An older button: one that reads a current folder reloads itself when this page opens, so the page only has to come back
// to it. Otherwise its folder is a copy: write the new files there, if the browser still lets this page.
async function settleButton(){
  if(settled||!button()||!data||data.error)return;settled=true;
  if(!older(button(),data.extension.version))return tries(0);
  const back=n=>{tries(n);settling=true;setTimeout(()=>{if(!inUse()&&!Object.keys(edits).length&&!mailTyping())return location.reload();settling=false;queue()},1500)};
  const n=tries();if(n===0||n===2)return back(n+1);
  if(n===1)try{const kept=await shelf('readonly',s=>s.get('button'));if(kept&&await kept.queryPermission({mode:'readwrite'})==='granted'){await writeButton(kept);return back(2)}}catch(x){}
}
async function putButton(first){
  const say=(text,bad)=>{$('out').textContent=text;$('out').className='out'+(bad?' err':'');$('out').scrollIntoView({block:'center'})};
  const byHand='In a terminal on this computer, run:\n  '+data.extension.copy+'\nThen, on your browser\'s extensions page, '+(first?'turn on "Developer mode", click "Load unpacked" and choose the browser-extension folder you copied.':'press the reload button on "'+BUTTON+'". Copy it to the same place as before.');
  if(!window.showDirectoryPicker)return say('This browser does not let a page write files, so copy the folder yourself. '+byHand,true);
  try{
    let folder=null;
    if(!first&&tries()<3){folder=await shelf('readonly',s=>s.get('button')).catch(()=>null);if(folder&&await folder.requestPermission({mode:'readwrite'})!=='granted')return say('Nothing was changed: the browser was not allowed to write in that folder.',true)}
    if(!folder){
      const picked=await showDirectoryPicker({id:'adb-button',mode:'readwrite',startIn:'documents'});
      if(!first){const its=await theirManifest(picked);if(!its||its.name!==BUTTON)return say('That is not the extension\'s folder, so nothing was changed. Your browser\'s extensions page shows it: Details, then "Loaded from".',true)}
      folder=await buttonFolder(picked)}
    await writeButton(folder);await shelf('readwrite',s=>s.put(folder,'button')).catch(()=>{});
    if(button()){tries(2);return location.reload()}
    say('The extension is in the folder "'+folder.name+'" on this computer.\n\nOnce, to add it to this browser:\n  1. Open chrome://extensions (in Edge: edge://extensions; in Opera: opera://extensions).\n  2. Turn on "Developer mode", and leave it on.\n  3. Click "Load unpacked" and choose the folder "'+folder.name+'".\n  4. Pin it: the puzzle-piece button on the toolbar, then the pin beside "'+BUTTON+'".\n  5. Reload this page.\n\nNew forms and changed details reach it by themselves whenever this page is open. When there is a newer version, this page updates it too.');
  }catch(x){if(x.name==='AbortError')return say('Nothing was changed.');say('The extension could not be written: '+x.message+'.\n\n'+byHand,true)}
}
function queue(){
  $('bm').href=data.bookmark||'#';
  // Set up = the folder was written; loaded = the button itself said hello on this page (see extension.HELLO).
  const loaded=!!document.documentElement.dataset.adbButton,help=$('exthelp');
  const old=loaded&&older(button(),data.extension.version),away=!data.extension.here;
  $('extbtn').hidden=loaded;$('extbtn').textContent='Show the setup steps';
  $('bmline').hidden=loaded&&!showSetup;help.innerHTML='';
  if(loaded){const a=el('a',{href:'#',textContent:'Extension setup steps'});a.onclick=e=>{e.preventDefault();showSetup=true;$('bmline').hidden=false;go('extension')};
    if(document.documentElement.dataset.adbGone)help.append(el('div',{className:'err'},'The browser button was reloaded. ',el('button',{textContent:'Reload this page',onclick:()=>location.reload()}),' so it gets your newest forms.'));
    else if(old&&!settling){help.append(el('div',{className:'err',textContent:'The browser button in this browser is an older version ('+button()+', newest '+data.extension.version+').'+
        (away?'':' Open the extensions page of your browser and press the reload button on "'+BUTTON+'", then reload this page.')}));
      if(away)help.append(el('div',{className:'row'},el('button',{textContent:'Update it',onclick:()=>putButton(false)}),el('span',{className:'muted',textContent:tries()>2?
        'Its files were written, but your browser still runs the older one, maybe from another folder. Its extensions page shows which: Details, then "Loaded from". Press Update it and choose that folder.':
        'If your browser asks for a folder, choose the one it loaded the extension from. Then allow this page to write there.'})))}
    else help.append('Browser button is working in this browser. ');
    help.append(a)}
  else if(away)help.append(el('div',{className:'err',textContent:'The browser button extension is not added to this browser yet.'}),
    el('div',{className:'row'},el('button',{textContent:'Put the extension on this computer',onclick:()=>putButton(true)}),el('span',{className:'muted',textContent:(data.extension.away?'':'Only if the program runs on another computer. ')+'Make a new folder for it, for example inside Documents, choose that one, and allow this page to write there. (Browsers refuse Documents itself.)'})));
  else help.append(el('div',{className:'err',textContent:'The browser button extension is not added to your browser yet. Press the "Show the setup steps" button and follow them (about a minute), then reload this page.'}),
    el('div',{className:'err',textContent:'Already have the extension? Open the extensions page of your browser, press the reload button on "Anti Data Broker form filler" and make sure it is up to date.'}));
  $('formsbox').hidden=filter!=='form';
  const todo=data.queue.filter(e=>!skipped.has(e.ref)),box=$('fcur');box.innerHTML='';
  $('fcount').textContent=data.queue.length?'('+data.queue.length+')':'';
  if(!todo.length){box.append(el('div',{className:'muted',textContent:data.queue.length?'You skipped the rest for now. Reload the page to see them again.':'No forms waiting.'}));return}
  formAt=Math.min(Math.max(formAt,0),todo.length-1);const e=todo[formAt];
  const step=d=>{formAt=(formAt+d+todo.length)%todo.length;queue()};
  const prev=el('button',{className:'nav',textContent:'‹ Previous',title:'The form before this one'});prev.onclick=()=>step(-1);
  const next=el('button',{className:'nav',textContent:'Next ›',title:'The next form'});next.onclick=()=>step(1);
  prev.disabled=next.disabled=todo.length<2;
  box.append(el('div',{className:'fhead'},el('span',{className:'fname',textContent:e.company}),el('span',{className:'muted small',textContent:e.ref}),
    prev,next,el('span',{className:'muted small',textContent:(formAt+1)+' of '+todo.length}),
    e.own_browser?el('span',{className:'badge',textContent:e.own_browser+' check: only your own browser gets through'}):''));
  if(e.email){box.append(el('div',{style:'margin:4px 0'},el('b',{textContent:e.place[0].toUpperCase()+e.place.slice(1)+': '}),'fill in this form for ',el('b',{textContent:e.email})),
    el('div',{className:'small muted',textContent:'They want one form for each email address. Use only this address in the form; the next one comes up after you press Form Submitted.'}));
    if(e.unread)box.append(el('div',{className:'small',style:'color:var(--warn);margin:2px 0',textContent:'⚠ The program does not read '+e.email+', so look there yourself for their "confirm your email" mail.'}))}
  if(e.again)box.append(el('div',{style:'margin:6px 0'},el('b',{textContent:'You sent this form in on '+e.again+', and they never said it was done.'})),
    el('div',{className:'small',textContent:'If their site lets you look yourself up, do that first. If you are gone, press Data Deleted. If not, or if you cannot look, send the form in again.'}));
  else if(e.before)box.append(el('div',{style:'margin:6px 0'},el('b',{textContent:'You last asked them on '+e.before+', and they finished that request.'})),
    el('div',{className:'small',textContent:'Brokers may buy your data again, so it is time to ask again. If their site lets you look yourself up, do that first. If you are not there, press Data Deleted. If you are, or if you cannot look, send the form in.'}));
  for(const w of e.warnings||[])box.append(el('div',{className:'small',style:'color:var(--warn);margin:2px 0',textContent:'⚠ '+w}));
  const row=el('div',{className:'row'});
  const web=u=>/^https:\/\//i.test(u||''),lead=e.named_first&&web(e.named),main=lead?e.named:e.url;
  const opener=el('a',{className:'btn primary',href:web(main)?main:'#',title:web(main)?main:'',target:'_blank',rel:'noopener noreferrer',textContent:web(main)?'Open Form':'No form link on record'});
  opener.onclick=()=>opened(e.ref);
  opener.style.cssText='background:var(--accent);border-color:var(--accent);color:#fff';
  const done=el('button',{textContent:'Form Submitted'});done.onclick=()=>go('sent',{ref:e.ref});
  const gone=pageDeleted(e);
  const wrong=wrongMenu(e);
  const skip=el('button',{textContent:'Skip for now'});skip.onclick=()=>{skipped.add(e.ref);queue()};
  row.append(opener,done,gone,skip,wrong);box.append(row);
  if(web(e.named)){let host='';try{host=new URL(e.named).hostname}catch(x){}
    const a=el('a',{className:'btn',href:lead?e.url:e.named,target:'_blank',rel:'noopener noreferrer',title:lead?e.url:e.named,textContent:lead?'Open Their Own Site':'Open the Form at '+host});if(!lead)a.onclick=opener.onclick;
    box.append(el('div',{className:'small',style:'color:var(--warn);margin:4px 0 2px',textContent:'⚠ '+(lead?'Open Form goes to the form their reply names, on another site: ':'Their reply sends you to a form on another site, ')+host+'. It is probably the right one, but the program does not know that site: check that the page names '+e.company+' before you fill it in.'}),lead&&!web(e.url)?'':el('div',{className:'row small'},a))}
  if(e.better){const b=el('button',{textContent:'Write again to '+e.better});b.onclick=()=>go('again',{ref:e.ref,address:e.better},e.company+': send your letter by email to '+e.better+' instead? It goes when you press Send.');
    box.append(el('div',{className:'row small'},el('span',{textContent:'Their website gives a privacy address: '}),b))}
  const chips=el('div',{className:'chips'});
  for(const [label,value] of (e.email?[['Email',e.email]].concat(data.copy.filter(([label])=>!/^Email/.test(label))):data.copy).concat([['Request text',e.body]])){const b=el('button',{textContent:'Copy '+label.toLowerCase(),title:value});
    b.onclick=async()=>{try{await navigator.clipboard.writeText(value);b.textContent='Copied';setTimeout(()=>b.textContent='Copy '+label.toLowerCase(),1200)}catch(x){$('out').textContent=value}};chips.append(b)}
  box.append(chips);
}
const SAID=[['done','They deleted my data','their message says your data is deleted? This closes the request.'],['no_record','They have nothing on me','their message says they hold nothing on you? This closes the request.'],
  ['refuses','They refuse','their message says they will not delete you? Nothing more is sent to them.'],['optedout','They refuse, but opted me out','their message says they will not delete you, but that they opted you out? Nothing more is sent to them.'],['answered','They asked me something, and I answered',''],['waiting','Still working on it',''],['each','They want one form per email','fill in their form once for each of your email addresses? They come up in Forms, one at a time.'],['closed','They closed it, ask again','start over? Their form goes back in Forms, or your letter is written again if you wrote to them by email.']];
const ASKED=[['no','Tell Them No','write a letter that says no? It asks them to search with the details they already have, or to say they hold nothing on you.'],['send','',''],['answered','I Answered Them',''],
  ['no_record','They Have Nothing on Me','close this as holding nothing on you?'],['refuses','They Refuse','they will not go on without it? This marks them as Refused to Delete, and nothing more is sent to them.']];
function messages(){
  $('messagebox').hidden=filter!=='message';
  const todo=data.messages.filter(e=>!skipped.has(e.ref)),box=$('mcur');box.innerHTML='';
  $('mcount').textContent=data.messages.length?'('+data.messages.length+')':'';
  if(!todo.length){box.append(el('div',{className:'muted',textContent:data.messages.length?'You skipped the rest for now. Reload the page to see them again.':'No messages to read.'}));return}
  const at=Math.max(todo.findIndex(e=>e.ref===messageRef),0),e=todo[at],safe=/^https:\/\//i.test(e.link);messageRef=e.ref;
  const step=d=>{messageRef=todo[(at+d+todo.length)%todo.length].ref;messages()},move=()=>{messageRef=(todo[at+1]||todo[0]).ref};
  const prev=el('button',{className:'nav',textContent:'‹ Previous',title:'The message before this one'});prev.onclick=()=>step(-1);
  const next=el('button',{className:'nav',textContent:'Next ›',title:'The next message'});next.onclick=()=>step(1);
  prev.disabled=next.disabled=todo.length<2;
  box.append(el('div',{className:'fhead'},el('span',{className:'fname',textContent:e.company}),el('span',{className:'muted small',textContent:e.ref}),prev,next,el('span',{className:'muted small',textContent:(at+1)+' of '+todo.length})));
  const about=(label,text)=>{if(text)box.append(el('div',{className:'small',style:'overflow-wrap:anywhere'},el('span',{className:'muted',textContent:label+': '}),text))};
  about('Sent to',e.mailbox);about('Email came',e.day);about('From',e.from);about('Subject',e.subject);
  if(safe){let host='';try{host=new URL(e.link).hostname}catch(x){}about('Link goes to',el('b',{textContent:host,title:e.link}))}
  else if(!e.asks)box.append(el('div',{className:'small',style:'color:var(--warn);margin:2px 0',textContent:"⚠ No link to the broker's own website was found, so none is shown. Open their email and check where its link goes before you click it."}));
  if(e.asks)box.append(el('div',{style:'margin:8px 0'},el('b',{textContent:'They ask for '+e.asks+'.'})),el('div',{className:'small',textContent:'That tells them something new about you, so nothing was sent. View their email first, then pick one. '+(e.send?e.send.label+' gives them what you saved, and shows it to you first.':'If you want them to have it, reply to their email yourself, then press I Answered Them.')}));
  const row=el('div',{className:'row'});
  if(safe){const a=el('a',{className:'btn primary',href:e.link,target:'_blank',rel:'noopener noreferrer',textContent:e.log_in?'Open Their Website':'Open Their Portal'});a.style.cssText='background:var(--accent);border-color:var(--accent);color:#fff';row.append(a)}
  if(e.file){const m=el('button',{textContent:'View Email',title:'Open the saved email'});m.onclick=()=>view(e.ref,e.file);row.append(m)}
  const skip=el('button',{textContent:'Skip for now'});skip.onclick=()=>{move();skipped.add(e.ref);messages()};row.append(skip);
  if(e.log_in)box.append(el('div',{className:'small',style:'margin:4px 0',textContent:'They only delete it when you ask from inside your account with them. Open their website, log in and ask there; their email says where. Then press "They asked me something, and I answered".'}));
  const said=el('div',{className:'row'},el('span',{className:'muted small',textContent:e.asks?'What do you want to do?':'What did it say?'}));
  for(const [k,label,ask] of e.asks?ASKED.filter(([k])=>k==='no'?e.can_say_no:k==='send'?e.send:k==='refuses'?!e.can_say_no:true):SAID){const b=el('button',{textContent:k==='send'?e.send.label:label}),sure=k==='send'?'send them your '+e.send.what+'? The letter asks them to use it only to find and delete your records.':ask;b.onclick=()=>{move();go('message',{ref:e.ref,said:k},sure&&e.company+': '+sure)};said.append(b)}
  box.append(row,said);
}
// The addresses in a text of our own, as links.
const linkUp=text=>text.split(/(https:\/\/[^\s]*[^\s.,;:)])/).map((t,i)=>i%2?el('a',{href:t,target:'_blank',rel:'noopener noreferrer',textContent:t}):t);
function complaints(){
  // Only where a request has come to a dead end: they refuse, or their form wants your ID.
  const box=$('pcur'),all=['wont_delete','id_wall'].includes(filter)?data.complaints.filter(c=>c.state===filter):[],places=[...new Set(all.map(c=>c.regulator+'\n'+c.how))];box.innerHTML='';
  $('complainbox').hidden=!all.length;$('pcount').textContent='('+all.length+')';
  for(const place of places){
    const [regulator,how]=place.split('\n');
    box.append(el('div',{style:'overflow-wrap:anywhere;margin-bottom:8px'},el('b',{textContent:'Complain to '+regulator}),el('div',{className:'small'},...linkUp(how))));
    for(const c of all.filter(c=>c.regulator+'\n'+c.how===place)){
      const row=el('div',{className:'row small'}),name=el('button',{textContent:'Show Request',title:'Its emails and log, in the list below'});
      name.onclick=()=>{open=c.ref;rows();const at=document.querySelector('#rows .detail');if(at)at.scrollIntoView({block:'center'})};row.append(name);
      if(c.letter){const b=el('button',{textContent:'Copy Your Request',title:'The letter you sent them, to go with your complaint'});
        b.onclick=async()=>{try{await navigator.clipboard.writeText(c.letter);b.textContent='Copied';setTimeout(()=>b.textContent='Copy Your Request',1200)}catch(x){$('out').textContent=c.letter}};row.append(b)}
      box.append(el('div',{className:'complaint',style:'border-top:1px solid var(--line);padding:8px 0'},el('b',{textContent:c.company}),' '+c.why+'.',el('div',{className:'small muted',textContent:'Include: '+c.include}),row))}
  }
}
function confirms(){
  $('confirmbox').hidden=filter!=='verify_email';
  const todo=data.confirms.filter(e=>!skipped.has(e.ref)),box=$('ccur');box.innerHTML='';
  $('ccount').textContent=data.confirms.length?'('+data.confirms.length+')':'';
  if(!todo.length){box.append(el('div',{className:'muted',textContent:data.confirms.length?'You skipped the rest for now. Reload the page to see them again.':'No emails to confirm.'}));return}
  // Kept by reference, not place: a new email arriving must not swap the broker under your mouse.
  const at=Math.max(todo.findIndex(e=>e.ref===confirmRef),0),e=todo[at],safe=/^https:\/\//i.test(e.link);confirmRef=e.ref;
  const step=d=>{confirmRef=todo[(at+d+todo.length)%todo.length].ref;confirms()};
  const prev=el('button',{className:'nav',textContent:'‹ Previous',title:'The email before this one'});prev.onclick=()=>step(-1);
  const next=el('button',{className:'nav',textContent:'Next ›',title:'The next email'});next.onclick=()=>step(1);
  prev.disabled=next.disabled=todo.length<2;
  box.append(el('div',{className:'fhead'},el('span',{className:'fname',textContent:e.company}),el('span',{className:'muted small',textContent:e.ref}),prev,next,el('span',{className:'muted small',textContent:(at+1)+' of '+todo.length})));
  const about=(label,text)=>{if(text)box.append(el('div',{className:'small',style:'overflow-wrap:anywhere'},el('span',{className:'muted',textContent:label+': '}),text))};
  about('Sent to',e.mailbox);about('Email came',e.day);about('From',e.from);about('Subject',e.subject);
  if(e.opt_out)box.append(el('div',{className:'small',style:'margin:2px 0',textContent:'This finishes an opt-out, not a deletion. The request stays open after you confirm.'}));
  if(safe){let host='';try{host=new URL(e.link).hostname}catch(x){}about('Link goes to',el('b',{textContent:host,title:e.link}));
    if(e.more.length)box.append(el('div',{style:'margin:6px 0'},el('b',{textContent:'They sent '+(e.more.length+1)+' emails, each with a link of its own. Open every link before you press I Confirmed It.'})))}
  else if(!e.code&&!e.reply)box.append(el('div',{className:'small',style:'color:var(--warn);margin:2px 0',textContent:"⚠ No link to the broker's own website was found, so none is shown. Open their email and check where its link goes before you click it."}));
  if(e.reply)box.append(el('div',{style:'margin:4px 0'},el('span',{className:'muted',textContent:'Reply to their email with this word: '}),el('b',{style:'font-size:1.25em;letter-spacing:.06em',textContent:e.reply})),
    el('div',{className:'small muted',textContent:'Send it from '+(e.came_to||'the mailbox their email came to')+(e.reply_by?', within '+e.reply_by+' of the email':'')+'. Then press I Replied.'}));
  if(e.late)box.append(el('div',{className:'small',style:'color:var(--warn);margin:2px 0',textContent:'⚠ This code has run out by now. Ask their page for a new one, then check your inbox.'}));
  if(e.code)box.append(el('div',{style:'margin:4px 0'},el('span',{className:'muted',textContent:'Their code: '}),el('b',{style:'font-size:1.25em;letter-spacing:.06em',textContent:e.code})),
    el('div',{className:'small muted',textContent:e.access?'Type it into their portal, where you asked for it'+(e.lasts?', within '+e.lasts+' of the email':'')+'. Then press I Used It'+(e.to_read?', and it goes back to Messages to Read so you can say what their message said.':'.'):'Type it into the page where you filled in their form'+(e.lasts?', within '+e.lasts+' of the email':'')+'. Too late, or that page is closed? Fill in the form again, and they send a new code.'}));
  const row=el('div',{className:'row'});
  if(/^https:\/\//i.test(e.portal))row.append(el('a',{className:'btn',href:e.portal,target:'_blank',rel:'noopener noreferrer',textContent:'Open Their Portal'}));
  if(!e.access&&e.code&&!safe&&/^https?:\/\//i.test(e.form))row.append(el('a',{className:'btn',href:e.form,target:'_blank',rel:'noopener noreferrer',textContent:'Open Their Form'}));
  if(safe)[e.link,...e.more].forEach((link,n)=>{const a=el('a',{className:'btn primary',href:link,target:'_blank',rel:'noopener noreferrer',textContent:'Open Confirmation Link'+(n?' '+(n+1):e.more.length?' 1':'')});a.style.cssText='background:var(--accent);border-color:var(--accent);color:#fff';row.append(a)})
  for(const [n,file] of (e.file?[e.file,...e.more_files]:[]).entries()){const m=el('button',{textContent:'View Email'+(e.more_files.length?' '+(n+1):''),title:'Open the saved email'});m.onclick=()=>view(e.ref,file);row.append(m)}
  const move=()=>{confirmRef=(todo[at+1]||todo[0]).ref};  // the next one comes up
  const ok=el('button',{textContent:e.access?'I Used It':e.reply?'I Replied':'I Confirmed It'});ok.onclick=()=>{move();go('confirmed',{ref:e.ref})};
  const skip=el('button',{textContent:'Skip for now'});skip.onclick=()=>{move();skipped.add(e.ref);confirms()};
  const wrong=el('select',{title:"Something's wrong with this link"});wrong.setAttribute('aria-label',wrong.title);
  for(const [k,label] of [['',"Something's wrong..."],['expired',e.reply?"They didn't take my reply":e.code&&!safe?"The code expired or doesn't work":"The link expired or doesn't work"],...(e.by_form&&!e.access?[['noid','It wants my ID']]:[]),...(e.access?[]:[['again','Send it by email instead']])])wrong.append(el('option',{value:k,textContent:label}));
  wrong.onchange=()=>{const k=wrong.value;wrong.value='';if(!k)return;
    if(k==='again'){const to=askAddress(e);if(to===null||!to.trim()&&noMail(e))return;return go('again',{ref:e.ref,address:to.trim()},e.company+': send your letter by email'+(to.trim()?' to '+to.trim():'')+'? It goes with the next send.'+bouncedOn(e,to))}
    if(k==='noid')return byMail(k,e,'they demand ID. Carry on in writing instead?',(command,args,ask)=>go(command,args,e.company+': '+ask));
    go(k,{ref:e.ref},e.company+(e.access?': the access code ran out or does not work? You can ask their portal for a new one.':e.by_form?': put its form back in Forms, so they send a new one?':': send your letter again, so they send a new one? It goes with the next send.'))};
  row.append(ok,pageDeleted(e,move),skip,wrong);box.append(row);
}
const DOING={inbox:'Checking your mailbox for replies',send:'Sending your letters',auto:'Running the daily routine',forms:'Getting your forms ready',letters:'Writing your letters',saved:'Reading the emails you saved',brokers:'Updating the broker list'};
let busyTimer=null;
function busy(command){
  clearInterval(busyTimer);$('busy').classList.toggle('on',!!command);if(!command)return;
  const began=Date.now(),say=()=>{const s=Math.round((Date.now()-began)/1000);$('busytext').textContent=(DOING[command]||'Running '+command)+'... '+(s<60?s+'s':Math.floor(s/60)+'m '+(s%60)+'s')};
  say();busyTimer=setInterval(say,1000);
}
async function go(command,args,ask){
  if(ask&&!confirm(ask))return;
  const buttons=[...document.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);$('out').textContent='Running '+command+'...';busy(command);
  try{const r=await api('/api/run',{do:command,args:args||{}});$('out').textContent=(r.command?'> '+r.command+'\n\n':'')+r.output;$('out').className='out'+(r.code?' err':'');await load();if(r.code)$('out').scrollIntoView({block:'center'});return r}
  catch(e){$('out').textContent='The dashboard did not answer. Is its window still open?'}
  finally{busy('');buttons.forEach(b=>b.disabled=false);if(data&&data.mail){readersPanel();editSay();dailySay();reaskSay()}}
}
async function regOnly(box){
  if(box.checked&&!confirm('Write only to brokers on a government registry?\n\nReported brokers, such as many people-search sites, get no new letters, and letters to them that are still waiting are thrown away. Requests already sent carry on.'+(data.brokers.registered_warning?'\n\n'+data.brokers.registered_warning:''))){box.checked=false;return}
  await go('registered',{switch:box.checked?'on':'off'})}
function logLines(r){const box=el('div',{className:'log'});
  const line=(text,name)=>{const row=el('div',{className:'logline'},el('span',{textContent:text}));
    if(name){const b=el('button',{className:'view',textContent:'View',title:'Open the saved email'});b.onclick=e=>{e.stopPropagation();view(r.ref,name)};row.append(b)}
    box.append(row)};
  r.log.forEach((text,i)=>line(text,(r.views||[])[i]));
  (r.extra||[]).forEach(([text,name,day])=>line(day+'  '+text,name));return box}
async function view(ref,name,program){const r=await api('/api/run',{do:'view',args:{ref,name,program:!!program}});$('out').textContent=r.output;if(r.mail)reader(r.mail,()=>view(ref,name,true))}
// The built-in reader: a saved email as text only. Nothing in it is a link, and no picture is fetched.
function reader(m,inProgram){
  const box=el('dialog',{className:'mail'}),line=(what,text)=>text?[el('div',{className:'small'},el('span',{className:'muted',textContent:what+': '}),text)]:[];
  box.setAttribute('aria-label',m.subject);
  const top=el('div',{className:'fhead'},el('b',{textContent:m.subject,style:'flex:1;overflow-wrap:anywhere'}));
  if(m.program){const b=el('button',{textContent:'Open in '+m.program});b.onclick=()=>{box.close();inProgram()};top.append(b)}
  top.append(el('button',{textContent:'Close',onclick:()=>box.close()}));
  box.append(top,...line('From',m.from),...line('To',m.to),...line('Date',m.date),...line('Attached files (not shown here)',m.files.join(', ')),el('pre',{className:'out',textContent:m.text}));
  box.onclose=()=>box.remove();box.onmousedown=e=>{const r=box.getBoundingClientRect();if(e.target===box&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))box.close()};  // a click beside it
  document.body.append(box);box.showModal();top.lastChild.focus()}
const WRONG=[['broken',"The form doesn't work",'their form would not submit. Send your request by email instead, saying so?'],
  ['blocked','Their site blocks me','their website blocks you. Send your request by email instead, saying so?'],
  ['noid','It wants my ID','their form demands ID. Carry on in writing instead?'],
  ['notmine',"It's not for my state",'their form is only for residents of somewhere you do not live. Carry on in writing instead?'],
  ['refuses','They refuse to delete me','mark them as refusing to delete you, for example because of your state? Nothing more is sent to them and nothing waits for them. Undo puts it back.'],
  ['unreachable',"I can't reach them at all",'mark them as impossible to reach, for example because their website is gone? Nothing more is sent to them, and their website is looked at again each month. Undo puts it back.'],
  ['notlisted',"I'm not listed on their site",'you searched their site and found nothing about you. Close this request? Undo puts it back.'],
  ['again','Send it by email instead','send your letter by email instead?']];
const ONE_EACH='fill in their form once for each of your email addresses? They come up in Forms, one at a time.';
const SETTABLE=%SETTABLE%;  // what Manage may set by hand (manage.STATUSES)
const WAITS=['sent','acknowledged','answered'],ASIDE=['wont_delete','unreachable'];
const CLOSES=['refuses','unreachable','notlisted'];  // these end the request; the others carry it on by email
// The request goes on by email. When the address on record is dead, another one is asked for first.
function bouncedOn(e,to){const day=((e&&e.dead_all)||{})[String(to||'').trim().toLowerCase()];
  return day===undefined?'':' Your letter to that address bounced'+(day?' on '+day:'')+', so it will probably bounce again.'}
const noMail=e=>!e.dead&&!(data.requests.find(r=>r.ref===e.ref)||{to:1}).to;  // the broker has no email address on record
function askAddress(e,none){return prompt(noMail(e)?e.company+' has no email address on record. Type a privacy address from their website'+(none||'')+':':e.dead?e.company+': '+e.dead+' is dead, as your letter to it bounced. Type another privacy address of theirs:':'Their privacy email address (leave empty to use the one on record):',e.better||'')}
// The second time you say the same of their form, no third letter goes: they would only send the same reply.
const SECOND={other:'you already told them, and they sent you to a form again. Their emails also link a page for opting out. Try that one instead? This may be the same form. If you cannot use it either, say so again. Undo puts it back.',
  refused:'you already told them, and they sent you to a form again. Count this as refusing twice? A final letter gives them 7 days, and then they move to Refused to Delete. Undo puts it back.',
  unreachable:"you already told them, and they sent you to a form again. Mark them as Can't Be Reached? Nothing more is sent to them, and their website is looked at again each month. Undo puts it back."};
function byMail(k,e,ask,run){
  const command=k==='blocked'?'broken':k,args=k==='blocked'?{ref:e.ref,blocked:true}:{ref:e.ref};
  const second=SECOND[((data.requests.find(r=>r.ref===e.ref)||{}).next||{})[k]];
  if(second)return run(command,args,second);
  // With no address to write to, and none typed, the request cannot go on by email: it ends where that puts it.
  const end=!noMail(e)||k==='noid'?'':k==='notmine'?'refuses':'unreachable';
  if(e.dead||end){const typed=askAddress(e,end&&', or leave this empty if they give none');if(typed===null)return;const to=typed.trim();
    if(!to&&end)return run(end,{ref:e.ref},end==='refuses'?'they take requests only from some states and give no address to write to. Mark them as Refused to Delete? Nothing more is sent to them. Undo puts it back.'
      :"their form can't be used and they give no address to write to. Mark them as Can't Be Reached? Their website is looked at again each month. Undo puts it back.");
    if(!to)return;args.address=to;ask+=' It goes to '+to+'.'+bouncedOn(e,to)}
  return run(command,args,ask)}
function wrongMenu(e){
  const {ref,company}=e;
  const s=el('select',{title:"Something's wrong with this form"});s.append(el('option',{value:'',textContent:"Something's wrong..."}));
  for(const [k,label] of WRONG)s.append(el('option',{value:k,textContent:label}));
  if(((data.requests.find(r=>r.ref===ref)||{}).can||[]).includes('each'))s.prepend(s.firstChild,el('option',{value:'each',textContent:'It takes only one email'}));
  s.onchange=()=>{const k=s.value;s.value='';if(!k)return;
    if(k==='each')return go('each',{ref},company+': '+ONE_EACH);
    const ask=WRONG.find(w=>w[0]===k)[2];
    if(k==='again'){const to=askAddress(e);if(to===null||!to.trim()&&noMail(e))return;return go('again',{ref,address:to.trim()},company+': send your letter by email'+(to.trim()?' to '+to.trim():'')+'? It goes when you press Send.'+bouncedOn(e,to))}
    if(CLOSES.includes(k))return go(k,{ref},company+': '+ask);
    byMail(k,e,ask,(command,args,text)=>go(command,args,company+': '+text))};
  return s}
// Your details are typed on the page itself. Its rows are made once and only refilled, and never a box you changed: the
// page draws itself again whenever a reply comes in, which must not wipe what you are typing.
let edits={},rowsMade=false,dailyEdited=false,reaskEdited=false;
const NOTES={
  street:'Your Street Address is never included in initial letters or sent on its own.\nLetters: Adds a Send My Street Address button when a broker requests your address by email. If disabled, the broker is told no.\nForms: Fills in your street address when a broker requests it on a form.',
  phone:'Your Phone Number is never included in initial letters or sent on its own.\nLetters: Adds a Send My Phone Number button when a broker requests your number by email. If disabled, the broker is told you decline to provide it.\nForms: Fills in your phone number when a broker requests it on a form.',
  ad_id:'Your advertising ID is never included in initial letters or sent on its own.\nLetters: Adds a Send My Ad ID button when a broker requests it by email. If disabled, you decide how to respond.\nForms: Fills in your advertising ID when a broker requests it on a form.'};
const HINTS={birthday:'Like 04/23/1980 or April 23 1980',ad_id:'Optional',street:'With any apartment number',alias_domain:'Like optout.example.com'};
const field=key=>$('d-'+key);
// Your other addresses, one to a line. To the rest of the page it is one box, whose value is the addresses with commas between.
function mailLines(id){
  const lines=el('div'),box=el('div',{id,className:'maillines'},lines),inputs=()=>[...lines.querySelectorAll('input')];
  const name=()=>inputs().forEach((i,n)=>i.setAttribute('aria-label','Other email address '+(n+1)));
  const add=value=>{
    const i=el('input',{type:'text',value,autocomplete:'off',spellcheck:false,placeholder:'name@example.com'});
    const line=el('div',{className:'mailline'},i,el('button',{type:'button',textContent:'Remove',onclick:()=>{if(inputs().length>1)line.remove();else i.value='';name();box.oninput()}}));
    lines.append(line);name();return i};
  const split=text=>text.split(',').map(a=>a.trim()).filter(Boolean);
  Object.defineProperty(box,'value',{get:()=>inputs().flatMap(i=>split(i.value)).join(', '),
    set:text=>{lines.innerHTML='';const all=split(text);(all.length?all:['']).forEach(add)}});
  box.mark=saved=>{const had=split(saved);for(const i of inputs())i.classList.toggle('changed',split(i.value).some(a=>!had.includes(a)))};
  box.append(el('button',{type:'button',id:'newmail',textContent:'+ New email',onclick:()=>(inputs().find(i=>!i.value.trim())||add('')).focus()}));
  add('');return box}
function infoBox(){
  const c=data.choices,list=[...data.info.map(d=>({...d})),{key:'place',label:'Law for your letters',value:c.place,places:c.places},
    ...(c.alias?[{key:'alias_domain',label:'Your own catch-all domain',value:c.alias_domain}]:[]),
    {key:'reply_only',label:'Sending address is only for these requests',value:c.reply_only,check:true}];
  if(!rowsMade){
    rowsMade=true;const tables=[$('info'),$('infomail')];
    for(const t of tables)t.append(el('tr',{},el('th',{textContent:''}),el('th',{textContent:''}),el('th',{textContent:'LETTERS',style:'width:70px'}),el('th',{textContent:'FORMS',style:'width:70px'})));
    for(const d of list){
      const t=tables[['email','email2','alias_domain','reply_only'].includes(d.key)?1:0];  // what is about your addresses goes with them
      const id='d-'+d.key,box=d.key==='email2'?mailLines(id):d.places?el('select',{id}):el('input',{id,type:d.check?'checkbox':'text',autocomplete:'off',spellcheck:false,placeholder:HINTS[d.key]||(d.fixed?'':'Not saved')});
      if(d.places){box.append(el('option',{value:'',textContent:'Work it out from my state and country'}));for(const [k,l] of d.places)box.append(el('option',{value:k,textContent:l}))}
      box.oninput=()=>{const now=d.check?box.checked:box.value;if(now===savedValue(d.key))delete edits[d.key];else edits[d.key]=now;editSay()};
      const name=el('td',{className:'muted'},d.key==='email2'?d.label:el('label',{htmlFor:id,textContent:d.label}));
      if(d.places||d.check||d.key==='alias_domain'){const wide=el('td',{colSpan:3},box);if(d.check)wide.append(el('span',{className:'muted small',textContent:' Tick if you made it just for this. Letters then give brokers only your other addresses to find you by.'}));t.append(el('tr',{},name,wide));continue}
      const tick=where=>{if(d.fixed)return el('td',{className:'muted small',textContent:'always'});
        const c=el('input',{type:'checkbox',id:'u-'+where+'-'+d.key});c.setAttribute('aria-label',d.label+(where==='letters'?' in letters':' in forms'));
        c.onchange=()=>go('use',{detail:d.key,where,on:c.checked?'on':'off'});return el('td',{},c)};
      t.append(el('tr',{},name,el('td',{},box),tick('letters'),tick('forms')));
      if(NOTES[d.key])t.append(el('tr',{},el('td',{}),el('td',{colSpan:3,className:'muted small',style:'white-space:pre-line',textContent:NOTES[d.key]})))}
    if(!data.profile.name)$('infobox').open=true}
  for(const d of list){const box=field(d.key);if(!box)continue;
    if(!(d.key in edits)){if(d.check)box.checked=d.value;else if(box.value!==d.value)box.value=d.value}
    if(!d.fixed)for(const where of ['letters','forms']){const c=$('u-'+where+'-'+d.key);if(!c)continue;
      c.checked=d[where];c.disabled=!d.value||where==='letters'&&d.locked;
      c.title=!d.value?'Not saved':where==='letters'&&d.locked?'Your sending address is only for these requests, so letters must give this one':''}}
  editSay();
}
function savedValue(key){const c=data.choices;return key in c?c[key]:(data.info.find(d=>d.key===key)||{}).value||''}
function infoNote(text){for(const n of document.querySelectorAll('.infonote'))n.textContent=text}
function editSay(){
  const n=Object.keys(edits).length;for(const b of document.querySelectorAll('.savebtn,.dropbtn'))b.disabled=!n;infoNote(n?'Not saved yet.':'');
  for(const b of document.querySelectorAll('.info [id^="d-"]'))b.mark?b.mark(savedValue('email2')):b.classList.toggle('changed',b.id.slice(2) in edits)}
function dropEdits(){edits={};field('email2').value=savedValue('email2');infoBox()}
async function saveDetails(){
  const old=savedValue('email');
  if(old&&'email' in edits&&edits.email.trim().toLowerCase()!==old.toLowerCase()&&!confirm('Send your letters from '+edits.email.trim()+' from now on?\n\nReplies to letters already sent still go to '+old+'. To keep reading those, add it to Other email addresses.'))return;
  const sent={...edits},r=await go('details',sent);
  if(!r)return;
  if(r.code){infoNote(r.output);return}
  for(const k in sent)if(edits[k]===sent[k])delete edits[k];  // not what you typed while it was saving
  if(!('email2' in edits))field('email2').value=savedValue('email2');
  infoBox();infoNote(Object.keys(edits).length?'Not saved yet.':'Saved.');
}
function settingsBox(){
  const help=data.update.help;$('gethelp').hidden=$('helpnote').hidden=!help;if(help)$('gethelp').href=help;
  $('version').textContent='Version '+data.update.version;
  $('setauto').checked=data.update.auto;$('setlists').checked=data.update.lists;$('setwork').checked=data.brokers.business;$('setreg').checked=data.brokers.registered;
  $('dailyrow').hidden=!data.daily;$('dailynone').hidden=!!data.daily||!data.daily_looked;
  $('dailyoff').hidden=$('doffnote').hidden=!data.daily||data.daily.on;$('don').checked=!!data.daily&&data.daily.on;
  if(data.daily&&!dailyEdited){dailyTimes(data.daily.times);$('dm').value=data.daily.limit}
  dailySay();
  const m=data.open_mail;$('mailrow').hidden=!m;
  if(m){$('setmail').replaceChildren(...m.choices.map(([id,name])=>el('option',{value:id,textContent:name})));$('setmail').value=m.now}
  if(!reaskEdited)$('ra').value=data.reask.days;
  reaskSay();
}
// How long after a broker finished your request it is asked again.
function reaskSay(){
  const n=v('ra'),fine=/^[1-9]\d*$/.test(n)&&+n>=%LEAST_AGAIN%&&+n<=%MOST_AGAIN%,same=n===String(data.reask.days);
  $('rsave').disabled=!fine||same;$('rdrop').disabled=same;
  $('rnote').textContent=!fine?'Pick a number of days from %LEAST_AGAIN% to %MOST_AGAIN%.':
    'Brokers may buy your data again after deleting it, this is how long we wait until we ask again.'}
async function saveReask(){const r=await go('reask',{days:v('ra')});if(r&&!r.code){reaskEdited=false;settingsBox()}}
// One line for each time of day the task runs, with Remove, and + Add time below them.
function dailyTimes(times){
  const box=$('dtimes');box.innerHTML='';
  const edited=()=>{dailyEdited=true;dailySay()};
  times.forEach((t,n)=>{const i=el('input',{type:'time',value:t});i.setAttribute('aria-label','Time '+(n+1));i.oninput=edited;
    const off=el('button',{type:'button',textContent:'Remove',title:times.length<2?'The task needs one time. To stop it, untick the box above':'',disabled:times.length<2});
    off.onclick=()=>{dailyTimes(timesTyped().filter((x,at)=>at!==n));edited()};box.append(el('div',{className:'mailline'},i,off))});
  const more=el('button',{type:'button',textContent:'+ Add time',disabled:times.length>=%MOST_TIMES%,title:times.length>=%MOST_TIMES%?'%MOST_TIMES% times a day is the most':''});
  more.onclick=()=>{dailyTimes([...timesTyped(),'']);edited();[...box.querySelectorAll('input')].pop().focus()};box.append(more)}
function timesTyped(){return [...$('dtimes').querySelectorAll('input')].map(i=>i.value)}
function dailySay(){
  const times=timesTyped(),n=v('dm'),set=[...new Set(times)].sort(),fine=/^[1-9]\d*$/.test(n)&&+n<=500,d=data.daily,twice=set.length<times.length&&!times.includes('');
  const same=!!d&&set.join()===d.times.join()&&set.length===times.length&&+n===d.limit;
  $('dsave').disabled=!d||!fine||times.includes('')||twice||same;$('ddrop').disabled=!d||same;
  $('dtotal').textContent=times.includes('')?'Pick a time for each line.':twice?'The same time is there twice.':!fine?'The most new letters per run is a number from 1 to 500.':
    times.length>1?'Up to '+n*times.length+' new letters a day: '+times.length+' runs of '+n+'. Email providers limit how many you may send in a day.':''}
async function saveDaily(){const r=await go('schedule',{at:timesTyped().join(','),limit:v('dm')});if(r&&!r.code){dailyEdited=false;settingsBox()}}
async function switchDaily(box){
  if(!box.checked&&!confirm('Turn the daily task off?\n\nNo letters, reminders or answers go out and no replies are read until you turn it on again, or press Run daily task now. Its times are kept.')){box.checked=true;return}
  const r=await go('schedule',{switch:box.checked?'on':'off'});if(!r||r.code)settingsBox()}
$('bm').onclick=e=>{e.preventDefault();$('out').textContent='Drag the Fill this form button to your bookmarks bar, then click it there when a broker form is open.'};
$('q').oninput=()=>data&&rows();$('f').onchange=e=>show(e.target.value);
// The daily run and Thunderbird change things while the page is open. A small look every few seconds says whether
// anything did, and only then is the page drawn again; not while the tab is hidden, or a button's work is running.
let looking=false,lost=false;
async function look(){
  if(!$('who')){clearInterval(looker);return}  // stopped or restarting
  if(document.hidden||looking||$('busy').classList.contains('on'))return;
  if(inUse())return;  // a redraw would wipe the highlight or close the drop-down; one left behind holds it for two minutes
  looking=true;
  try{const now=await api('/api/stamp');if(lost||!data||now.stamp!==data.stamp){lost=false;await load(true)}}
  catch(e){lost=true;if($('who'))$('who').textContent='The dashboard has stopped. Start it again %AGAIN%.'}
  finally{looking=false}
}
document.addEventListener('visibilitychange',look);
// Held open while this tab is: when the last one closes, the dashboard stops by itself.
function hold(){if(!$('who'))return;const s=new WebSocket('ws://'+location.host+'/api/tab?t='+encodeURIComponent(KEY));s.onclose=()=>setTimeout(hold,2000)}
hold();
load();const looker=setInterval(look,5000);
</script></body></html>'''.replace('%AGAIN%', 'from its shortcut on your desktop' if storage.windows() else 'with its command in a terminal').replace('%REOPEN%', '; open it again from its desktop shortcut' if storage.windows() else '').replace(
    '%NODAILY%', 'No daily run is set up. Run Setup.cmd to create one.' if storage.windows() else 'No daily run is set up. To have one, run in a terminal: python3 anti_data_broker.py install').replace('%SETTABLE%', json.dumps(manage.STATUSES)).replace('%MOST_TIMES%', str(winsys.MOST_TIMES)).replace('%LEAST_AGAIN%', str(tracker.LEAST_AGAIN)).replace('%MOST_AGAIN%', str(tracker.MOST_AGAIN))
