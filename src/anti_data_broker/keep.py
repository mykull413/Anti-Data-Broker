"""A copy of every broker reply the tool reads, kept on this computer, as the outbox keeps every letter written.

Each reply about one of your requests is saved whole, as it came, in the "replies" folder of your data folder: an
.eml file a mail program opens, or .txt for one you pasted. Its request lists it (who, when, subject, what it said),
so the dashboard can show the conversation. A reply is kept once, however often it is looked at.

Replies read before this was added are fetched again once from your mailboxes and saved; they are not acted on
again."""

import email
import email.policy
import hashlib
import os
import re
import time

from . import addresses, clock, errors, inbound, mailopen, storage

FOLDER = 'replies'
NOT_ACTED_ON = ('stranger', 'unconfirmed')  # what a reply is listed as when it was read and changed nothing
EARLIER_DAYS = 3  # how long Thunderbird has to hand over the replies read before


def key(ident):
    return hashlib.sha256(str(ident).strip().encode('utf-8')).hexdigest()[:12]


def folder():
    place = storage.home() / FOLDER
    place.mkdir(exist_ok=True)
    storage.only_you(place, 0o700)
    return place


def kept_keys(state):
    return {item['key'] for request in state['requests'].values() for item in request.get('replies') or ()}


def keep(state, ref, raw=None, text='', ident='', kind='', how='', earlier=False):
    """Save one reply for request `ref` and list it there. Returns the file name, or '' when it was kept already."""
    request = state['requests'].get(ref)
    if not request or not (raw or str(text).strip()):
        return ''
    data = raw if raw is not None else str(text).encode('utf-8')
    ident = ident or 'sha256:' + hashlib.sha256(data).hexdigest()
    mark = key(ident)
    listed = request.setdefault('replies', [])
    before = next((item for item in listed if item['key'] == mark), None)
    if before:
        if before.get('kind') in NOT_ACTED_ON and kind:  # read again once you said whose it is
            before['kind'] = kind
        return ''
    sender, subject, at = '', '', clock.now()
    whole = raw is not None and re.match(rb'(?:[\x21-\x39\x3b-\x7e]+:.*\r?\n)+', data[:4000]) is not None
    if whole:
        try:
            message = email.message_from_bytes(data, policy=email.policy.default)
            sender, subject = addresses.sender(message['From']), addresses.printable(message['Subject'] or '')[:200]
            at = inbound.came_at(message) or at
        except (TypeError, ValueError, IndexError):
            pass
    name = ref + '-' + clock.day(at) + '-' + mark + ('.eml' if whole else '.txt')
    (folder() / name).write_bytes(data)
    listed.append({'key': mark, 'file': name, 'at': int(at), 'from': sender, 'subject': subject, 'kind': kind, 'how': how,
                   **({'earlier': True} if earlier else {})})
    listed.sort(key=lambda item: item['at'])
    return name


def start(state):
    """The first time mail is read with copies kept: the replies read before, if any, are wanted once too."""
    if 'keeping_since' not in state:
        state['keeping_since'] = int(clock.now())
        if any(request.get('sent_at') for request in state['requests'].values()) and state.get('read'):  # a new user has none
            ask_for_earlier(state)


def ask_for_earlier(state):
    """Have the next inbox checks hand over again the replies read before copies were kept, to save them."""
    state['keep_earlier'] = {'until': int(clock.now() + EARLIER_DAYS * clock.DAY), 'done': []}


def earlier(state):
    """While replies read before are being fetched again: the keys of those already dealt with. None otherwise."""
    wanted = state.get('keep_earlier')
    if not wanted:
        return None
    if wanted.get('until', 0) < clock.now():
        state.pop('keep_earlier', None)
        return None
    return kept_keys(state) | set(wanted.get('done') or ())


def done_with(state, ident):
    wanted = state.get('keep_earlier')
    if wanted is not None:
        wanted.setdefault('done', []).append(key(ident))


# --- Which saved file each line of a request's history is about, for the dashboard's View buttons ------------------

STAMP = re.compile(r'^\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2})?\s+')
LETTER = re.compile(r'^(?:Sent\b|Letter written|Written again|Form sheet written)')
ANSWER_WRITTEN = re.compile(r'^Answer written \((\w+)\)')
MAIL_SENT = re.compile(r'^(Answer [a-z ]+|Final notice|Reminder) sent\.')
REPLY = re.compile(r'^Reply: (\w+)\.')
READ_AGAIN = re.compile(r'^Their mail of (\d{4}-\d{2}-\d{2}), read again')  # the "Reply" line after it is about that same mail


LETTER_FILE = re.compile(r'^(req-[0-9a-f]{8})-(.*)\.eml$')


def written(ref):
    """The letters written for one request, by label (request, answer-wants_details, final-notice ...)."""
    place = storage.home() / 'outbox'
    if not place.is_dir():
        return {}
    return {path.name[len(ref) + 1:-4]: path.name for path in place.glob(ref + '-*.eml')}


def all_written():
    """The same for every request at once, by reference. The dashboard shows them all: looking through the folder again
    for each of hundreds of requests took it nearly two seconds."""
    place, found = storage.home() / 'outbox', {}
    for name in os.listdir(place) if place.is_dir() else []:
        named = LETTER_FILE.match(name)
        if named:
            found.setdefault(named.group(1), {})[named.group(2)] = name
    return found


def mail_file(label):
    """A history line's name for a letter ("Answer wants details", "Final notice") as its file label."""
    words = label.lower().split()
    return 'answer-' + '_'.join(words[1:]) if words[0] == 'answer' else '-'.join(words)


def reply_files(log, replies):
    """({history line: the saved reply it is about}, the replies no line is about). A reply read again under newer rules has a
    second "Reply" line: that one is about the same mail, not about the next one. The others are in the order the replies came:
    as many as possible get one, best of the same kind and day (you may have changed what a reply counts as since)."""
    lines, found = [STAMP.sub('', line) for line in log], {}
    for n, text in enumerate(lines):
        again = READ_AGAIN.match(text)
        same = [r for r in replies if clock.day(r['at']) == again.group(1)] if again else []
        if same:  # what it was read as is the next line, or comes after a line or two on what that changed
            after = next((m for m in range(n + 1, min(n + 4, len(lines))) if REPLY.match(lines[m])), None) if not text.endswith('to confirm with.') else None
            kind = REPLY.match(lines[after]).group(1) if after else ''
            found[n] = next((r for r in same if r.get('kind') == kind), same[0])
            if after and (after == n + 1 or found[n].get('kind') == kind):
                found[after] = found[n]
    best = [(0, ())] * (len(replies) + 1)  # for the first so many replies: (how well they fit, the pairs)
    for n in [n for n, text in enumerate(lines) if REPLY.match(text) and n not in found]:
        kind, day, row = REPLY.match(lines[n]).group(1), day_seconds(log[n][:10]), best[:1]
        for k, reply in enumerate(replies):
            alike, apart = reply.get('kind') == kind, abs(day - reply['at']) / 86400
            fits = 100 + 10 * alike - apart if apart < 2 else 50 if alike else 0
            row.append(max(row[k], best[k + 1], (best[k][0] + fits, best[k][1] + ((n, k),)) if fits else (0, ()), key=lambda choice: choice[0]))
        best = row
    found.update((n, replies[k]) for n, k in best[-1][1])
    for n, text in enumerate(lines):  # one line too many, as after a correction: the last reply of its kind by then
        alike = [r for r in replies if REPLY.match(text) and r.get('kind') == REPLY.match(text).group(1) and r['at'] < day_seconds(log[n][:10]) + 86400]
        if alike and n not in found:
            found[n] = alike[-1]
    return {n: r['file'] for n, r in found.items()}, [r for r in replies if r not in found.values()]


def views(request, letters=None):
    """For each line of the request's history, the saved letter or reply it is about ('' for none); then the saved
    replies no line names (read but not acted on, or saved from a mailbox), as (line, file) pairs. `letters`: its letters,
    when all_written already found them."""
    letters = written(request['ref']) if letters is None else letters
    named, unused = reply_files(request.get('log') or [], request.get('replies') or [])
    files = []
    for line in request.get('log') or []:
        text, name = STAMP.sub('', line), ''
        if LETTER.match(text):
            name = letters.get('request', '')
        elif ANSWER_WRITTEN.match(text):
            name = letters.get('answer-' + ANSWER_WRITTEN.match(text).group(1), '')
        elif MAIL_SENT.match(text):
            name = letters.get(mail_file(MAIL_SENT.match(text).group(1)), '')
        elif text.startswith('Final notice written'):
            name = letters.get('final-notice', '')
        files.append(named.get(len(files), name))
    extra = [('Saved reply' + (' from ' + r['from'] if r.get('from') else '') + (': ' + r['subject'] if r.get('subject') else ''), r['file'], clock.day(r['at'])) for r in unused]
    return files, extra


def day_seconds(day):
    try:
        return time.mktime(time.strptime(day, '%Y-%m-%d'))
    except ValueError:
        return 0


def path_of(state, ref, name):
    """The saved letter or reply of request `ref` called `name`, or an Oops: only that request's own files open."""
    request = state['requests'].get(str(ref).strip().lower())
    if not request or not re.fullmatch(r'req-[0-9a-f]{8}-[\w.-]+\.(?:eml|txt)', str(name)) or not name.startswith(request['ref'] + '-'):
        raise errors.Oops('No such saved letter or reply.')
    if name in written(request['ref']).values():
        return storage.home() / 'outbox' / name
    if any(item['file'] == name for item in request.get('replies') or ()) and (folder() / name).is_file():
        return folder() / name
    raise errors.Oops('That saved letter or reply is not there any more.')


def sent_to(state, ref, name):
    """The address a saved email came to, or ''."""
    try:
        head = email.message_from_bytes(path_of(state, ref, name).read_bytes(), policy=email.policy.default)
        return addresses.sender(head['To'])
    except (errors.Oops, OSError, LookupError, ValueError, TypeError, AttributeError):
        return ''


def open_saved(state, ref, name, in_program=False):
    """Open a saved letter or reply in your mail program, or hand it to the dashboard's reader (mailopen.open_file)."""
    path = path_of(state, ref, name)
    try:
        return mailopen.open_file(state, path, in_program)
    except OSError as problem:
        raise errors.Oops('Could not open it (' + str(problem)[:120] + '). The file is ' + str(path)) from None
