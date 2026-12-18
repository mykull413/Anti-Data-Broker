"""The Status report: where things stand, in sections a person can read at a glance."""

from . import VERSION, clock, extension, formfill, laws, mailboxes, records, roster, tbridge, tracker, updater

DONE = ('done', 'no_record')
WAITING = ('sent', 'acknowledged', 'answered')
STUCK = ('refused', 'bounced', 'id_wall')
YOURS = ('form', 'draft', 'answer_waiting', 'verify_email')


def line(label, value, indent=2):
    return ' ' * indent + label + ': ' + str(value)


def counted(state):
    """Each request's place, as the request list shows it: a written answer counts as not sent until it goes."""
    answers = {item['ref'] for item in state.get('mail', []) if item['label'].startswith('answer-')}
    counts = {}
    for request in state['requests'].values():
        key = request['state']
        if key == 'answered' and request['ref'] in answers:
            key = 'answer_waiting'
        elif records.form_waiting(request):
            key = 'form'
        counts[key] = counts.get(key, 0) + 1
    return counts


HOW = {'thunderbird': 'Thunderbird', 'direct': 'app password', 'none': 'not read'}


def addresses(state, profile):
    """Your addresses, each on a line of its own with how it is reached under it: they are too long to share a line."""
    main = str(profile.get('email', '')).strip().lower()
    others = [a for a in mailboxes.own_addresses(state) if a != main]
    rows = ['  Sends from:', '  ' + profile['email'], '  - ' + HOW[mailboxes.route(state, profile['email'])]] if main else []
    if others:
        rows.append('  Read only:')
        for address in others:
            rows += ['  ' + address, '  - ' + HOW[mailboxes.route(state, address)]]
    return rows


KINDS = (('letters', lambda label: label == 'request'), ('replies', lambda label: label.startswith('answer-')),
         ('reminders', lambda label: label == 'reminder'), ('final notices', lambda label: label == 'final-notice'))


def kinds(to_send):
    """What the emails waiting to go are: first letters, answers to brokers, reminders, final notices."""
    rows, left = [], list(to_send)
    for name, fits in KINDS:
        these = [item for item in left if fits(item['label'])]
        left = [item for item in left if not fits(item['label'])]
        if these:
            rows.append(line(name, len(these), 4))
    if left:
        rows.append(line('other', len(left), 4))
    return rows


FRESH_DAYS = 2  # the daily run refreshes the broker list: older than this, a run was missed
SEEN_DAYS = 14  # a browser button version older than this may have been updated since


def updates(state):
    """Each part, against the newest this copy has. Anti Data Broker itself has no place to look for a newer copy."""
    now, info = clock.now(), state.get('update') or {}
    if not updater.repo():
        rows = [line('Anti Data Broker', VERSION + ', no update source')]
    elif updater.version(info.get('latest', '')) > updater.version(VERSION):
        rows = [line('Anti Data Broker', 'Out of date! (' + VERSION + ', newest ' + info['latest'] + ')')]
    elif info.get('checked_at') and not info.get('problem'):
        rows = [line('Anti Data Broker', 'Up to Date!')]
    else:
        rows = [line('Anti Data Broker', VERSION + ', not checked yet' if not info.get('checked_at') else VERSION + ', could not check')]
    rows.append(line('Auto update', 'On' if updater.is_on(state) else 'Off'))
    at = state.get('brokers_at') or 0
    if not state['brokers']:
        rows.append(line('Broker list', 'Not loaded yet!'))
    elif roster.outdated(state) or at and now - at > FRESH_DAYS * clock.DAY:
        rows.append(line('Broker list', 'Out of date!' + (' (refreshed ' + clock.day(at) + ')' if at else '')))
    elif not at:  # a copy made before the refresh date was recorded: the next daily run records it
        rows.append(line('Broker list', 'Not refreshed yet (the next daily run refreshes it)'))
    else:
        rows.append(line('Broker list', 'Up to date!'))
    if mailboxes.via_thunderbird(state):
        have, newest = (state.get('thunderbird') or {}).get('addon', ''), tbridge.addon_version()
        rows.append(line('Thunderbird add-on', 'Not connected yet!' if not have else 'Up to date!' if extension.version(have) >= extension.version(newest)
                         else 'Out of date! (' + have + ', newest ' + newest + ')'))
    seen, newest = state.get('extension_seen') or {}, extension.MANIFEST['version']
    if not seen.get('version'):
        rows.append(line('Browser Extension', 'Not seen yet!'))
    elif extension.version(seen['version']) >= extension.version(newest):
        rows.append(line('Browser Extension', 'Up to date!'))
    else:
        rows.append(line('Browser Extension', 'Out of date! (' + seen['version'] + ', newest ' + newest + ')'))
    return rows


def section(title, rows):
    rows = [row for row in rows if row]
    return ['', title.upper()] + rows if rows else []


def show(state):
    """Print the report, with the daily task's next run when Windows can say."""
    from . import dashboard  # it imports a good deal: only now
    print(text(state, dashboard.next_run()))


def text(state, next_run=''):
    now, profile = clock.now(), state.get('profile') or {}
    counts = counted(state)
    total = len(state['requests'])
    overdue = sum(1 for r in state['requests'].values() if r['state'] in WAITING and r['due_at'] and r['due_at'] < now)
    done = sum(counts.get(k, 0) for k in DONE)
    out = ['Anti Data Broker status, ' + clock.day(now)]

    place = laws.PLACES.get(profile.get('place'), ('', ''))[0]
    out += section('You', [
        line('Name', profile.get('name') or 'not set up yet: run Setup'),
        line('Law of', place) if place else '',
    ] + addresses(state, profile))

    brokers = state['brokers']
    with_email = sum(1 for b in brokers.values() if b.get('email'))
    out += section('Brokers', [
        line('Known', len(brokers)),
        line('Take email', with_email),
        line('Form only', len(brokers) - with_email),
        line('Ignored by you', len(state.get('skip', []))) if state.get('skip') else '',
        line('Work-contact sellers', 'On' if roster.work_contacts_on(state) else 'Off'),
    ])

    out += section('Requests (' + str(total) + ')', [
        line('Finished', str(done) + (' (' + str(round(100 * done / total)) + '%)' if total else '')),
    ] + [line(tracker.STATE_WORDS[k], counts[k], 4) for k in DONE if counts.get(k)] + [
        line('Waiting on the broker', sum(counts.get(k, 0) for k in WAITING)),
    ] + [line(tracker.STATE_WORDS[k], counts[k], 4) for k in WAITING if counts.get(k)] + [
        line('Past their legal deadline', overdue, 4) if overdue else '',
        line('Waiting on you', sum(counts.get(k, 0) for k in YOURS)) if any(counts.get(k) for k in YOURS) else '',
    ] + [line(tracker.STATE_WORDS[k], counts[k], 4) for k in YOURS if counts.get(k)] + [
        line('Stuck', sum(counts.get(k, 0) for k in STUCK)) if any(counts.get(k) for k in STUCK) else '',
    ] + [line(tracker.STATE_WORDS[k], counts[k], 4) for k in STUCK if counts.get(k)])

    to_send = records.unsent(state)
    forms = formfill.own_browser_queue(state) if profile else []
    strangers = [s for s in state.get('strangers', []) if s['ref'] in state['requests']]
    todo = [
        line('Forms to fill', len(forms)) if forms else '',
        line('Emails to send', len(to_send)) if to_send else '',
    ] + kinds(to_send) + [
        line('Confirm your email', counts['verify_email']) if counts.get('verify_email') else '',
        line('Late brokers to chase', overdue) if overdue else '',
        line('Replies from unknown senders', len(strangers)) if strangers else '',
    ]
    out += section('For you to do', todo) or ['', 'FOR YOU TO DO', '  Nothing right now.']

    mail = []
    for reader, info in sorted((state.get('readers') or {}).items()):
        if mailboxes.route(state, reader) == 'direct':
            mail.append(line(reader, ('read ' + clock.day(info['last_read'])) if info.get('last_read') else 'not read yet'))
            if info.get('problem'):
                mail.append('    Problem: ' + info['problem'])
    bridge = tbridge.status(state)
    if bridge:
        mail.append(line('Thunderbird add-on', 'seen ' + clock.day(bridge['seen_at']) if bridge['seen_at'] else 'never connected'))
        for found in bridge['addresses']:
            mail.append(line(found['email'], 'read ' + clock.day(found['last_read']) if found['last_read'] else 'not read yet', 4))
        if bridge['waiting']:
            mail.append(line('Waiting for Thunderbird to send', bridge['waiting'], 4))
        if bridge['problem']:
            mail.append('    Problem: ' + bridge['problem'])
    replies = sum(len(r.get('replies') or ()) for r in state['requests'].values())
    mail.append(line('Replies saved', replies))
    out += section('Mail', mail)

    out += section('Update status', updates(state))
    out += section('Daily task', [line('Next run', next_run) if next_run else ''])
    return '\n'.join(out)
