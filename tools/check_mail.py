"""Look for replies the program read wrong, and for mail it missed. Run it by hand, with Thunderbird open:

  py tools/check_mail.py                 what is new since the last check, in a report to read
  py tools/check_mail.py --all           everything again, also what was looked at before
  py tools/check_mail.py done            all of that report was looked at: it is not listed next time, and the copies are deleted
  py tools/check_mail.py compare [REF]   every saved reply read by the rules of a commit (HEAD) and by the rules as they are here

It only reads. It works on a copy of your records, asks Thunderbird for lists and raw messages and nothing else, and lets
nothing out to the internet. Mail is opened only when it may be about a broker; of all other mail only the sender and the
subject are listed. The report and the copies hold private mail: they stay under data/, which git never takes. What was
looked at is remembered in data/mail-checked.json, as hashes."""

import argparse
import base64
import email
import email.policy
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, os.environ.get('CHECK_MAIL_SRC') or str(ROOT / 'src'))

from anti_data_broker import addresses, clock, errors, formcheck, inbound, keep, mailboxes, replies, storage, tbmail  # noqa: E402

RECORDS = Path.home() / 'Desktop' / 'AntiDataBroker' / 'data'
WORK = ROOT / 'data' / 'mail-check'
LOOKED = ROOT / 'data' / 'mail-checked.json'
COPIED = ('state.json', 'replies', 'lists')
SHOWN = 1500  # letters of each mail in the report
# What an inbox check corrects from saved replies alone (see formwatch.look_ahead; what goes to the internet is left out).
CORRECTIONS = ('read_confirms_again', 'read_opt_outs_again', 'find_confirms', 'show_what_they_ask', 'read_left_alone_again', 'put_right', 'read_details_again', 'read_forms_again')
OPEN = ('sent', 'acknowledged', 'answered', 'form', 'message', 'verify_email')


def copy_records(place, records):
    """A copy of the records to work on, and from here on the only ones the program sees."""
    if not (records / 'state.json').is_file():
        raise SystemExit('No records at ' + str(records) + '. Say where they are with --data.')
    shutil.rmtree(place, ignore_errors=True)
    place.mkdir(parents=True)
    for name in COPIED:
        if (records / name).is_dir():
            shutil.copytree(records / name, place / name)
        elif (records / name).exists():
            shutil.copy2(records / name, place / name)
    os.environ['FDB_HOME'] = str(place)
    return storage.load()


def stay_home():
    """Nothing in this run reaches the internet. Thunderbird is on this computer."""
    real = socket.socket.connect

    def connect(self, where):
        if isinstance(where, tuple) and where[0] not in ('127.0.0.1', '::1', 'localhost'):
            raise OSError('check_mail.py does not use the internet')
        return real(self, where)
    socket.socket.connect = connect


def words_in(raw, state=None, request=None):
    """What a mail says, without what it quotes of your letter."""
    message = email.message_from_bytes(raw, policy=email.policy.default)
    part = message.get_body(('plain', 'html'))
    said = inbound.words_of(message, part, part.get_content() if part else '')
    return replies.without_our_words(said, replies.our_letters(state, request)) if request else said


def reading(state, request, said):
    kind = replies.classify(said, state.get('learned', ()), letter=request.get('body') or '', company=state['brokers'][request['broker']]['name'])
    alone = getattr(replies, 'opt_out_alone', None)  # older rules, for `compare`, do not have it
    return 'suppressed' if kind == 'done' and alone and alone(request, said) else kind


def saved_replies(state, looked=()):
    """Every saved reply: its request, its label and what the rules here make of it. One looked at before under the same label is passed over."""
    for ref, request in state['requests'].items():
        for saved in request.get('replies') or ():
            if looked and looked.get(saved['key'] + ref) == saved.get('kind', ''):
                continue
            try:
                said = words_in(keep.path_of(state, ref, saved['file']).read_bytes(), state, request)
            except (errors.Oops, OSError, LookupError, ValueError) as problem:
                yield {'ref': ref, 'key': saved['key'], 'saved': saved, 'reads': 'NO COPY', 'said': str(problem)}
                continue
            yield {'ref': ref, 'key': saved['key'], 'saved': saved, 'reads': reading(state, request, said), 'said': said}


def odd_requests(state):
    """Requests whose status does not fit what their mail says, as (reference, why)."""
    numbers = {}
    for ref, request in state['requests'].items():
        if request['broker'] in state.get('skip', []):
            continue
        acted = [r for r in request.get('replies') or () if r.get('kind') not in keep.NOT_ACTED_ON]
        last = max(acted, key=lambda r: r.get('at', 0), default=None)
        if last and last.get('at', 0) > request.get('set_at', 0) and not request.get('rounds'):
            if last['kind'] in ('done', 'no_record') and request['state'] in OPEN:
                yield ref, 'their last mail says ' + last['kind'] + ', but it is still open (' + request['state'] + ')'
            asked = max((r.get('at', 0) for r in acted if r['kind'] != 'received'), default=0)  # a receipt often comes along with a question
            if last['kind'] == 'received' and (request['state'] == 'sent' or request['state'] == 'message' and last['at'] > asked + clock.DAY):
                yield ref, 'their last mail is a receipt, but its status is ' + request['state']
        for line in request.get('log', []):
            noted = re.search(r'Their reference: (\S+)\.$', line)
            if noted and ref not in numbers.setdefault(noted[1], []):
                numbers[noted[1]].append(ref)
    for number, refs in numbers.items():
        if len(refs) > 1:
            yield refs[0], 'their number ' + number + ' is also noted with ' + ', '.join(refs[1:]) + ': mail may be filed under the wrong one'


def why_related(state, head, domains, names):
    """Why a mail may be about a broker: (reason, whether to open it). ('', False) when nothing points to one."""
    sender, subject = addresses.sender(head['from']), str(head['subject'] or '')
    domain, line = addresses.plain_domain(sender), ' '.join(re.findall(r'[a-z0-9&]+', (str(head['from']) + ' ' + subject).lower()))
    private, confirms = re.search(inbound.ABOUT_PRIVACY, subject, re.I), inbound.FORM_SUBJECT.search(subject)
    whose = next((known for known in domains if inbound.under(domain, known)), '')
    named = next((name for name in names if re.search(r'(?<![a-z0-9])' + re.escape(name) + r'(?![a-z0-9])', line)), '')
    if head.get('quotes'):
        return 'carries one of your references', True
    if head.get('answers') and re.search(r'deletion and opt-out', subject, re.I):
        return 'answers your letter', True
    if inbound.form_service(sender):
        return 'from a privacy-form service', True
    if private or confirms and (whose or named):  # an order, a pharmacy or a bank confirms things too: those are not opened
        return 'its subject is about a request' + (', from ' + domains[whose] if whose else ', names ' + names[named] if named else ''), True
    if whose:
        return 'from ' + domains[whose] + ', subject says nothing of a request', False
    if named:
        return 'names ' + names[named], False
    return ('may be a mail to confirm, from nobody known here', False) if confirms else ('', False)


def who_it_names(state, text):
    """The brokers a mail names or whose website it carries, with where each request stands."""
    found = []
    for ref, request in state['requests'].items():
        broker = state['brokers'][request['broker']]
        name = inbound.core_name(broker['name'])
        written = [name, name.replace(' ', ''), inbound.squeezed(broker['name'])] + [part for part in map(inbound.core_name, re.split(r'\bd/?b/?a\b', broker['name'], flags=re.I)) if part != name]  # "Acme Data Inc" may sign as "Acmedatainc"
        if any(len(one) >= 5 and re.search(r'(?<![a-z0-9])' + re.escape(one) + r'(?![a-z0-9])', text) for one in written) or inbound.names_their_site(broker, text):
            found.append(broker['name'] + ' (' + ref + ', ' + request['state'] + ')')
    return ', '.join(found[:6]) or 'no broker of yours'


def known_senders(state):
    """The domains and the names of every broker you wrote to: two {text: broker}. Also domains that answered before."""
    domains, names = {}, {}
    for request in state['requests'].values():
        broker = state['brokers'][request['broker']]
        answered = {formcheck.registered_domain(addresses.plain_domain(r.get('from') or '')) for r in request.get('replies') or ()}
        for domain in formcheck.their_domains(broker) | answered | {d for d in (state.get('also_from') or {}).get(request['broker'], ()) if '@' not in d}:
            if domain and domain not in inbound.SHARED_MAIL and not inbound.under_any(domain, formcheck.FORM_HOSTS):
                domains.setdefault(domain, broker['name'])
        name = inbound.core_name(broker['name'])
        if len(name) >= 5:
            names.setdefault(name, broker['name'])
    return domains, names


class Line:
    """The line to Thunderbird. One that broke is opened again, once for each thing asked: Thunderbird makes a new door each time it starts."""

    def __init__(self, records):
        self.records, door = records, storage.home() / 'thunderbird'
        door.mkdir(exist_ok=True)
        if (records / 'thunderbird' / tbmail.DOOR).exists():
            shutil.copy2(records / 'thunderbird' / tbmail.DOOR, door / tbmail.DOOR)
        self.link = tbmail.connect()
        if not self.link:
            raise SystemExit('Thunderbird does not answer. Open it, wait a minute, and run this again.')

    def ask(self, *what, **more):
        try:
            return self.link.ask(*what, **more)
        except tbmail.Refused:
            raise
        except errors.Oops:
            self.__init__(self.records)
            return self.link.ask(*what, **more)

    def close(self):
        self.link.close()


def mailbox(state, link):
    """Every message since your first letter, in Inbox and Junk of each address Thunderbird reads."""
    first = min((r['sent_at'] for r in state['requests'].values() if r.get('sent_at')), default=clock.now())
    for number, address in enumerate(mailboxes.via_thunderbird(state), 1):
        for folder in tbmail.FOLDERS:
            found = link.ask('list', 300, account=address, folder=folder, since=tbmail.since(first), look_for=60, all=False, max_bytes=inbound.READ_FILE_LIMIT)
            for head in found['messages']:
                yield {**head, 'key': keep.key('<' + head['ident'].strip('<> ') + '>'), 'where': 'address ' + str(number) + ' ' + folder}


def trial(state, link=None):
    """What an inbox check with the rules here would do to the copy: the new mail found and the requests changed."""
    before = {ref: (request['state'], len(request['log'])) for ref, request in state['requests'].items()}
    found = []
    if link:
        ctx = inbound.reading_context(state)
        for address in mailboxes.via_thunderbird(state):
            found += tbmail.read_address(state, link, address, ctx)
    for name in CORRECTIONS:
        getattr(inbound, name)(state)
    changed = [(ref, before[ref][0], request['state'], request['log'][before[ref][1]:]) for ref, request in state['requests'].items() if (request['state'], len(request['log'])) != before[ref]]
    return found, changed


def looked_at():
    return json.loads(LOOKED.read_text(encoding='utf-8')) if LOOKED.exists() else {'saved': {}, 'mail': []}


def excerpt(said):
    flat = re.sub(r'https?://\S{60,}', lambda m: m[0][:60] + '...', ' '.join(str(said).split()))
    return '> ' + flat[:SHOWN] + (' ...' if len(flat) > SHOWN else '')


def check(records, everything):
    if (WORK / 'seen.json').exists() and not everything:
        print('The last report was never closed with "done", so what was new in it is listed again.')
    stay_home()
    state, old = copy_records(WORK / 'records', records), {'saved': {}, 'mail': []} if everything else looked_at()
    link = Line(records)
    left_out = [a for a in mailboxes.own_addresses(state) if a not in mailboxes.via_thunderbird(state)]
    name = lambda ref: state['brokers'][state['requests'][ref]['broker']]['name'] + ' (' + ref + ', ' + state['requests'][ref]['state'] + ')'
    kept, seen = keep.kept_keys(state), {'saved': {}, 'mail': []}
    differ, same, opened, lines, rest = [], [], [], [], []

    seen['saved'] = {saved['key'] + ref: saved.get('kind', '') for ref, request in state['requests'].items() for saved in request.get('replies') or ()}
    for one in saved_replies(state, old['saved']):
        saved = one['saved']
        (same if one['reads'] == saved.get('kind') else differ).append('### ' + name(one['ref']) + '\nlabel **' + str(saved.get('kind')) + '**, read now as **' + one['reads'] + '**, matched by ' + str(saved.get('how')) + ', '
                                                                   + clock.day(saved['at']) + ', ' + str(saved.get('from')) + ' | ' + str(saved.get('subject')) + '\n\n' + excerpt(one['said']))
    domains, names = known_senders(state)
    mine = {a.lower() for a in mailboxes.own_addresses(state)}
    total, looked, read = 0, set(old['mail']), set(state.get('read', []))
    for head in sorted(mailbox(state, link), key=lambda h: h['date']):
        total += 1
        seen['mail'].append(head['key'])
        if head['key'] in kept or head['key'] in looked or addresses.sender(head['from']).lower() in mine:
            continue
        why, worth = why_related(state, head, domains, names)
        title = clock.day(head['date'] / 1000) + ' ' + head['where'] + ' | ' + str(head['from']) + ' | ' + str(head['subject'])
        if not worth:
            (lines if why else rest).append('- ' + title + (' -- ' + why if why else ''))
            continue
        try:
            raw = base64.b64decode(link.ask('read', 120, message=head['id'])['raw'])
            said = words_in(raw)
            opened.append('### ' + title + '\n' + why + '; ' + ('the program saw it and left it' if '<' + head['ident'].strip('<> ') + '>' in read else 'the program never opened it')
                          + '; would be read as **' + replies.classify(said, state.get('learned', ())) + '**\nnames: ' + who_it_names(state, (str(head['from']) + ' ' + said).lower()) + '\n\n' + excerpt(said))
        except (tbmail.Refused, KeyError, ValueError, LookupError) as problem:
            opened.append('### ' + title + '\n' + why + '; COULD NOT BE OPENED: ' + str(problem))
    odd = ['- ' + name(ref) + ': ' + why for ref, why in odd_requests(state)]
    found, changed = trial(state, link)
    link.close()

    parts = [('1. What an inbox check with the rules here would change', 'Tried on a copy. Is each one right?',
              ['- ' + name(ref) + ': ' + was + ' -> ' + now + '. ' + ' / '.join(line[12:] for line in log) for ref, was, now, log in changed]
              + ['- listed only: ' + str(one.get('broker')) + ', ' + str(one.get('kind')) + ', ' + str(one.get('subject', ''))[:120] for one in found if one.get('kind') in keep.NOT_ACTED_ON]),
             ('2. Requests whose status does not fit their mail', 'Read the log and the mail of each.', odd),
             ('3. Mail that may have been missed', 'Kept with no request. Which are about one, and why were they not read?', opened),
             ('4. Saved replies whose label is not what the rules say now', 'Which of the two is right?', differ),
             ('5. Other new saved replies', 'Is the label what the mail says? Both can be wrong in the same way.', same),
             ('6. From or naming a broker, or asking to confirm something: subject lines only', 'Mostly newsletters and shops. Look for one that is not.', lines),
             ('7. All other mail, subject lines only', 'Look for a broker under a name the program does not know.', rest)]
    (WORK / 'report.md').write_text('\n\n'.join('# ' + title + ' (' + str(len(items)) + ')\n' + ask + '\n\n' + ('\n' if items and items[0].startswith('- ') else '\n\n').join(items) for title, ask, items in parts), encoding='utf-8')
    (WORK / 'seen.json').write_text(json.dumps(seen), encoding='utf-8')
    print(str(total) + ' messages and ' + str(len(seen['saved'])) + ' saved replies looked through.')
    if left_out:
        print('NOT CHECKED, as Thunderbird does not read them: ' + str(len(left_out)) + ' of your addresses.')
    for title, _, items in parts:
        print('  ' + title + ': ' + str(len(items)))
    print('Report: ' + str(WORK / 'report.md') + '\nRead all of it, then run "py tools/check_mail.py done".')


def done():
    if not (WORK / 'seen.json').exists():
        raise SystemExit('There is no report to close.')
    seen, old = json.loads((WORK / 'seen.json').read_text(encoding='utf-8')), looked_at()
    LOOKED.write_text(json.dumps({'day': clock.day(clock.now()), 'saved': {**old['saved'], **seen['saved']}, 'mail': sorted(set(old['mail']) | set(seen['mail']))}), encoding='utf-8')
    shutil.rmtree(WORK)
    print('Remembered. The report and the copies of your mail are deleted.')


def read_all(records, place):
    """One side of a comparison: each saved reply as these rules read it, and what they correct."""
    stay_home()
    state = copy_records(Path(place) / 'records', records)
    name = lambda ref: state['brokers'][state['requests'][ref]['broker']]['name'] + ' (' + ref + ')'
    read = {one['ref'] + ' ' + one['key']: [name(one['ref']), one['saved'].get('kind'), one['reads'], excerpt(one['said'])] for one in saved_replies(state)}
    changed = {name(ref): [was, now, log] for ref, was, now, log in trial(state)[1]}
    Path(place, 'out.json').write_text(json.dumps({'read': read, 'changed': changed}), encoding='utf-8')


def compare(records, commit):
    with tempfile.TemporaryDirectory() as temp:
        packed = subprocess.run(['git', 'archive', commit, 'src'], cwd=str(ROOT), capture_output=True)
        if packed.returncode:
            raise SystemExit(packed.stderr.decode('utf-8', 'replace'))
        tarfile.open(fileobj=io.BytesIO(packed.stdout)).extractall(Path(temp, 'code'), filter='data')
        runs = {}
        for side, src in (('old', Path(temp, 'code', 'src')), ('new', ROOT / 'src')):
            Path(temp, side).mkdir()
            runs[side] = subprocess.Popen([sys.executable, __file__, '_read', str(Path(temp, side)), '--data', str(records)], env={**os.environ, 'CHECK_MAIL_SRC': str(src), 'PYTHONDONTWRITEBYTECODE': '1'})
        if [side for side, run in runs.items() if run.wait()]:
            raise SystemExit('One side could not be read.')
        old, new = (json.loads(Path(temp, side, 'out.json').read_text(encoding='utf-8')) for side in ('old', 'new'))
    differ = [key for key in new['read'] if old['read'][key][2] != new['read'][key][2]]
    print(str(len(new['read'])) + ' saved replies read both ways, ' + str(len(differ)) + ' read differently.')
    for key in differ:
        broker, label, reads, said = new['read'][key]
        print('\n' + broker + ': ' + old['read'][key][2] + ' -> ' + reads + ' (label: ' + str(label) + ')\n' + said)
    print('\nCorrected by themselves at the next inbox check, which the old rules would not:')
    for broker, (was, now, log) in new['changed'].items():
        if old['changed'].get(broker) != [was, now, log]:
            print('- ' + broker + ': ' + was + ' -> ' + now + '. ' + ' / '.join(line[12:] for line in log))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('what', nargs='?', default='check', choices=('check', 'done', 'compare', '_read'))
    parser.add_argument('ref', nargs='?', default='HEAD')
    parser.add_argument('--all', action='store_true', dest='everything')
    parser.add_argument('--data', type=Path, default=RECORDS)
    asked = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    if asked.what == 'check':
        check(asked.data, asked.everything)
    elif asked.what == 'done':
        done()
    elif asked.what == 'compare':
        compare(asked.data, asked.ref)
    else:
        read_all(asked.data, asked.ref)


if __name__ == '__main__':
    main()
