"""The bridge to Thunderbird, for every address you reach through it instead of with an app password: the suggested way
for any address but a Gmail one, whatever its provider. It reads and sends exactly as with an app password.

Here: the messages between the add-on and this program, installing the add-on, its log and its place on the dashboard.
Our add-on from version 2.0 is asked directly: tbmail.py. An earlier one, which Thunderbird keeps where it is too old
for 2.0, asks for its work itself, every 30 seconds: that is most of this file.

Thunderbird signs in to them with the provider's own window. Our add-on for it hands their mail to the tool and sends
the tool's letters from the address of your requests. They talk the way browsers let add-ons talk to a program on the
same computer ("native messaging"): Thunderbird starts this program itself and passes messages over its input and
output. Nothing listens on the network.

The add-on only reads mail and sends the letters handed to it here. It never moves, deletes or marks anything, and
here every letter is checked against what is waiting to go, exactly as when the tool sends through Gmail."""

import base64
import json
import os
import re
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from . import clock, errors, inbound, keep, mailboxes, person, records, storage, tracker, updater

HOST_NAME = 'anti_data_broker'
ADDON_ID = 'thunderbird-bridge@anti-data-broker.invalid'
SOURCE = Path(__file__).resolve().parent / 'thunderbird'
REGISTRY_KEY = 'Software\\Mozilla\\NativeMessagingHosts\\' + HOST_NAME
MAX_FRAME = 8 * 1024 * 1024  # one message from the add-on: a mail of up to 5 MB, base64'd
DAYS_BACK = 30
STUCK = 30 * 60  # a letter handed out this long ago and never reported: it may or may not have gone
QUIET_DAYS = 2
LISTEN_MS = 30000  # how often the add-on asks whether a round is wanted now
WAIT = 150  # seconds Check inbox or Send waits for Thunderbird's round, at most
NEWS = 100  # what the add-on read and sent lately, kept for whoever is waiting on it


def folder():
    return storage.home() / 'thunderbird'


# --- Messages over input and output: four bytes of length (little-endian), then JSON in UTF-8 -------------------------

def read_frame(stream):
    """The next message, or None when Thunderbird closed the connection."""
    head = stream.read(4)
    if len(head) < 4:
        return None
    size = struct.unpack('<I', head)[0]
    if size > MAX_FRAME:
        raise errors.Oops('A message from Thunderbird was too big (' + str(size) + ' bytes).')
    body = stream.read(size)
    if len(body) < size:
        return None
    return json.loads(body.decode('utf-8'))


def write_frame(stream, message):
    body = json.dumps(message, ensure_ascii=False).encode('utf-8')
    stream.write(struct.pack('<I', len(body)) + body)
    stream.flush()


# --- What the add-on asks, and the answers ------------------------------------------------------------------------------

def bridge(state):
    return state.setdefault('thunderbird', {})


def note_problem(state, text):
    bridge(state)['problem'] = text


def hello(state, message):
    """The add-on started: which of its identities are your addresses, and which of yours it has no account for."""
    wanted, have = mailboxes.via_thunderbird(state), {}
    for identity in message.get('identities') or []:
        address = str(identity.get('email') or '').strip().lower()
        if address and address not in have:
            have[address] = {'identityId': str(identity.get('id') or ''), 'accountId': str(identity.get('accountId') or '')}
    main = str((state.get('profile') or {}).get('email', '')).strip().lower()
    missing = [a for a in wanted if a not in have]
    state.pop('tb_hello', None)  # what Setup asked for: the accounts, told again
    info = bridge(state)
    info.update(seen_at=int(clock.now()), thunderbird=str(message.get('thunderbird') or '')[:40], addon=str(message.get('version') or '')[:20],
                accounts=sorted(a for a in wanted if a in have))
    info['problem'] = ('Thunderbird has no account for ' + ', '.join(missing) + '. Add it in Thunderbird (Account Settings, then Add Mail Account).') if missing else ''
    return {'addresses': [dict(have[a], email=a, main=a == main) for a in wanted if a in have], 'missing': missing,
            'days': DAYS_BACK, 'minutes': 10, 'listen': LISTEN_MS, 'max_bytes': inbound.READ_FILE_LIMIT}


def same_id(ident):
    return '<' + str(ident or '').strip().strip('<>').strip() + '>'


def known(state, message):
    """Of these messages, the ones to hand over. From an add-on before 1.4, Thunderbird's IDs only: those not read yet.
    Now each comes with its sender and subject, and the choice is the one an inbox check makes in Gmail: only mail
    whose sender and subject look like mail about your requests (a broker's domain, a reference, a privacy-form
    service) is handed over, and asked for again each round until it is read, so a sender you later say is a broker's
    is read next round. A reply ("Re: ...") seen for the first time is handed over once too: whether it answers one of
    your letters shows only in headers Thunderbird does not list. The rest of your mail is never downloaded."""
    seen = set(state.get('read', []))
    if message.get('items') is None:
        return {'new': [i for i in (message.get('ids') or [])[:2000] if same_id(i) not in seen]}
    address = str(message.get('account') or '').strip().lower()
    lookup = address != str((state.get('profile') or {}).get('email', '')).strip().lower()
    ctx, new = inbound.reading_context(state), []
    for item in (message.get('items') or [])[:10000]:
        ident = str(item.get('id') or '')
        if not ident or same_id(ident) in seen and (ctx['earlier'] is None or keep.key(same_id(ident)) in ctx['earlier']):  # read before, and kept
            if not ident or not about_requests(ctx, item, lookup):  # unless a form service's mail is to be looked at twice
                continue
        if item.get('fresh') and REPLY.match(str(item.get('subject') or '')) or about_requests(ctx, item, lookup):
            new.append(ident)
    return {'new': new}


REPLY = re.compile(r'\s*(?:re|aw|sv|antw|r)\s*(?:\[\d+\])?\s*:', re.IGNORECASE)


def about_requests(ctx, item, lookup):
    """Whether a message's sender and subject alone make it worth reading, as an inbox check in Gmail decides."""
    subject = str(item.get('subject') or '')
    head = {'From': str(item.get('from') or ''), 'Subject': subject, 'Message-ID': same_id(item.get('id')), 'In-Reply-To': '', 'References': ''}
    try:
        arrived = float(item.get('date') or 0) / 1000 or None
        return bool(inbound.choose(ctx, head, arrived, 'req-' in subject.lower(), lookup))
    except (TypeError, ValueError):
        return False


def mail(state, message):
    """Whole messages from one of your addresses: each read exactly as one found in Gmail is."""
    address = str(message.get('account') or '').strip().lower()
    if address not in mailboxes.via_thunderbird(state):
        return {'error': 'That address is not one the tool reads through Thunderbird.'}
    main = str(state['profile'].get('email', '')).strip().lower()
    ctx, found = inbound.reading_context(state), []
    for item in (message.get('items') or [])[:50]:
        try:
            raw = base64.b64decode(str(item.get('raw') or ''), validate=True)
        except (ValueError, TypeError):
            continue
        if not raw or len(raw) > inbound.READ_FILE_LIMIT:
            continue
        result = inbound.place_message(state, raw, lookup=address != main, ctx=ctx)
        if result:
            found.append(result.get('broker', '') + ': ' + str(result.get('meaning', ''))[:300])
    reader = bridge(state).setdefault('addresses', {}).setdefault(address, {})
    reader.update(last_read=int(clock.now()), problem='')
    note_found(state, address, found)
    return {'read': len(message.get('items') or []), 'found': len(found)}


def took(state, address, results, by_itself):
    """What was read from an address through the add-on from 2.0. `by_itself`: not in an inbox check of yours."""
    note_found(state, address, [r.get('broker', '') + ': ' + str(r.get('meaning', ''))[:300] for r in results], by_itself)


def note_found(state, address, found, count=True):
    if found:
        if count:
            bridge(state)['replies'] = bridge(state).get('replies', 0) + len(found)  # for the daily run's total
        tally(state, 'replies', len(found))
        log('Read from ' + address + ':\n  ' + '\n  '.join(found))
        bridge(state)['found'] = (bridge(state).get('found') or [])[-49:] + [clock.day(clock.now()) + ' ' + line for line in found][-50:]
        for line in found:
            news(state, line)


def letter_key(item):
    return item['ref'] + ':' + item['label']


ADDRESS = re.compile(r'[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;"]+')


def outgoing(state, message):
    """The next letter to send, or none. One at a time, and a letter handed out is never handed out again until the
    add-on says what happened to it: Thunderbird crashing between sending and saying so must never send it twice."""
    main = str((state.get('profile') or {}).get('email', '')).strip().lower()
    test = state.get('tb_test')
    if test and not test.get('handed'):
        test['handed'] = int(clock.now())
        return {'letter': {'ref': 'test', 'label': 'test', 'to': main if '@' in main else test['to'], 'from': main, 'identity': main,
                           'subject': 'Anti Data Broker: Thunderbird sending test', 'body': 'This test was sent by the Anti Data Broker add-on in Thunderbird. Nothing else to do.\n'}}
    ask = state.get('tb_send')
    if not ask or not mailboxes.main_via_thunderbird(state):
        return {'letter': None}
    waiting = {letter_key(i): i for i in tracker.to_send(state, ask.get('limit', 0))}
    pending = ask.get('pending')
    if pending:
        if pending['key'] not in {letter_key(i) for i in records.unsent(state)}:  # recorded some other way since
            ask.pop('pending')
        else:
            if clock.now() - pending['at'] > STUCK:
                note_problem(state, 'Thunderbird did not say whether ' + pending['key'].split(':')[0] + ' went. Look in its Sent folder: if it is there, '
                             'run "sent ' + pending['key'] + '"; if not, press Send again on the dashboard.')
                state.pop('tb_send')
            return {'letter': None}
    tried = set(ask.get('tried') or [])
    for key, item in waiting.items():
        if key in tried:
            continue
        if not ADDRESS.fullmatch(str(item.get('to') or '')):
            ask.setdefault('tried', []).append(key)
            continue
        ask['pending'] = {'key': key, 'at': int(clock.now())}
        return {'letter': {'ref': item['ref'], 'label': item['label'], 'to': item['to'], 'from': item['sender'], 'identity': main,
                           'subject': item['subject'], 'body': item['body']}}
    state.pop('tb_send', None)
    return {'letter': None}


def sent(state, message):
    """The add-on sent a letter: recorded the way one sent through Gmail is, with its Message-ID."""
    key, ident = str(message.get('ref', '')) + ':' + str(message.get('label', '')), same_id(message.get('headerMessageId'))
    if key == 'test:test' and state.get('tb_test'):
        state['tb_test'].update(message_id=ident, sent_at=int(clock.now()))
        return {'ok': True}
    ask = state.get('tb_send') or {}
    if (ask.get('pending') or {}).get('key') != key:
        return {'ok': False, 'error': 'That letter was not handed out.'}
    item = next((i for i in records.unsent(state) if letter_key(i) == key), None)
    ask.pop('pending', None)
    if not item:
        return {'ok': False, 'error': 'That letter is not waiting any more.'}
    done = tracker.record_send(state, dict(item, message_id=ident if ident != '<>' else None))
    if item['label'] == 'request':
        ask['limit'] = max(0, ask.get('limit', 0) - 1)
    bridge(state)['problem'] = ''
    bridge(state)['last_sent'] = int(clock.now())
    bridge(state)['sent'] = bridge(state).get('sent', 0) + 1  # for the daily run's total
    tally(state, 'sent')
    log('Sent through Thunderbird: ' + ', '.join(done))
    news(state, 'Sent: ' + ', '.join(done), 'sent')
    return {'ok': True}


def send_failed(state, message):
    """Thunderbird could not send it. The batch stops, the letter stays waiting, and the dashboard says why: a refused
    sign-in or a sending limit would only fail again for the rest."""
    key, why = str(message.get('ref', '')) + ':' + str(message.get('label', '')), str(message.get('error') or 'no reason given')[:300]
    if key == 'test:test' and state.get('tb_test'):
        state['tb_test'].update(error=why)
        return {'ok': True}
    state.pop('tb_send', None)
    note_problem(state, 'Thunderbird could not send ' + key.split(':')[0] + ': ' + why + ' Nothing else was sent; it is tried again at the next send.')
    trouble('Not sent: ' + key + ': ' + why)
    news(state, 'Thunderbird could not send ' + key.split(':')[0] + ': ' + why + ' Nothing else was sent.', 'problem')
    return {'ok': True}


def report(state, message):
    """What the add-on saw, or what went wrong in it: for the log, and the dashboard when it is a problem."""
    if message.get('stage'):
        step('Add-on: ' + str(message['stage'])[:300])
    elif message.get('error'):
        note_problem(state, 'The Thunderbird add-on hit a problem: ' + str(message['error']).splitlines()[0][:300])
        trouble('Add-on error: ' + str(message['error'])[:1500])
    else:
        step(str(message.get('account', ''))[:80] + ': folders ' + ', '.join(str(f)[:60] for f in (message.get('folders') or [])[:6]) +
            '; ' + str(int(message.get('messages') or 0)) + ' messages in the last ' + str(DAYS_BACK) + ' days, ' + str(int(message.get('fresh') or 0)) + ' new')
    return {'ok': True}


def news(state, line, kind='read'):
    info = bridge(state)
    info['news'] = (info.get('news') or [])[-(NEWS - 1):] + [{'at': clock.now(), 'kind': kind, 'line': line}]


# --- Rounds you asked for: Check inbox and Send act now, as with Gmail, and wait to show what Thunderbird did ----------

DAILY = None  # in a daily run: its own counts, to add what Thunderbird read and sent once it is done
ASKED = None  # when this run asked for a round, if it did: the command waits for it once it lets go of the state


def wake_up(state, what):
    """Ask the add-on for a round now (it asks every 30 seconds whether one is wanted). Returns when, or None when no
    address goes through Thunderbird."""
    global ASKED
    from . import tbmail
    if not mailboxes.via_thunderbird(state) or tbmail.direct(state):  # that one is asked directly, by the command itself
        return None
    asked = clock.now()
    ask = state.get('tb_wake') or {}
    state['tb_wake'] = {'at': asked, 'what': sorted(set(ask.get('what') or []) | {what})}
    ASKED = asked
    return asked


def ask_hello(state):
    """Ask the add-on to tell its accounts again (it looks every 30 seconds): Setup, when Thunderbird is open already."""
    state['tb_hello'] = int(clock.now())


def wake(state, message):
    """The add-on asks whether a round is wanted now."""
    return {'go': bool(state.get('tb_wake')), 'hello': bool(state.get('tb_hello'))}


def begin(state, message):
    if STEPS:  # Thunderbird never said how the last one ended
        trouble('That check did not finish.')
    bridge(state)['round_started'] = clock.now()
    return {'ok': True}


def done(state, message):
    """A round ended: what was asked before it began is answered."""
    info = bridge(state)
    started = info.get('round_started') or 0
    if (state.get('tb_wake') or {}).get('at', 0) <= started:
        state.pop('tb_wake', None)
    info['round_done'] = clock.now()
    STEPS.clear()  # it went well: nothing to write
    tally(state, 'checks')
    tally(state, 'problems', TROUBLE[0])
    TROUBLE[0] = 0
    return {'ok': True}


def wait_for_round(asked, write=print, limit=WAIT, load=storage.load, sleep=time.sleep, start=None, quiet=False):
    """After a command asked for a round and let go of the state: wait for Thunderbird to do it, and say what it read
    and sent. Thunderbird is started, minimised, if it is not open. Never longer than `limit` seconds.
    `quiet`, for the daily run, says only what went wrong: what Thunderbird read and sent is in the run's own
    counts. It waits on for as long as letters keep going out."""
    note = (start or start_minimised)()
    if note and not (quiet and note == STARTED):
        write(note)
    if not quiet:
        write('Asked Thunderbird to read' + (' and send' if 'send' in ((load().get('tb_wake') or {}).get('what') or []) else '') + ' now. Waiting for it (up to ' + str(limit // 60) + ' minutes)...')
    until, gone = time.monotonic() + limit, None
    while True:
        try:
            info = load().get('thunderbird') or {}
        except errors.Oops:
            info = {}
        if (info.get('round_started') or 0) >= asked and (info.get('round_done') or 0) >= (info.get('round_started') or 0):
            break
        if quiet and info.get('sent', 0) != gone:
            until, gone = time.monotonic() + limit, info.get('sent', 0)
        if time.monotonic() >= until:
            write('Thunderbird has not finished yet. It carries on by itself; what it reads and sends shows on the dashboard.')
            return False
        sleep(2)
    lines = [n['line'] for n in info.get('news') or [] if n.get('at', 0) >= asked]
    if not quiet:
        write('Thunderbird: ' + ('\n\n'.join(lines) if lines else 'nothing new about your requests.'))
    if info.get('problem'):
        write(info['problem'])
    return True


def follow_up(write=print):
    """Called by a command once it let go of the state: if it asked Thunderbird for a round, wait for it."""
    global ASKED, DAILY
    asked, daily, ASKED, DAILY = ASKED, DAILY, None, None
    if asked is None:
        return
    if not daily:
        wait_for_round(asked, write)
        return
    wrong = []  # said after the counts
    wait_for_round(asked, wrong.append, quiet=True)
    if daily['done']:
        try:
            state = storage.load()
            daily['done']['waiting_to_send'] = len(records.unsent(state))
            daily['show'](daily['done'], bridge(state).get('sent', 0) - daily['sent'])
        except errors.Oops as problem:
            daily['show'](daily['done'])
            wrong.append('What Thunderbird sent is not counted: ' + str(problem))
    for line in wrong:
        write(line)
    if daily['read'] is not None:
        count = daily['read']
        try:
            count += through_thunderbird()
        except errors.Oops:  # your records are busy: Thunderbird's are counted in the next daily run
            pass
        write(inbound.replies_line(count))


def through_thunderbird():
    """For the daily run's count: the replies Thunderbird read since the last daily run (it reads every ten minutes, so
    most came in before this run asked). What it reads later counts for the next one."""
    with storage.one_at_a_time(wait=60):
        state = storage.load()
        info = bridge(state)
        count = info.get('replies', 0) - info.get('replies_told', 0)
        info['replies_told'] = info.get('replies', 0)
        storage.save(state)
    return count


SAVES = ('report', 'hello', 'mail', 'outgoing', 'sent', 'send_failed', 'begin', 'done')
HANDLERS = {'hello': hello, 'known': known, 'mail': mail, 'outgoing': outgoing, 'sent': sent, 'send_failed': send_failed, 'report': report,
            'wake': wake, 'begin': begin, 'done': done}


def handle(state, message):
    """One message from the add-on, answered. The answer carries the message's id back."""
    kind = str(message.get('type') or '')
    if kind == 'ping':
        return {'id': message.get('id'), 'pong': True}
    if not state.get('profile'):
        return {'id': message.get('id'), 'error': 'The tool is not set up yet: run Setup.cmd.'}
    answer = HANDLERS[kind](state, message) if kind in HANDLERS else {'error': 'Unknown message: ' + kind[:40]}
    answer['id'] = message.get('id')
    return answer


# A check that goes well is one of a hundred a day, so its steps are not written: they are held until it ends, and
# written only when something goes wrong before that. tally() gives the day's checks in one line.
STEPS = []  # the steps of the check under way, each with its time
MOST_STEPS = 200
TROUBLE = [0]  # problems since the last check that ended, for the day's line


def write_log(lines):
    try:
        with open(storage.log_file('thunderbird.log'), 'a', encoding='utf-8', errors='replace') as out:
            out.write(''.join(line + '\n' for line in lines))
    except OSError:
        pass


def stamped(text):
    return time.strftime('%Y-%m-%d %H:%M ') + text


def log(text):
    write_log([stamped(text)])


def step(text):
    STEPS.append(stamped(text))
    del STEPS[:-MOST_STEPS]


def log_with_steps(text):
    """A check stopped before its end: what it had done, then why it stopped."""
    write_log(STEPS + [stamped(text)])
    STEPS.clear()


def trouble(text):
    TROUBLE[0] += 1
    log_with_steps(text)


def tally(state, what='', count=1):
    """Count something for today. The first count of a new day writes the line of the last day that had any."""
    info, today = bridge(state), clock.day(clock.now())
    day = info.get('tally') or {}
    if day.get('day') != today:
        if day.get('checks'):
            words = lambda n, one, many: str(n or 'no') + ' ' + (one if n == 1 else many)
            log('On ' + day['day'] + ': ' + ', '.join((words(day['checks'], 'check', 'checks'), words(day.get('replies', 0), 'new reply', 'new replies'),
                                                       words(day.get('sent', 0), 'letter sent', 'letters sent'), words(day.get('problems', 0), 'problem', 'problems'))) + '.')
        day = info['tally'] = {'day': today}
    if what and count:
        day[what] = day.get(what, 0) + count


def serve(stdin=None, stdout=None):
    """Thunderbird started us: answer the add-on until it goes. Every message is handled with the state locked, as any
    command is, and nothing but answers goes to the output."""
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    quiet = open(os.devnull, 'w')
    sys.stdout = sys.stderr = quiet  # a stray print would break the connection
    try:
        return answer_all(stdin, stdout)
    finally:
        quiet.close()


def answer_all(stdin, stdout):
    from . import extension, tbmail
    first = True
    while True:
        try:
            message = read_frame(stdin)
        except (ValueError, errors.Oops) as problem:
            trouble('Bad message: ' + str(problem)[:200])
            return 1
        except Exception as problem:
            trouble('Could not read from Thunderbird: ' + (str(problem) or type(problem).__name__)[:200])
            return 1
        if first:
            if message and message.get('type') == 'hello' and extension.version(message.get('version')) >= extension.version(tbmail.FIRST):
                return tbmail.serve(stdin, stdout, message)
            log('Thunderbird started the bridge.')
            first = False
        if message is None:
            log_with_steps('Thunderbird closed the bridge.')
            return 0
        if message.get('type') not in ('known', 'report', 'mail', 'outgoing', 'wake', 'begin', 'done'):
            log('Got ' + str(message.get('type'))[:20] + '.')
        if message.get('type') == 'wake' and (updater.running_old() or updater.files_changed()):  # the program was updated: end, and the add-on starts the new one
            log('The program was updated: the bridge restarts with it.')
            return 0
        if message.get('type') == 'wake':  # every 30 seconds: a look, without the lock a command may be holding
            try:
                write_frame(stdout, handle(storage.load(), message))
            except Exception as problem:
                write_frame(stdout, {'id': message.get('id'), 'error': (str(problem) or type(problem).__name__)[:300]})
            continue
        try:
            with storage.one_at_a_time(wait=60):
                state = storage.load()
                answer = handle(state, message)
                if message.get('type') in SAVES:
                    storage.save(state)
        except Exception as problem:  # one bad message is answered and the connection stays up
            trouble('Could not handle ' + str(message.get('type'))[:20] + ': ' + (str(problem) or type(problem).__name__)[:300])
            answer = {'id': message.get('id'), 'error': (str(problem) or type(problem).__name__)[:300]}
        write_frame(stdout, answer)


# --- Installing: the add-on file, and telling Thunderbird where this program is ------------------------------------------

def addon_version():
    """The add-on version this copy comes with: the newest there is."""
    return json.loads((SOURCE / 'manifest.json').read_text(encoding='utf-8'))['version']


def build_xpi():
    """The add-on as Thunderbird installs it from a file."""
    where = folder()
    where.mkdir(parents=True, exist_ok=True)
    version = addon_version()
    target = where / ('anti-data-broker-' + version + '.xpi')  # Thunderbird may hold an earlier one open
    write_xpi(target)
    return target


def write_xpi(target):
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as out:
        out.writestr('manifest.json', json.dumps(addon_manifest(), indent=2) + '\n')
        for name in ('background.js', 'setup.html', 'setup.js'):
            out.write(SOURCE / name, name)


XPI = 'anti-data-broker.xpi'  # the add-on's file in every GitHub release
UPDATES = 'thunderbird-updates.json'  # what Thunderbird reads to find a newer add-on


def addon_manifest():
    """The add-on's manifest. With an update source set, it names where Thunderbird looks for a newer add-on (the
    latest GitHub release), and Thunderbird installs one from there by itself, about once a day."""
    manifest = json.loads((SOURCE / 'manifest.json').read_text(encoding='utf-8'))
    if updater.repo():
        manifest['browser_specific_settings']['gecko']['update_url'] = 'https://github.com/' + updater.repo() + '/releases/latest/download/' + UPDATES
    return manifest


def updates_file(tag):
    """thunderbird-updates.json for the release `tag`: the add-on's version there, the file to install, and the oldest
    Thunderbird it is for: an older one is not offered it, and keeps the add-on it has."""
    manifest = addon_manifest()
    gecko = manifest['browser_specific_settings']['gecko']
    return {'addons': {gecko['id']: {'updates': [
        {'version': manifest['version'], 'applications': {'gecko': {'strict_min_version': gecko['strict_min_version']}}, 'update_link': 'https://github.com/' + updater.repo() + '/releases/download/' + tag + '/' + XPI}]}}}


def host_script():
    """The small file Thunderbird runs to start this program: this Python, and this copy of the tool."""
    from . import winsys
    where = folder()
    where.mkdir(parents=True, exist_ok=True)
    script = where / 'thunderbird_host.bat'
    # A batch file is read in the PC's old code page unless told otherwise, which garbles a folder such as "José"; and
    # a % in it stands for a variable unless doubled.
    plain = lambda path: str(path).replace('%', '%%')
    lines = ['@echo off', 'chcp 65001 >nul <nul', 'set "FDB_HOME=' + plain(storage.home()) + '"',
             '"' + plain(winsys.python(windowless=False)) + '" -I "' + plain(winsys.launcher()) + '" tbhost']
    script.write_bytes(('\r\n'.join(lines) + '\r\n').encode('utf-8'))
    return script


def manifest():
    return {'name': HOST_NAME, 'description': 'Anti Data Broker: reads and sends mail through Thunderbird', 'path': str(host_script()),
            'type': 'stdio', 'allowed_extensions': [ADDON_ID]}


def registered(reg=None):
    """The manifest file that tells Thunderbird which program to start, for this Windows account, or ''."""
    if reg is None:
        try:
            import winreg as reg
        except ImportError:
            return ''
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, REGISTRY_KEY) as key:
            return str(reg.QueryValueEx(key, '')[0])
    except OSError:
        return ''


def same_file(one, other):
    return os.path.normcase(os.path.abspath(str(one))) == os.path.normcase(os.path.abspath(str(other)))


def points_elsewhere():
    """Thunderbird starts no program, or another one than this copy. It can be connected to one copy at a time."""
    named = registered()
    return not named or not same_file(named, folder() / (HOST_NAME + '.json'))


def other_copy():
    """The folder of another copy of this program that Thunderbird is connected to, or ''. A copy that is gone is none."""
    named = registered()
    if not named or not points_elsewhere() or not Path(named).is_file():
        return ''
    data = Path(named).parent.parent
    return str(data.parent if data.name.lower() == 'data' else data)


def taken_by(other):
    return ('Thunderbird is connected to another copy of Anti Data Broker, in ' + other + '. It can only be connected to one at a time, so this copy cannot '
            'read or send through it.')


TAKE_IT = 'To use it here, open "Your info and Settings" in the dashboard and press "Connect Thunderbird to this copy".'


def connect_here():
    """Point Thunderbird at this copy, because you asked for it. What to do next."""
    other = other_copy()
    register()
    return ('Thunderbird now belongs to this copy.' + (' The copy in ' + other + ' cannot use it any more.' if other else '') +
            ' Close Thunderbird completely and open it again: it stays connected as before until then.')


def register(reg=None):
    """Tell Thunderbird where the program is, for your Windows account only. Returns the manifest file."""
    file = folder() / (HOST_NAME + '.json')
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(manifest(), indent=2) + '\n', encoding='utf-8')
    if reg is None:
        import winreg as reg
    with reg.CreateKey(reg.HKEY_CURRENT_USER, REGISTRY_KEY) as key:
        reg.SetValueEx(key, '', 0, reg.REG_SZ, str(file))
    return file


def unregister(reg=None):
    """Stop Thunderbird starting this copy. Another copy's registration (it names its own folder) stays."""
    if reg is None:
        try:
            import winreg as reg
        except ImportError:
            return False
    named = registered(reg)
    if not named or not same_file(named, folder() / (HOST_NAME + '.json')):
        return False
    try:
        reg.DeleteKey(reg.HKEY_CURRENT_USER, REGISTRY_KEY)
        return True
    except OSError:
        return False


def thunderbird_exe(reg=None):
    """Where Thunderbird is installed, or None."""
    if reg is None:
        try:
            import winreg as reg
        except ImportError:
            return None
    for hive in (reg.HKEY_CURRENT_USER, reg.HKEY_LOCAL_MACHINE):
        try:
            with reg.OpenKey(hive, 'Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\thunderbird.exe') as key:
                found = reg.QueryValueEx(key, '')[0]
            if found and Path(found.strip('"')).is_file():
                return Path(found.strip('"'))
        except OSError:
            pass
    for base in (os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)'), os.environ.get('LOCALAPPDATA') and str(Path(os.environ['LOCALAPPDATA']) / 'Programs')):
        if base and (Path(base) / 'Mozilla Thunderbird' / 'thunderbird.exe').is_file():
            return Path(base) / 'Mozilla Thunderbird' / 'thunderbird.exe'
    return None


def running(run=subprocess.run):
    try:
        done = run(['tasklist', '/FI', 'IMAGENAME eq thunderbird.exe', '/NH'], capture_output=True, text=True, timeout=20,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return 'thunderbird.exe' in (done.stdout or '').lower()


STARTED = 'Thunderbird was started, minimised, to read and send for you.'


def start_minimised(run=subprocess.run, popen=subprocess.Popen):
    """Start Thunderbird minimised, if it is installed and not running already. Returns a note, or ''."""
    exe = thunderbird_exe()
    if not exe:
        return 'Thunderbird is not installed, so nothing was read or sent through it: run Setup.cmd.'
    if running(run):
        return ''
    info = None
    if os.name == 'nt':
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 7  # minimised, and not taking the focus
    try:
        popen([str(exe)], startupinfo=info, close_fds=True)
    except OSError as problem:
        return 'Thunderbird would not start: ' + str(problem)[:120]
    return STARTED


# Thunderbird fetches new mail for the Inbox alone unless told otherwise, and we know of no way for an add-on to change that.
JUNK_STEP = ('     Then right-click its Junk folder (it may be called Spam or Bulk), Properties, and tick "When getting new\n'
             '     messages for this account, always check this folder". Some brokers\' mail lands there.\n')
MAY_NOT_SEND = 'Thunderbird may not send your letters yet. In Thunderbird, press the Anti Data Broker button, then Allow sending.'


def status(state):
    """For the dashboard: your addresses through Thunderbird, when the add-on last spoke, and what is wrong."""
    wanted = mailboxes.via_thunderbird(state)
    if not wanted:
        return None
    info = state.get('thunderbird') or {}
    seen = info.get('seen_at') or 0
    problem = info.get('problem') or ''
    if not seen:
        problem = problem or 'The Thunderbird add-on has not connected yet. Run Setup.cmd for the steps.'
    elif clock.now() - seen > QUIET_DAYS * clock.DAY:
        problem = problem or 'Thunderbird has not been open for ' + str(int((clock.now() - seen) // clock.DAY)) + ' days, so nothing was read or sent through it.'
    main = mailboxes.main_address(state)
    if not problem and main in wanted and info.get('can_send') is False:
        problem = MAY_NOT_SEND
    ask, other = state.get('tb_send'), other_copy()
    if other:
        problem = taken_by(other)
    elif seen and points_elsewhere():
        problem = 'Thunderbird is not connected to this copy of the program any more.'
    return {'other': other, 'connect': bool(other or seen and points_elsewhere()), 'addresses': [{'email': a, 'last_read': ((info.get('addresses') or {}).get(a) or {}).get('last_read', 0)} for a in wanted],
            'seen_at': seen, 'problem': problem, 'waiting': len(tracker.to_send(state, ask.get('limit', 0))) if ask else 0,
            'main': mailboxes.main_via_thunderbird(state)}


def ask_test(state):
    """A test letter, from your address to itself, through Thunderbird: nobody else gets it."""
    main = str(person.need_profile(state).get('email', '')).strip().lower()
    if not mailboxes.main_via_thunderbird(state):
        raise errors.Oops('Your address for requests is not sent through Thunderbird, so there is nothing to test.')
    state['tb_test'] = {'to': main, 'asked_at': int(clock.now())}
    wake_up(state, 'send')
    return 'A test letter to ' + main + ' waits for Thunderbird. Run this again afterwards to see if it went.'


def test_result(state):
    test = state.get('tb_test') or {}
    if test.get('message_id'):
        return 'The test went, at ' + clock.day(test['sent_at']) + ', as ' + test['message_id'] + '. Look for it in your inbox.'
    if test.get('error'):
        return 'The test did not go: ' + test['error']
    return 'The test has not gone yet' + (' (handed to Thunderbird, waiting for its answer).' if test.get('handed') else ': is Thunderbird open, with the add-on installed?')


def do_test(state):
    """The hidden "tbtest" command: ask for a test letter, or say how the last one went."""
    from . import tbmail
    if tbmail.direct(state):
        return tbmail.send_test(state)
    test = state.get('tb_test')
    if test and (test.get('message_id') or test.get('error')):
        state.pop('tb_test')
        return test_result(dict(state, tb_test=test))
    return test_result(state) if test else ask_test(state)
