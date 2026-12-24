"""Your own clicks, kept so you can see what you did and take one back.

Before a button of yours changes a request (Submitted, Form demands ID, Form not for my state, I confirmed it, Ignore,
Write again, their number), a copy of that broker's part of the records is kept: its requests, the mail waiting for
them, whether you ignore it and the address it is written to. Undo puts that copy back, but only while nothing else
has happened to it since: a reply read or an email sent after the click would be lost, so then it says so instead."""

import copy
import json
import secrets
import time

from . import clock, errors, records, roster

KEEP = 30  # clicks remembered, newest kept
WHAT = {'sent': 'marked it sent / submitted', 'noid': 'said their form demands ID', 'notmine': 'said their form is not for your state',
        'confirmed': 'said you confirmed your email', 'expired': 'said their confirm link did not work', 'ignore': 'ignored the broker', 'unignore': 'unignored the broker',
        'again': 'wrote the letter again', 'broken': "said their form doesn't work", 'message': 'said what their message was', 'pagedeleted': 'said their page deleted your data', 'redo': 'put their form back to fill in again', 'toform': 'put their form back to fill in again', 'setstatus': 'changed the status', 'formlink': 'changed their form link', 'newemail': 'changed their email address', 'each': 'said they want one form for each email address', 'notlisted': 'said you are not listed', 'refuses': 'marked it as refusing to delete you', 'retry': 'put a refused request back', 'unreachable': "marked it as can't be reached", 'reachable': 'put it back to try again', 'theirs': 'noted their number'}


def part(state, key):
    """One broker's part of the records, as a copy."""
    refs = {ref for ref, r in state['requests'].items() if r['broker'] == key}
    return copy.deepcopy({'requests': {ref: state['requests'][ref] for ref in sorted(refs)},
                          'mail': [m for m in state.get('mail', []) if m['ref'] in refs],
                          'skipped': key in state.get('skip', []), 'email': state['brokers'].get(key, {}).get('email', '')})


def same(one, other):
    return json.dumps(one, sort_keys=True) == json.dumps(other, sort_keys=True)


def brokers_of(state, refs):
    """The brokers these references (or broker keys) belong to, in order."""
    keys = []
    for ref in refs:
        ref = str(ref or '').strip().partition(':')[0]
        request = state['requests'].get(ref.lower())
        key = request['broker'] if request else ref if ref in state['brokers'] else None
        if key and key not in keys:
            keys.append(key)
    return keys


def before(state, refs):
    return {key: part(state, key) for key in brokers_of(state, refs)}


def record(state, what, kept):
    """After a click: note it for every broker whose part it changed."""
    for key, old in kept.items():
        new = part(state, key)
        if same(old, new):
            continue
        refs = sorted(set(old['requests']) | set(new['requests']))
        state.setdefault('history', []).append({'id': secrets.token_hex(4), 'at': int(clock.now()), 'what': what, 'broker': key,
                                                'name': state['brokers'].get(key, {}).get('name', key), 'refs': refs, 'before': old, 'after': new})
    state['history'] = state.get('history', [])[-KEEP:]


def recent(state):
    """Your clicks, newest first, each saying whether it can still be undone."""
    shown = []
    for entry in reversed(state.get('history', [])):
        open_ = not entry.get('undone') and entry['broker'] in state['brokers'] and same(part(state, entry['broker']), entry['after'])
        shown.append({'id': entry['id'], 'at': entry['at'], 'when': clock.day(entry['at']) + ' ' + clock_time(entry['at']), 'what': WHAT.get(entry['what'], entry['what']),
                      'name': entry['name'], 'ref': (entry['refs'] or [''])[0], 'undone': bool(entry.get('undone')), 'can_undo': open_})
    return shown


def clock_time(at):
    return time.strftime('%H:%M', time.localtime(at))


def undo(state, which):
    """Put one broker's records back as they were before that click."""
    entry = next((e for e in state.get('history', []) if e['id'] == str(which or '').strip().lower()), None)
    if not entry:
        raise errors.Oops('No click called ' + str(which)[:20] + ' in your recent changes.')
    if entry.get('undone'):
        raise errors.Oops('That was already undone.')
    key = entry['broker']
    if key not in state['brokers']:
        raise errors.Oops(entry['name'] + ' is no longer on the broker list, so nothing was changed.')
    if not same(part(state, key), entry['after']):
        raise errors.Oops(entry['name'] + ': something has happened to this request since you ' + WHAT.get(entry['what'], entry['what'])
                          + ' (a reply was read, an email went, or you pressed another button), and undoing it would lose that. Nothing was changed.')
    old = copy.deepcopy(entry['before'])
    for ref in entry['after']['requests']:
        state['requests'].pop(ref, None)
    state['requests'].update(old['requests'])
    mine = set(entry['after']['requests']) | set(old['requests'])
    state['mail'] = [m for m in state.get('mail', []) if m['ref'] not in mine] + old['mail']
    skipped = set(state.get('skip', []))
    (skipped.add if old['skipped'] else skipped.discard)(key)
    state['skip'] = sorted(skipped)
    if not old['skipped']:
        roster.read_again(state, [key])
    if old['email'] or state['brokers'][key].get('email'):
        roster.move(state['brokers'][key], old['email'])
    for request in old['requests'].values():
        records.log(state['requests'][request['ref']], 'Undone: you had ' + WHAT.get(entry['what'], entry['what']) + '.')
    entry['undone'] = int(clock.now())
    return entry['name'] + ': undone. It is back where it was before you ' + WHAT.get(entry['what'], entry['what']) + '.'
