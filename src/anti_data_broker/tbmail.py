"""Mail through Thunderbird, asked for directly (the add-on from version 2.0; tbridge.py still serves an older one).

Thunderbird starts this program ("tbhost") and holds a line to it. That program, the host, opens a door for the tool's own
commands: a named pipe on this computer, not a network port, whose key lies in your data folder. So a command that checks
the inbox or sends asks Thunderbird at once and reads the answer, as it does with Gmail's server. The rules that pick mail
about your requests are the ones for Gmail too: see inbound.scan.

While Thunderbird is open the host also reads by itself: when new mail comes in, and every ten minutes."""

import base64
import concurrent.futures
import contextlib
import email.policy
import email.utils
import json
import os
import queue
import re
import secrets
import sys
import threading
import time
from email.message import EmailMessage
from multiprocessing.connection import Client, Listener

from . import clock, errors, extension, inbound, mailboxes, person, records, storage, tbridge, tracker, updater

FIRST = '2.0'  # the first add-on that can be asked
DOOR = 'door.json'
EVERY = 600  # seconds between the host's own checks
LOOK = 30  # seconds: how often the host sees whether it is time for one, or the program was updated
OPENING = 90  # seconds Thunderbird gets to start and connect
CONNECTING = 40  # and when it is open already: the add-on may be starting this program again after an update
PAUSE = 2  # between letters, as through Gmail
SENDING = 60  # seconds a letter gets to go
FAILED_IN_A_ROW = 2  # letters, then it is likely more than one letter's trouble
LATE, CLOSED = 'Thunderbird did not answer in time.', 'Thunderbird was closed.'
LARGEST = 64 * 1024 * 1024
WRONG = []  # what went wrong with one of your other addresses in this run, for the command to say


class Refused(errors.Oops):
    """The add-on answered, with a reason. `before`: said before the letter was handed over, so it did not go."""
    before = False


def direct(state):
    """Whether the add-on you have can be asked directly."""
    return extension.version((state.get('thunderbird') or {}).get('addon') or '0') >= extension.version(FIRST)


# --- The host: the program Thunderbird started ----------------------------------------------------------------------------

class Host:
    def __init__(self, stdin, stdout):
        self.stdin, self.stdout = stdin, stdout
        self.lock, self.waiting, self.number, self.jobs = threading.Lock(), {}, 0, queue.Queue()
        self.next_check, self.door, self.over = 0, None, False

    def write(self, message):
        with self.lock:
            tbridge.write_frame(self.stdout, message)

    def start(self, what, details):
        """Ask the add-on for something. Returns a future with its answer."""
        future = concurrent.futures.Future()
        with self.lock:
            if self.over:
                future.set_result({'error': CLOSED})
                return future
            self.number += 1
            number = self.number
            self.waiting[number] = future
        try:
            self.write(dict(details, ask=number, do=what))
        except (OSError, ValueError):
            self.waiting.pop(number, None)
            future.set_result({'error': CLOSED})
        return future

    def ask(self, what, seconds=120, **details):
        """The same way in as Link.ask, for the host itself."""
        try:
            return answered(self.start(what, details).result(seconds))
        except concurrent.futures.TimeoutError:
            raise errors.Oops(LATE) from None

    def run(self, message):
        """Take the add-on's messages until Thunderbird closes the line. `message` is the first, already read."""
        worker = threading.Thread(target=self.work, daemon=True)
        for one in (threading.Thread(target=self.open_door, daemon=True), worker):
            one.start()
        try:
            while message is not None:
                if 'answer' in message:
                    future = self.waiting.pop(message['answer'], None)
                    if future:
                        future.set_result(message)
                elif message.get('type') == 'hello':
                    self.jobs.put(message)
                elif message.get('type') == 'mail_came':
                    self.jobs.put({'type': 'check'})
                message = tbridge.read_frame(self.stdin)
            tbridge.log('Thunderbird closed the bridge.')
            return 0
        except Exception as problem:
            tbridge.trouble('Could not read from Thunderbird: ' + (str(problem) or type(problem).__name__)[:200])
            return 1
        finally:
            self.shut_door()
            with self.lock:
                self.over = True
            while self.waiting:  # nobody is left to answer
                self.waiting.popitem()[1].set_result({'error': CLOSED})
            self.jobs.put(None)
            worker.join(15)  # what it was saving is saved

    # The door for the tool's own commands.

    def open_door(self):
        key = secrets.token_bytes(32)
        name = r'\\.\pipe\anti-data-broker-' + secrets.token_hex(16) if os.name == 'nt' else None
        with Listener(name, 'AF_PIPE' if os.name == 'nt' else 'AF_UNIX', authkey=key) as door:
            file = tbridge.folder() / DOOR
            file.parent.mkdir(parents=True, exist_ok=True)
            fresh = file.with_name(DOOR + '.' + str(os.getpid()))
            fresh.write_text(json.dumps({'at': door.address, 'key': key.hex()}), encoding='utf-8')
            os.replace(fresh, file)
            self.door = door.address
            while True:
                try:
                    guest = door.accept()
                except Exception:  # one that did not know the key, or left
                    time.sleep(0.1)
                    continue
                threading.Thread(target=self.serve, args=(guest,), daemon=True).start()

    def shut_door(self):
        file = tbridge.folder() / DOOR
        with contextlib.suppress(OSError, ValueError):
            if json.loads(file.read_text(encoding='utf-8')).get('at') == self.door:  # another Thunderbird's stays
                file.unlink()

    def serve(self, guest):
        """One command's questions, passed on to the add-on one at a time."""
        with contextlib.suppress(EOFError, OSError, ValueError), guest:
            while True:
                question = json.loads(guest.recv_bytes(LARGEST).decode('utf-8'))
                try:
                    answer = self.start(question['do'], question['with']).result(float(question['seconds']))
                except concurrent.futures.TimeoutError:
                    answer = {'error': LATE}
                guest.send_bytes(json.dumps(answer).encode('utf-8'))

    # What the host does by itself. One thing at a time, and never on the thread that hears the add-on: a command that
    # holds your records may be waiting for the add-on's answer.

    def work(self):
        while True:
            try:
                job = self.jobs.get(timeout=LOOK)
            except queue.Empty:
                job = {}
            if job is None:  # Thunderbird closed
                return
            try:
                self.do(job)
            except Exception as problem:
                tbridge.trouble('Could not finish ' + str(job.get('type') or 'a look') + ': ' + (str(problem) or type(problem).__name__)[:300])

    def do(self, job):
        if job.get('type') == 'hello':
            self.write(dict(welcome(job), id=job.get('id')))
            self.next_check = 0
        if (updater.running_old() or updater.files_changed()) and not self.waiting:
            tbridge.log('The program was updated: the bridge restarts with it.')
            self.shut_door()
            os._exit(0)  # the add-on starts the new one
        if job.get('type') == 'check' or clock.now() >= self.next_check:
            self.next_check = clock.now() + EVERY
            if not check(self):
                self.next_check = clock.now() + 60


def welcome(message):
    """The add-on said which addresses Thunderbird has: noted, and answered with which of them are yours."""
    try:
        with storage.one_at_a_time(wait=60):
            state = storage.load()
            if not state.get('profile'):
                return {'error': 'The tool is not set up yet: run Setup.cmd.'}
            answer = tbridge.hello(state, message)
            tbridge.bridge(state)['can_send'] = bool(message.get('can_send'))
            for left in ('tb_send', 'tb_wake'):  # asked of an add-on before 2.0
                state.pop(left, None)
            storage.save(state)
    except errors.Oops as problem:
        return {'error': str(problem)}
    return {'addresses': [a['email'] for a in answer['addresses']], 'missing': answer['missing'], 'sends': next((a['email'] for a in answer['addresses'] if a['main']), '')}


def check(link):
    """The host's own check. Returns False when your records were busy, to try again soon."""
    state = storage.load()
    if not state.get('profile'):
        return True
    for address in mailboxes.via_thunderbird(state):  # the slow part, done before your records are held
        with contextlib.suppress(errors.Oops):
            for folder in FOLDERS:
                link.ask('list', 200, account=address, folder=folder, since=since(0), look_for=60, all=True, max_bytes=inbound.READ_FILE_LIMIT)
    try:
        with storage.one_at_a_time(wait=5):
            state = storage.load()
            found = []
            for address in mailboxes.via_thunderbird(state):
                try:
                    found += read_address(state, link, address, by_itself=True)
                except errors.Oops as problem:
                    tbridge.trouble(address.split('@')[-1] + ': ' + str(problem)[:300])
            tbridge.tally(state, 'checks')
            tbridge.tally(state, 'problems', tbridge.TROUBLE[0])
            tbridge.TROUBLE[0] = 0
            storage.save(state)
    except errors.Oops:  # a command is at work
        return False
    return True


# --- The way in for the tool's commands -----------------------------------------------------------------------------------

def answered(message):
    if message.get('error'):
        problem = Refused(str(message['error']))
        problem.before = bool(message.get('before'))
        raise problem
    return message


class Link:
    """A command's line to the host."""

    def __init__(self, line):
        self.line = line

    def ask(self, what, seconds=120, **details):
        try:
            self.line.send_bytes(json.dumps({'do': what, 'with': details, 'seconds': seconds}).encode('utf-8'))
            if not self.line.poll(seconds + 10):
                self.line.close()  # a late answer must not be taken for the next one's
                raise errors.Oops(LATE)
            return answered(json.loads(self.line.recv_bytes(LARGEST).decode('utf-8')))
        except (EOFError, OSError):
            raise errors.Oops('Thunderbird was closed, or the line to its add-on broke.') from None

    def close(self):
        self.line.close()


def connect():
    """A Link when the host is there now, else None."""
    import multiprocessing
    try:
        door = json.loads((tbridge.folder() / DOOR).read_text(encoding='utf-8'))
        return Link(Client(door['at'], authkey=bytes.fromhex(door['key'])))
    except (OSError, EOFError, ValueError, KeyError, TypeError, multiprocessing.ProcessError):
        return None  # Thunderbird is closed; a door left by one that crashed leads nowhere


@contextlib.contextmanager
def line(sleep=time.sleep):
    """The line to Thunderbird. It is started, minimised, when it is closed."""
    link = connect()
    if not link:
        other = tbridge.other_copy()
        if other:
            raise errors.Oops(tbridge.taken_by(other) + ' ' + tbridge.TAKE_IT)
        note = tbridge.start_minimised()
        if note and note != tbridge.STARTED:
            raise errors.Oops(note)
        until = time.monotonic() + (OPENING if note else CONNECTING)
        while not (link := connect()):
            if time.monotonic() >= until:
                raise errors.Oops('Thunderbird is open, but the Anti Data Broker add-on in it did not answer. Close Thunderbird and open it again. If that does not help, look under Add-ons and Themes that the add-on is there and switched on.')
            sleep(0.5)
    try:
        yield link
    finally:
        link.close()


def poke():
    """Ask the add-on to tell its addresses again, when Thunderbird is open: you changed something here."""
    link = connect()
    if link:
        with contextlib.suppress(errors.Oops):
            link.ask('hello', 10)
        link.close()


# --- Reading --------------------------------------------------------------------------------------------------------------

FOLDERS = ('inbox', 'junk')


def since(first):
    """From when to look, in milliseconds: the day before your first letter, and no further back than Thunderbird is asked."""
    return int(max(first - clock.DAY, clock.now() - tbridge.DAYS_BACK * clock.DAY) * 1000)


def header(**lines):
    """A message's header lines as the reading rules take them."""
    head = EmailMessage(policy=email.policy.compat32)  # as text, whatever a sender put in them
    for name, value in lines.items():
        head[name.replace('_', '-')] = ' '.join(str(value or '').split())
    return head


class Box(inbound.Listed):
    """One of your addresses in Thunderbird, one folder at a time, for inbound.scan."""

    def __init__(self, link, address):
        self.link, self.address, self.folder, self.listed = link, address, FOLDERS[0], {}

    def heads(self, first):
        found = self.link.ask('list', 300, account=self.address, folder=self.folder, since=since(first), look_for=20, all=False, max_bytes=inbound.READ_FILE_LIMIT)
        tbridge.step(self.address + ': ' + ', '.join(str(f)[:60] for f in found['folders'][:6]) + '; ' + str(len(found['messages'])) + ' messages')
        self.listed = {one['id']: one for one in found['messages']}
        return [(one['id'], header(From=one['from'], Subject=one['subject'], Message_ID='<' + one['ident'].strip('<> ') + '>', In_Reply_To=' '.join('<' + ident + '>' for ident in re.findall(r'[^\s<>]+@[^\s<>]+', one['answers']))),
                 one['date'] / 1000 or None, one['quotes']) for one in found['messages']]

    def whole(self, number):
        """The message itself, or None: too big, moved meanwhile, or its server is out of reach. The next check tries again."""
        if self.listed[number]['size'] > inbound.READ_FILE_LIMIT:
            return None
        try:
            return base64.b64decode(self.link.ask('read', message=number)['raw']) or None
        except Refused:
            return None


def read_address(state, link, address, ctx=None, by_itself=False):
    """Read one address's Inbox and Junk, as one reached with an app password is. Returns what was found. `by_itself`:
    the host's own check, whose replies the next daily run counts."""
    ctx, out = ctx or inbound.reading_context(state), []
    box, info = Box(link, address), tbridge.bridge(state)
    mine = info.setdefault('addresses', {}).setdefault(address, {})
    try:
        for box.folder in FOLDERS:
            inbound.scan(state, ctx['profile'], box, ctx['sent'], ctx['mine'], ctx['seen'], ctx['domains'], out, lookup=address != mailboxes.main_address(state))
    except errors.Oops as problem:
        mine['problem'] = str(problem)[:300]
        raise
    finally:
        state['read'] = sorted(ctx['seen'])
        if out:
            tbridge.took(state, address, out, by_itself)
    mine.update(last_read=int(clock.now()), problem='')
    info.update(seen_at=int(clock.now()), problem='')
    tbridge.STEPS.clear()
    return out


def read_yours(state, addresses, ctx, out):
    """For an inbox check: each of these addresses, through Thunderbird. The first problem is raised after the rest are read."""
    problem = None
    try:
        with line() as link:
            for address in addresses:
                try:
                    out += read_address(state, link, address, ctx)
                except errors.Oops as failed:
                    problem = problem or failed
    except errors.Oops as failed:
        problem = failed
    if problem:
        tbridge.note_problem(state, 'Not read through Thunderbird: ' + str(problem))
        tbridge.trouble('Not read: ' + str(problem))
        raise problem


def background_replies(state):
    """How many replies the host read by itself since this was last asked: the daily run counts them with its own."""
    info = tbridge.bridge(state)
    count, info['replies_told'] = info.get('replies', 0) - info.get('replies_told', 0), info.get('replies', 0)
    return max(0, count)


def problems():
    """What went wrong with your other addresses in this run, said once."""
    said = list(WRONG)
    WRONG.clear()
    return said


# --- Sending --------------------------------------------------------------------------------------------------------------

def key_of(item):
    return item['ref'] + ':' + item['label']


def letter(state, item):
    return {'key': key_of(item), 'account': mailboxes.main_address(state), 'from': item['sender'], 'to': item['to'], 'subject': item['subject'], 'body': item['body']}


def went(state, item, ident):
    info = tbridge.bridge(state)
    if (info.get('handed') or {}).get('key') == key_of(item):
        info.pop('handed')
    info.update(problem='', last_sent=int(clock.now()))
    tbridge.tally(state, 'sent')
    done = tracker.record_send(state, dict(item, message_id=tbridge.same_id(ident) if ident else None))
    tbridge.log('Sent through Thunderbird: ' + ', '.join(done))
    return done


def send(state, limit, sleep=time.sleep):
    """Send what waits, through Thunderbird: each letter is recorded the moment Thunderbird says it went.

    When a mail server refuses a letter, Thunderbird shows a message and answers only once someone pressed OK in it; until
    then the letters after it may wait as well, and go when it is pressed. So one without an answer is put aside, neither
    sent again nor called sent until Thunderbird can say (see settle), and the next one is tried. Two in a row that fail
    stop the run, since a refused sign-in or a sending limit would only fail again."""
    done, not_taken, in_a_row = [], [], 0
    try:
        if not tracker.to_send(state, limit) and not tbridge.bridge(state).get('handed') and not tbridge.bridge(state).get('aside'):
            return done
        with line() as link:
            done += settle(state, link)
            aside = {one['key'] for one in tbridge.bridge(state).get('aside', [])}
            for number, item in enumerate(i for i in tracker.to_send(state, limit) if key_of(i) not in aside):
                if number:
                    sleep(PAUSE)
                paper = letter(state, item)
                tbridge.bridge(state)['handed'] = {**{k: paper[k] for k in ('key', 'to', 'subject', 'body')}, 'at': int(clock.now())}
                storage.save(state)  # written down first: see settle
                try:
                    ident = link.ask('send', SENDING, **paper)['messageId']
                except Refused as problem:
                    if problem.before:
                        tbridge.bridge(state).pop('handed')
                    if problem.before or str(problem) == CLOSED:
                        raise
                    why = not_sent(str(problem))
                    if str(problem) == LATE:
                        why = UNANSWERED
                        put_aside(state)
                        not_taken.append(tracker.record_refused(state, item, why, 'Not known whether this email went. '))
                    else:
                        done += settle(state, link)
                        if not any(key_of(one) == key_of(item) for one in records.unsent(state)):  # it went after all: only its copy in Sent failed
                            continue
                        not_taken.append(tracker.record_refused(state, item, why))
                    in_a_row += 1
                    if in_a_row == FAILED_IN_A_ROW:
                        raise errors.Oops(str(in_a_row) + ' letters in a row did not go. ' + ('' if why == UNANSWERED else 'The last: ') + why + '.') from None
                    continue
                in_a_row = 0
                done += went(state, item, ident)
    except errors.Oops as problem:
        tbridge.note_problem(state, 'Thunderbird could not send: ' + str(problem))
        tbridge.trouble('Not sent: ' + str(problem))
        storage.save(state)
        stopped = errors.Oops((str(len(done)) + ' sent and recorded, then it stopped. ' if done else 'Nothing was sent. ') + 'Thunderbird: ' + str(problem) + ' The rest goes with the next send; nothing is sent twice.')
        stopped.done = done + not_taken
        raise stopped from None
    if not_taken:
        tbridge.note_problem(state, 'Thunderbird could not send every letter. ' + (UNANSWERED + '.' if tbridge.bridge(state).get('aside') else 'The log of each request says why.'))
        tbridge.trouble('Not sent: ' + ', '.join(not_taken))
        storage.save(state)
    return done + not_taken


UNANSWERED = 'Thunderbird may be showing a message about it: press OK there, and the next send checks again'


def not_sent(why):
    """Thunderbird's reason, without the words every one of them has."""
    return ' '.join(re.sub(r'messages\.sendMessage failed:|Sending (?:of the message )?failed[.!]?|An error occurred while sending mail[.:]?|Please check the message(?: recipient "[^"]*")? and try again\.?', ' ', why, flags=re.I).split())[:300].rstrip('.') or 'no reason given'


def put_aside(state):
    info = tbridge.bridge(state)
    info.setdefault('aside', []).append(info.pop('handed'))


def settle(state, link):
    """Letters handed over whose answer never came (Thunderbird crashed, say, or shows a message about one). One that is
    in Sent went, and is recorded; one that is not waits as before. Without this look it could go out twice. One that
    Thunderbird still cannot say anything about stays aside. Returns what to list as done."""
    info, done = tbridge.bridge(state), []
    lost, silent = [info['handed']] if info.get('handed') else [], 0
    for one in lost + info.get('aside', [])[:]:
        try:
            found = link.ask('find', 150 if one in lost else 15, since=int((one['at'] - 300) * 1000), **{k: one[k] for k in ('key', 'to', 'subject', 'body')})
        except Refused as problem:
            if one in lost or str(problem) != LATE:
                raise
            silent += 1
            if silent == FAILED_IN_A_ROW:  # the message is still open, and the others wait behind it
                break
            continue
        if one in lost:
            info.pop('handed')
        else:
            info['aside'].remove(one)
        if not info.get('aside'):
            info.pop('aside', None)
        item = next((i for i in records.unsent(state) if key_of(i) == one['key']), None)
        if item and found.get('messageId') is not None:
            done += went(state, item, found['messageId'])
        storage.save(state)
    return done


def send_test(state):
    """The hidden "tbtest" command: a letter from your address to itself."""
    main = str(person.need_profile(state).get('email', '')).strip().lower()
    if not mailboxes.main_via_thunderbird(state):
        raise errors.Oops('Your address for requests is not sent through Thunderbird, so there is nothing to test.')
    with line() as link:
        ident = link.ask('send', 150, key='test:' + str(clock.now()), account=main, **{'from': main}, to=main, subject='Anti Data Broker: Thunderbird sending test',
                         body='This test was sent by the Anti Data Broker add-on in Thunderbird. Nothing else to do.\n')['messageId']
    return 'The test went to ' + main + ', as ' + tbridge.same_id(ident) + '. Look for it in your inbox.'


def serve(stdin, stdout, first):
    tbridge.log('Thunderbird started the bridge (add-on ' + str(first.get('version'))[:20] + ').')
    code = Host(stdin, stdout).run(first)
    sys.stdout.flush()
    return code
