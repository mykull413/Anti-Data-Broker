"""Your copy of the broker list: who is on it, who you skip, and what changed since your copy was made."""

import json
import secrets

from . import addresses, brokerlists, clock, errors, laws, person, records, registry, templates


def import_registry(state, text=None):
    """With text: read one California registry file (used by the tests). Without: fetch every source."""
    if text is None:
        return load_brokers(state)
    found = registry.read_registry(text)
    if len(found) < 20:
        raise errors.Oops('The registry returned almost nothing, so nothing was imported.')
    return take(state, found)


def by_hand(key):
    """Whether this broker was added by hand: no list ever changes or removes it."""
    return key.startswith('me-')


def move(broker, address):
    """Write to this broker at another address from now on: one they named in a reply, or one you typed. What the list gave
    is kept beside it, so the next reading of the list does not put the old address back (see take)."""
    broker.setdefault('moved_from', broker.get('email') or '')
    broker['email'] = broker['moved_to'] = address
    if broker['moved_from'].lower() == address.lower():  # back at the address the list gives
        del broker['moved_from'], broker['moved_to']


def take(state, found):
    found = {key: broker for key, broker in found.items() if not by_hand(key)}
    added = sum(1 for key in found if key not in state['brokers'])
    mine = {broker['email']: key for key, broker in state['brokers'].items() if by_hand(key) and broker.get('email') and not broker.get('unseen')}
    named = {broker['name'].lower(): key for key, broker in state['brokers'].items() if by_hand(key) and not broker.get('unseen')}
    dead_ends = {(request['broker'], request.get('bounced_to')) for request in state['requests'].values()}
    for key, broker in list(found.items()):
        existing = state['brokers'].get(key, {})
        if existing.get('moved_to') and (key, existing['moved_to']) not in dead_ends and (broker.get('email') or '').lower() == existing.get('moved_from', '').lower():
            broker = found[key] = {**broker, 'email': existing['moved_to']}  # the list still gives the address you moved from
        else:  # the list changed the address itself, or the newer one is dead: the list is believed again
            existing.pop('moved_from', None)
            existing.pop('moved_to', None)
        if key not in state['brokers'] and broker.get('email') in mine:  # a list now has one you added: yours stays, and it is not written to twice
            broker = {**broker, 'same_as': mine[broker['email']]}
        elif key not in state['brokers'] and broker['name'].lower() in named:
            yours = named[broker['name'].lower()]
            if state['brokers'][yours].get('email') or addresses.form_url(state['brokers'][yours]):
                broker = {**broker, 'same_as': yours}
            elif yours in state.get('skip', []):  # you ignore a broker you only named: the list's copy is ignored too
                state['skip'] = sorted({*state['skip'], key})
        state['brokers'][key] = {**state['brokers'].get(key, {}), **broker}
        if not broker.get('email'):
            records.clear_mail(state, lambda item, k=key: item['ref'] in state['requests'] and state['requests'][item['ref']]['broker'] == k, sent=False)
    state['lists'] = registry.shipped()  # the lists this copy was brought up to date with: see keep_current
    # A company the list now reaches only through its own page gets each first letter still waiting for it as a form sheet,
    # so no letter is left addressed to nobody.
    for request in state['requests'].values():
        broker = found.get(request['broker'])
        if broker and not broker['email'] and addresses.form_url(broker) and request['state'] == 'draft' and request.get('via') != 'form':
            request.pop('draft', None)
            request.update(via='form', subject=laws.LAW_NAME[request['law']] + ' [' + request['ref'] + ']', body=templates.form_text(person.need_profile(state), request['law'], request['ref']))
            records.log(request, 'The list now gives only their form: written as a form sheet.')
    return {'in_registry': len(found), 'new': added, 'with_email': sum(1 for b in found.values() if b['email'])}


def load_brokers(state):
    """Get the broker list: live from every registry, with the copy shipped with this tool standing in for any
    registry that cannot be reached. Newer lists in the project's GitHub repository are downloaded first."""
    try:
        pulled = brokerlists.pull(check=registry.check_lists)
    except Exception as problem:  # the lists in use still work, and the next refresh tries again
        pulled = 'The broker lists were not updated from GitHub: ' + (str(problem) or type(problem).__name__)[:160]
    bundled = brokerlists.path(registry.BUNDLED_LIST)
    shipped = json.loads(bundled.read_text(encoding='utf-8')) if bundled.exists() else {}
    data, problems = registry.gather(shipped, conditional=False)
    found = registry.usable(data['brokers'])
    if not found:
        raise errors.Oops('Could not reach any registry and there is no bundled list. Check your connection and try again.')
    live = [source for source in registry.SOURCES if source['url']]
    where = 'the live registry and the list shipped with this tool' if len(problems) < len(live) else 'the list shipped with this tool'
    taken = take(state, found)
    state['brokers_at'] = int(clock.now())
    gone = {key: broker.get('same_as', '') for key, broker in data['brokers'].items() if broker.get('same_as')}
    gone.update({key: '' for key in registry.corrections().get('left_out', {}) if key not in gone})
    dropped = forget(state, gone) + leave_platforms(state)
    unwanted(state)  # a company the list now marks as one the person turned off: its unsent first letter goes
    return {**taken, 'dropped': dropped, 'from': where, 'pulled': pulled}


def auto_lists(state):
    """Whether the lists are brought up to date by themselves. Off, only Update broker lists and Check for updates change them, or a command
    that has no list at all yet."""
    return state.get('auto_lists') is not False


def set_auto_lists(state, on):
    state['auto_lists'] = bool(on)
    return 'Auto update - broker lists: ' + ('On. The daily run gets the newest broker lists.' if on else
                                           'Off. Your broker lists stay as they are until you press Update broker lists or Check for updates.')


def no_list(state):
    return all(by_hand(key) for key in state['brokers'])


def keep_current(state):
    """Issue 104: your copy of the list is what letters are written from and sent to, and only "brokers" and "auto" used
    to bring it up to date. Someone who updated the tool and went on with "letters" and "send" kept writing to addresses
    the new lists had found dead. Now the copy is brought up to date first, whenever outdated() says so."""
    leave_platforms(state)
    if auto_lists(state) and outdated(state):
        try:
            load_brokers(state)
        except Exception:  # the copy you have still works, and the next run tries again
            pass
    return state


def outdated(state):
    """Whether your copy of the list must be brought up to date before this run uses it. Bringing it up to date
    downloads California's registry again (the other lists come with the tool), so it costs a few seconds and a
    connection. state['lists'] is registry.shipped() as it was when the copy was last brought up to date, if ever:
    a copy made by a version older than this fix has none. state['brokers'] is empty before the first list, and holds
    only keys starting 'me-' when the person added brokers by hand ("add") and never loaded the list."""
    # After a change of lists only, never on a timer: corrections (a dead address and its replacement, a company left out)
    # live in more_brokers.json and arrive only with the tool, and "brokers" or "auto" fetch California's registry whenever asked.
    return any(not by_hand(key) for key in state['brokers']) and state.get('lists') != registry.shipped()


def leave_platforms(state):
    """Copies made before social media, shops and big tech got a list of their own hold them among the brokers (keys
    starting "app-"). They leave, with any letter not yet sent. One a letter already went to keeps its record and is
    ignored, so the tool sends it nothing more. Returns how many left."""
    dropped = forget(state, {key: '' for key in state['brokers'] if key.startswith('app-')})
    skip = {key for key in state.get('skip', []) if not key.startswith('app-')} | {key for key in state['brokers'] if key.startswith('app-')}
    if skip or state.get('skip'):
        state['skip'] = sorted(skip)
    return dropped


def forget(state, gone):
    """A company found to be one already listed, or left out on purpose, after your copy of the list was made leaves
    your copy too, so it is not written to twice. A letter for it not yet sent is thrown away. One that already went out
    keeps the broker's record, for its replies, and marks the company it is one with as asked."""
    dropped = 0
    for key, same in sorted(gone.items()):
        if key not in state['brokers'] or by_hand(key):
            continue
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] == key and r['state'] == 'draft' and not r['sent_at']]:
            del state['requests'][ref]
        if any(r['broker'] == key for r in state['requests'].values()):
            if same:
                state['brokers'][key]['same_as'] = same
        else:
            del state['brokers'][key]
            dropped += 1
    return dropped


def add_broker(state, name, email, website='', by_assistant=False):
    """A company on no list. One an AI assistant adds is `unseen`: its letter carries your name, email and city to an address
    nobody has checked, so the tool never sends it on its own. Look at the address first:
    adding the same one yourself ("add") says you have seen it."""
    typed = str(email or '').strip()
    name, email = ' '.join(addresses.printable(name).split())[:200], addresses.clean_email(email)
    if not name or by_assistant and not email:
        raise errors.Oops('A broker needs a name' + (' and a privacy email address.' if by_assistant else '.'))
    if typed and not email:
        raise errors.Oops('That is not an email address: ' + typed[:60])
    if not by_assistant:
        for key, broker in state['brokers'].items():
            if email and broker.get('unseen') and broker.get('email') == email:
                del broker['unseen']
                return key
    for broker in state['brokers'].values():
        if email and broker.get('email', '').lower() == email or broker['name'].lower() == name.lower():
            raise errors.Oops(broker['name'] + ' is already on your list' + (' (' + broker['email'] + ')' if broker.get('email') else '') + ', so it was not added again.')
    site = addresses.web_address(website)
    if str(website).strip() and not site:
        raise errors.Oops('That is not a website address: ' + str(website)[:60])
    key = 'me-' + secrets.token_hex(4)
    state['brokers'][key] = {'name': name, 'email': email, 'website': site, 'rights_url': '', 'source': 'added by an assistant' if by_assistant else 'added by you', **({'unseen': True} if by_assistant else {})}
    return key


def apps(text=''):
    """Companies that are not data brokers but may hold your data, and their own privacy pages. Nothing is ever written to them."""
    return [company for company in registry.read_platforms() if str(text).strip().lower() in company['name'].lower()]


def find_brokers(state, text='', limit=50):
    """Look through the list by name, so you can see who is on it before you write to anyone."""
    skipped, want = set(state.get('skip', [])), str(text).strip().lower()
    went = lambda r: r['state'] != 'draft' or bool(r['sent_at'])
    # A first letter or form sheet only written still waits for you or the next send. Sorted, so that a request that
    # went out has the last word for its broker.
    asked = {r['broker']: 'already asked' if went(r) else 'form sheet written, not submitted' if r.get('via') == 'form' else 'letter written, not sent'
             for r in sorted(state['requests'].values(), key=went)}
    later = {'': 'not asked yet', 'business': 'sells work contacts; turned off ("business on" writes to them)',
             'registered': 'not on a government registry; turned off ("registered off" writes to them)'}
    letters = {}  # issue 115: the reference a reply needs, when the broker rewrote the subject line
    for r in sorted(state['requests'].values(), key=lambda r: r.get('sent_at') or 0):
        letters.setdefault(r['broker'], []).append({'ref': r['ref'], 'state': r['state'], 'sent': clock.day(r['sent_at']) if r.get('sent_at') else '', 'theirs': r.get('their_ref', '')})
    found = [{'name': b['name'], 'email': b.get('email', ''), 'website': b.get('website', ''), 'from': b.get('source', ''),
              'status': 'skipped by you' if key in skipped else asked.get(key, later[turned_off(state, b)]), 'requests': letters.get(key, [])}
             for key, b in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()) if want in b['name'].lower()]
    return {'matching': len(found), 'brokers': found[:limit]}


WORK_CONTACTS = ('Some companies sell the contact details of people at work: name, job, work email and phone, to sales teams. '
                 'They are written to like any other broker. Turn it off if no work address or job of yours could be in such a list.')


def work_contacts_on(state):
    """Letters go to work-contact sellers unless the person turned them off ("business off"). On by default in Anti Data Broker."""
    return state.get('business') is not False


def business(state, on=None):
    """Companies that sell work contacts (issue #94): say where things stand, or turn letters to them on or off.
    Turned off, a first letter written for one of them and not yet sent is thrown away, as skip does; one that went out carries on."""
    if on is not None:
        state['business'] = bool(on)
    if on is False:
        unwanted(state)
    return {'written_to': work_contacts_on(state), 'companies': sum(1 for b in state['brokers'].values() if b.get('business') and not b.get('same_as')), 'what': WORK_CONTACTS}


REGISTERED = ('California, Oregon and Texas make data brokers sign a public registry. The rest of the list was reported by people, with evidence, and many of those '
              'are people-search sites or work outside the US. All of them are written to, unless you choose only the ones on a registry. Brokers you added yourself are always written to.')


REGISTERED_ABROAD = ('You live outside the US. The registries only list brokers that signed up with US states, so this leaves out the brokers reported for where you live. '
                     'Most people outside the US should leave it off.')


def registered_warning(state):
    """What someone outside the US should know before they write only to registered brokers; '' for everyone else."""
    place = (state.get('profile') or {}).get('place')
    return REGISTERED_ABROAD if place and place not in laws.US_PLACES else ''


def registered_only(state):
    """Whether only brokers on a government registry are written to ("registered on"). Off by default."""
    return state.get('registered') is True


def off_registry(broker):
    """On the list because somebody reported it, not because it signed a registry or you added it."""
    return str(broker.get('source', '')).startswith('reported')


def registered(state, on=None):
    """Say whether only registered brokers are written to, or turn that on or off. Turned on, a first letter for any other
    broker that has not gone out is thrown away, as business() does; one that went out carries on."""
    if on is not None:
        state['registered'] = bool(on)
    gone = unwanted(state) if on else 0
    theirs = [b for b in state['brokers'].values() if not b.get('same_as')]
    return {'registered_only': registered_only(state), 'companies': len(theirs), 'not_registered': sum(1 for b in theirs if off_registry(b)), 'letters_thrown_away': gone, 'what': REGISTERED,
            **({'warning': registered_warning(state)} if registered_warning(state) else {})}


def turned_off(state, broker):
    """The class of brokers the person turned off that this one is in: 'business', 'registered', or '' for none."""
    return 'business' if broker.get('business') and not work_contacts_on(state) else 'registered' if registered_only(state) and off_registry(broker) else ''


def unwanted(state):
    """Once the person turned a class of brokers off, a first letter to one that nobody has seen yet is thrown away:
    then, and after a list update puts a company already on their list in that class. Returns how many."""
    gone = [ref for ref, r in state['requests'].items() if r['state'] == 'draft' and not r['sent_at'] and turned_off(state, state['brokers'].get(r['broker'], {}))]
    for ref in gone:
        del state['requests'][ref]
    return len(gone)


def read_again(state, keys):
    """Replies that came while you ignored these brokers were read and left alone: the next inbox check takes them up."""
    left = {ident for key in keys for ident in state.get('ignored_mail', {}).pop(key, [])}
    if left:
        state['read'] = [ident for ident in state.get('read', []) if ident not in left]


def ignore_broker(state, which, undo=False):
    """Stop pursuing one broker, named by a request reference or its key on the list: it gets no more letters,
    reminders, answers or forms from the tool, and its requests show as Ignored. Mail waiting to go to it is set aside
    unsent, and a first letter never sent is thrown away. Undo puts it back where it was; nothing set aside comes back."""
    which = str(which).strip()
    request = state['requests'].get(which.lower())
    key = request['broker'] if request else which if which in state['brokers'] else None
    if key is None:
        raise errors.Oops('No request or broker called ' + which[:40] + '.')
    skipped = set(state.get('skip', []))
    name = state['brokers'][key]['name']
    if undo:
        if key not in skipped:
            return name + ' was not ignored.'
        skipped.discard(key)
        read_again(state, [key])
    else:
        if key in skipped:
            return name + ' is already ignored.'
        skipped.add(key)
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] == key and r['state'] == 'draft' and not r['sent_at']]:
            del state['requests'][ref]
        records.clear_mail(state, lambda item: item['ref'] in state['requests'] and state['requests'][item['ref']]['broker'] == key, sent=False)
    state['skip'] = sorted(skipped)
    for r in state['requests'].values():
        if r['broker'] == key:
            records.log(r, 'No longer ignored.' if undo else 'Ignored by you: no more letters, reminders, answers or forms.')
    return (name + ' is no longer ignored: the tool carries on with it.') if undo else (name + ' is ignored: the tool sends it nothing more. Unignore it from the Ignored box.')


def skip_brokers(state, text, undo=False):
    """Leave brokers out. You decide who gets a letter: a broker you skip is never written to, and a letter
    already written for it but not yet sent is thrown away. Given a request's reference instead: a first letter not yet
    sent leaves that one broker out the same way; after that, it sets aside only the answer, reminder or notice written
    for that request and not yet sent, and does not count it as sent. REF:LABEL sets aside one of several."""
    want = str(text).strip().lower()
    ref, label = want.partition(':')[::2]
    request = state['requests'].get(ref)
    if request and (label or request['state'] != 'draft' or request['sent_at']):
        return {'set_aside': records.clear_mail(state, records.follow_up(state, ref, label, 'skip'), sent=False)}
    if not want:
        raise errors.Oops('Say which brokers: a word from their name.')
    keys = [request['broker']] if request else [key for key, b in state['brokers'].items() if want in b['name'].lower()]
    skipped = set(state.get('skip', []))
    skipped = skipped - set(keys) if undo else skipped | set(keys)
    state['skip'] = sorted(skipped)
    if undo:
        read_again(state, keys)
    else:
        for ref in [ref for ref, r in state['requests'].items() if r['broker'] in keys and r['state'] == 'draft' and not r['sent_at']]:
            del state['requests'][ref]
        records.clear_mail(state, lambda item: item['ref'] in state['requests'] and state['requests'][item['ref']]['broker'] in keys, sent=False)
    return {'brokers': sorted(state['brokers'][key]['name'] for key in keys), 'skipped_now': not undo}
