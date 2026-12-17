"""What each menu item and command does when a person runs it."""

import hashlib
import http.client
import json
import os
import re
import smtplib
import sys
import urllib.request
from pathlib import Path

from . import VERSION, addresses, clock, errors, formcheck, formwatch, history, inbound, keep, laws, mailboxes, outbound, pages, person, persona, prompts, records, registry, replies, roster, storage, tbridge, tracker


def pick_place(default, guess=''):
    """Which law the letters use. With a `guess` from the country and state typed just before, one Enter accepts it;
    typing list (or a number or name from it) picks another. With no guess, the whole list."""
    keys = list(laws.PLACES)
    if guess in keys:
        print('Your requests will use the law for: ' + laws.PLACES[guess][0] + '. Press Enter to accept, or type list to choose another.')
        while True:
            answer = prompts.ask('Location for your requests', laws.PLACES[guess][0]).strip()
            if answer.lower() in ('/back', '/forward'):
                return answer.lower()
            if answer.lower() == 'list':
                break
            number = prompts.menu_number(answer.lower(), len(keys))
            if number:
                return keys[number - 1]
            for key in keys:
                if answer.lower() in (key, laws.PLACES[key][0].lower()):
                    return key
            print('Press Enter to accept, or type list to see every choice.')
    print('Which location should the tool use for your request? Choose Anywhere else for a general privacy-policy request.')
    for number, key in enumerate(keys, 1):
        print('   ' + str(number) + '. ' + laws.PLACES[key][0])
    while True:
        answer = prompts.ask('Pick a number', str(keys.index(default) + 1 if default in keys else len(keys))).lower()
        if answer in ('/back', '/forward'):
            return answer
        number = prompts.menu_number(answer, len(keys))
        if number:
            return keys[number - 1]
        for key in keys:
            if answer in (key, laws.PLACES[key][0].lower()):
                return key
        print('Pick one number from the list. If you move around, pick where you live most of the year. Not sure? Pick ' + str(len(keys)) + '.')


def region_prompt(country):
    country = ' '.join(country.casefold().replace('.', '').split())
    if country in ('uk', 'gb', 'gbr', 'united kingdom', 'great britain', 'england',
                   'scotland', 'wales', 'northern ireland',
                   'united kingdom of great britain and northern ireland'):
        return 'County or local area'
    if country in ('us', 'usa', 'united states', 'united states of america', 'au', 'aus', 'australia'):
        return 'State or territory'
    if country in ('ca', 'can', 'canada'):
        return 'Province or territory'
    if country in ('jp', 'jpn', 'japan', '日本'):
        return 'Prefecture'
    return 'County, province, state or other region'


def uses_line(profile):
    """Which of your optional details go into letters and which into forms, in one line."""
    saved = [(key, label) for key, label in person.DETAILS if profile.get(key)]
    letters = [label.lower() for key, label in saved if person.uses(profile, key, 'letters')]
    kept = [label.lower() for key, label in saved if not person.uses(profile, key, 'letters') and person.uses(profile, key, 'forms')]
    return (('Letters give your name, email' + ''.join(', ' + w for w in letters) + '.') + (' Forms also get your ' + ', '.join(kept) + '.' if kept else ''))


def do_use(state, key, where, on):
    print(person.set_use(state, key, where, on))
    if where == 'letters':
        rewritten = tracker.redraft(state)
        if rewritten:
            print(str(len(rewritten)) + ' letter' + 's' * (len(rewritten) != 1) + ' not sent yet were written again with this choice.')


def do_setup(state):
    old = dict(state.get('profile') or {})
    print('\nWhose details should the brokers remove? Your answers are saved on this computer.')
    print('When you send a request, the broker receives the details in that letter.')
    print('Enter to continue | Ctrl+Q to quit')
    print('Location details are optional: give as much or as little as you like (just your state is fine). Leave a blank to skip it, or type - to clear a saved value.')
    print('A street address, ZIP, phone number and date of birth are left out of letters unless you choose; the browser button can fill them into forms.')
    fields = [('name', 'Your full legal name'), ('email', 'The email address that sends the letters (brokers reply here)'),
              ('email2', 'Your other email addresses brokers may know you by, separated by commas (optional; - to clear)'),
              ('reply_only', 'Did you make the sending address just for this? Then brokers are only given your other addresses (y/n)'),
              ('alias_domain', 'Your own catch-all domain, to give each broker its own address (optional; - to clear)'),
              ('country', 'Country or territory (optional)'), ('city', 'Town, city, village or other locality (optional)'),
              ('region', ''), ('postcode', 'ZIP or postal code (optional)'), ('street', 'Street address, with any apartment number (optional)'),
              ('phone', 'Phone number (optional)'), ('birthday', 'Date of birth, like 04/23/1980 or April 23 1980 (optional)'), ('place', '')]
    index, back = 0, False
    while True:
        field, label = fields[index]
        if field == 'reply_only' and not old.get('email2', '').strip():
            old['reply_only'] = False  # only one address: brokers are given it whatever it is
            index += -1 if back else 1
            continue
        if field == 'alias_domain' and not old.get('alias_domain') and not os.environ.get('FDB_ADVANCED'):
            # Your own catch-all domain is for the few who run one: asked only once it is set, or with FDB_ADVANCED=1.
            old.setdefault('alias_domain', '')
            index += -1 if back else 1
            continue
        back = False
        if index == 1:
            print('/back for the previous field | /forward to keep an answer')
        if field == 'region':
            label = region_prompt(old.get('country', '')) + ' (optional)'
        default = ('y' if old.get(field) is True else 'n') if field == 'reply_only' else old.get(field, '')
        answer = pick_place(default, laws.guess_place(old.get('country', ''), old.get('region', ''))) if field == 'place' else prompts.ask(label, default)
        if answer.lower() == '/back':
            if index == 0:
                print('This is the first field.')
            index, back = max(0, index - 1), True
            continue
        if answer.lower() == '/forward':
            if field not in old:
                print('Answer this field first, or press Enter to leave an optional field blank.')
                continue
        elif field == 'reply_only':
            # Kept as a real yes or no, so a "n" kept with Enter when setup asks again stays no.
            if answer.strip().lower() not in ('y', 'yes', 'n', 'no'):
                print('Answer y or n.')
                continue
            old[field] = answer.strip().lower() in ('y', 'yes')
        else:
            old[field] = '' if field in ('city', 'region', 'country', 'email2', 'alias_domain', 'street', 'postcode', 'phone', 'birthday') and answer == '-' else answer
        index += 1
        if index < len(fields):
            continue
        index = 0
        try:
            person.set_profile(state, old['name'], old['email'], old['city'], old['region'], old['country'], old['place'], '' if old['email2'].strip() == '-' else old['email2'],
                               old.get('reply_only') is True, old.get('alias_domain', ''), old.get('street', ''), old.get('postcode', ''), old.get('phone', ''), old.get('birthday', ''))
            break
        except errors.Oops as problem:
            print('\n' + str(problem) + ' Try again; press Enter to keep an answer.\n')
    saved, known = state['profile'], person.lookup_emails(state['profile'])
    print('Saved. No ID, ever. ' + uses_line(state['profile']) + ' Change what goes where in the dashboard, under Your info and data.'
          + ('\nEach broker is written from an address of its own at ' + saved['alias_domain'] + ', which it is asked not to add to your records. Letters give brokers '
             + ', '.join(known) + ' to find you by.' if saved.get('alias_domain')
             else '\nLetters give brokers only ' + ', '.join(known) + ' to find you by, and are sent from ' + saved['email'] + ', which they are asked not to add to your records.' if saved.get('reply_only')
             else ('\nLetters will list both email addresses so brokers can find either one.' if len(known) == 2 else '\nLetters will list all ' + str(len(known)) + ' email addresses so brokers can find any of them.') * ('email2' in saved)))
    rewritten = tracker.redraft(state)
    if rewritten:
        print(str(len(rewritten)) + ' letter' + 's' * (len(rewritten) != 1) + ' not sent yet now carry these details.')
    if old['place'] == 'california':
        print('\n' + person.DROP_TIP)


def do_import(state):
    print('\nLoading brokers and platforms from public registries and reviewed sources...')
    result = roster.load_brokers(state)
    print('Loaded {in_registry:,} entries from {from}.'.format(**result))
    print('New to your list: {new:,} | With an email address: {with_email:,} | Removed: {dropped:,}'.format(**result))
    print(registry.REGISTRY_CREDIT)


BROKER_REGIONS = {
    'Africa': {'south_africa'},
    'Asia': {'india', 'israel', 'japan', 'turkey'},  # Türkiye with Israel under Western Asia, as the UN M49 regions place them
    'Europe': {'eu', 'uk', 'switzerland'},
    'North America': {'california', 'new_jersey', 'us_other', 'quebec', 'canada_other', 'mexico'},
    'Oceania': {'australia'},
    'South America': {'argentina', 'brazil', 'chile', 'colombia', 'ecuador', 'peru', 'uruguay'},
}


def browse_brokers(state):
    options = list(BROKER_REGIONS) + ['Region unspecified', 'All brokers']
    print('\nChoose a region')
    for number, label in enumerate(options, 1):
        print('  {}. {}'.format(number, label))
    print('  0. Back to menu')
    while True:
        answer = prompts.ask('Region').strip().lower()
        if answer in ('0', 'b', 'back'):
            return
        number = int(answer) if len(answer) == 1 and answer.isdecimal() else 0
        if 1 <= number <= len(options):
            break
        print('Choose a region number, or 0 to go back.')

    label = options[number - 1]
    roster.load_brokers(state)
    known_places = set().union(*BROKER_REGIONS.values())
    matches = []
    for key, broker in state['brokers'].items():
        if key.startswith('app-') or broker.get('same_as'):
            continue
        places = set(broker.get('only') or ())
        if (label == 'All brokers' or places.intersection(BROKER_REGIONS.get(label, ()))
                or (label == 'Region unspecified' and not places.intersection(known_places))):
            matches.append(broker)
    print('\n{} ({} brokers)'.format(label, len(matches)))
    for number, broker in enumerate(sorted(matches, key=lambda b: b['name'].casefold()), 1):
        contact = broker.get('email') or addresses.form_url(broker)
        print('  {}. {}{}'.format(number, broker['name'], ' | ' + contact if contact else ''))
    if label in BROKER_REGIONS:
        print('Based on recorded coverage. Brokers without a known region are under Region unspecified.')


def do_letters(state, limit=20, match=None, everything=False):
    if person.need_profile(state) and not state['brokers']:  # no list yet (the region menu can be left without one): get it now
        print('\nGetting the list of data brokers first...')
        roster.load_brokers(state)
    if match is None:
        match = prompts.ask('\nWrite to every broker, or only names containing a word? (Enter for every broker)')
    made = tracker.prepare(state, limit, match, everything=everything)
    if everything and made:
        print('\nYou asked for everything. A platform that gets one of these letters is asked to close your account and delete all of it. Download your data first: run "apps".')
    if not made:
        print('\nNo new letters to write. Everyone ' + ('matching "' + match + '" ' if match else '') + 'has been asked, publishes no email address (see "forms", or "apps" for a platform), or you have no brokers yet (run "brokers").')
        return
    print('\nEach letter includes your name and email address, plus any second email, locality, region and country or territory you supplied.')
    print('\nWrote ' + str(len(made)) + ' letters. Drafts are in ' + str(storage.home() / 'outbox') + '\n')
    for request in made[:5]:
        broker = state['brokers'][request['broker']]
        print('  ' + request['ref'] + '  ' + broker['name'] + '  <' + broker['email'] + '>')
    if len(made) > 5:
        print('  ... and ' + str(len(made) - 5) + ' more.')
    print('\nSending costs nothing. Use the free mailbox you already have. Two ways:')
    print('  1. Open this page and click one button per letter, then run "sent all" (in the menu: "' + pages.MENU_SEND + '", then yes):')
    print('       ' + pages.write_send_page(state))
    print('  2. Or run "send" and let this tool send them all. ' + outbound.SMTP_HELP)
    print('\nTip: a separate free address just for this keeps their replies out of your real inbox.')


def do_forms(state, limit=10, match=''):
    tracker.prepare_forms(state, limit, match)
    waiting = [r for r in state['requests'].values() if records.form_waiting(r)]
    if not waiting:
        print('\nNo form-only brokers' + (' matching "' + match + '"' if match else '') + ' waiting. Either you did them all, or run "brokers" first.')
        return
    print('\n' + str(len(waiting)) + ' brokers insist on their own form. Of course they do.')
    print('Open this page. It has each form and your details ready to paste:\n  ' + pages.write_forms_page(state))
    print('You press submit and you do the CAPTCHA. Then run "sent" with the references you finished (in the menu: "' + pages.MENU_SEND + '", then yes).')
    print('If a form demands a photo of your ID, close the tab and run "noid" with its reference. The request carries on without it.')


def do_send(state, limit=20):
    person.need_profile(state)
    if mailboxes.main_via_thunderbird(state):
        tracker.send_all(state, limit)
        waiting = len(tracker.to_send(state, limit))
        if waiting:
            tbridge.wake_up(state, 'send')  # the command waits for Thunderbird once it lets go of your records
            print(str(waiting) + ' to send through Thunderbird.')
        else:
            print('Nothing is waiting to be sent.')
        return
    if not outbound.smtp_host(person.need_profile(state)):  # a provider it does not know (issue #44): ask, the way it asks for the password
        host = prompts.ask('Sending (SMTP) server for ' + addresses.email_domain(state['profile']['email']) + ', from your provider\'s help pages (Enter if you do not know it)')
        if host:  # never guessed; kept for this run only, so "inbox" in the same session finds it too
            os.environ['FDB_SMTP_HOST'] = host
    outbound.check_sign_in(state['profile'])
    password = None if os.environ.get('FDB_SMTP_PASS') or not outbound.smtp_host(state['profile']) else prompts.read_prompt('App password for ' + state['profile']['email'] + ' (not saved): ', secret=True)
    done = tracker.send_all(state, limit, password)
    print(('Sent: ' + ', '.join(done) + '\nThe clock is running. They hate that.') if done else 'Nothing is waiting to be sent.')
    if tracker.held(state):
        print('\nNot sent: ' + ', '.join(sorted(set(tracker.held(state).values()))) + '. ' + tracker.HELD + '\n  ' + pages.write_send_page(state))


def send_menu(state):
    """The menu's send step. The free way is the send page's buttons, and the menu had no way to say they were used: a
    letter sent from the page stayed a draft, nothing chased it, and the broker's reply to it was refused (issue #96)."""
    if records.unsent(state) or any(records.form_waiting(r) for r in state['requests'].values()):
        if prompts.ask('\nDid you send them yourself, with the buttons on your send page or forms page? (y/N)').lower() in ('y', 'yes'):
            refs = prompts.ask('Which ones? Their references, with spaces between them (Enter for every letter on your send page)').split()
            print('Marked as sent: ' + (', '.join(tracker.record_sent(state, refs or ['all'])) or 'nothing') + '\nThe clock is running. They hate that.')
            return
    do_send(state)


def do_reply(state, ref=None, file=None):
    if ref and not file and not re.fullmatch(r'req-[0-9a-f]{8}', ref) and Path(ref).is_file():
        ref, file = None, ref  # they gave the file and left the reference to be found in it
    if file:
        text = Path(file).read_text(encoding='utf-8', errors='replace')
    else:
        print('Paste the reply. Finish with a line containing only a dot.')
        text = ''.join(iter(lambda: (lambda line: '' if line.strip() == '.' else line)(sys.stdin.readline()), ''))
    if not ref and not replies.find_ref(state, text) and text.strip():
        maybe = replies.maybe_refs(state, text)  # issue 115: the broker rewrote the subject line and the reference went with it
        if maybe:
            print('\nThere is no reference in it, but it names a company you wrote to. It may answer:\n' + ''.join('  ' + str(n) + '. ' + replies.about(state, key) + '\n' for n, key in enumerate(maybe, 1)))
        answer = prompts.ask('Which request is this about? Type its number, or the req-... reference' if maybe else
                             'Which request is this about (the req-... reference in the subject line; "find" with the company\'s name shows it)')
        number = prompts.menu_number(answer, len(maybe))
        ref = maybe[number - 1] if number else answer
    result = replies.read_reply(state, ref, text)
    keep.keep(state, result.get('ref') or ref, text=text, kind=result.get('kind', ''), how='pasted')
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result['answer']:
        answer = result['answer']
        if answer.get('to'):
            print('\nYour answer is written. Reply to their email with this text. It is also on your send page:\n  ' + pages.write_send_page(state) + '\n\n' + answer['body'])
        else:
            print('\nYour answer is written. Reply to their email with this text:\n\n' + answer['body'])


def do_chase(state):
    out = tracker.chase(state)
    if not out['reminders'] and not out['complaints']:
        print('\nNobody to chase today. Come back when they are late. They will be late.')
    print(''.join('\nReminder for ' + item['broker'] + (' placed on your forms page.\n' if item.get('form') else ' written.\n') for item in out['reminders']), end='')
    if any(item.get('to') for item in out['reminders']):
        print('\nSend the reminders from your send page, or run "send":\n  ' + pages.write_send_page(state))
    if any(item.get('form') for item in out['reminders']):
        print('\nSubmit the form reminders from your forms page, then run "sent" with their references:\n  ' + pages.write_forms_page(state))
    for item in out['complaints']:
        print('\n' + item['broker'] + ' ' + item['why'] + '.\nComplain to ' + item['regulator'] + '. ' + item['how'] + '\nInclude: ' + item['include'])


def do_inbox(state):
    missing = []
    found = inbound.inbox(state, None if not inbound.imap_host(person.need_profile(state)) or os.environ.get('FDB_SMTP_PASS') or mailboxes.main_via_thunderbird(state) else prompts.read_prompt('App password for ' + state['profile']['email'] + ' (not saved): ', secret=True), missing=missing)
    print('\n\n'.join(item['broker'] + ': ' + item['meaning'] for item in found) or 'No new replies.')
    if missing:
        print('\n' + inbound.MISSING_FOLDERS + ', '.join(missing))
    if any(item['answer'] and item['answer'].get('to', True) for item in found):
        print('\nYour answers are written. Send them from your send page, or run "send":\n  ' + pages.write_send_page(state))
    for item in formcheck.find_forms_in_policies(state):
        print('\n' + item['broker'] + ': their form link was only their privacy policy or home page. The request form (or privacy policy) it links to is now on your forms page:\n  ' + item['form'])
    for line in formwatch.look_ahead(state):
        print('\n' + line)
    tbridge.wake_up(state, 'read')  # addresses read through Thunderbird: the command waits for its round afterwards


def do_more(state):
    print('\n' + ('\n\n'.join(person.more(state)) or 'Nothing checked for where you live yet. The letters are still yours to send.'))


def version_line():
    return 'Anti Data Broker ' + VERSION


def do_update(state=None):
    """Which version this is. Anti Data Broker is a personal edition handed out as a folder: it never asks the internet
    for a newer copy (a package with a similar name on PyPI would not be this one), and never changes its own files."""
    print('This is Anti Data Broker ' + VERSION + ', a personal edition of the open-source fuck_data_brokers project.\n'
          'It does not check online for updates. A newer copy comes from whoever gave you this one: replace the program\n'
          'files with the new ones. Your details, letters and replies stay where they are, in ' + str(storage.home()) + '.')


PWNED_RANGE = 'https://api.pwnedpasswords.com/range/'


def times_leaked(password):
    """How many times Have I Been Pwned has seen this exact password in leaks. Only the first five characters of its
    SHA-1 fingerprint leave this computer. The service answers with every fingerprint that starts with them, padded
    with dummies so even the answer's size says nothing, and the match is made here."""
    fingerprint = hashlib.sha1(password.encode('utf-8')).hexdigest().upper()  # nosec B324: the service's lookup format, not a password store
    asked = urllib.request.Request(PWNED_RANGE + fingerprint[:5], headers={'User-Agent': 'anti_data_broker/' + VERSION + ' (password leak check)', 'Add-Padding': 'true'})
    try:
        with urllib.request.urlopen(asked, timeout=15) as answer:  # nosec B310
            lines = [line.strip() for line in answer.read(4 * 1024 * 1024).decode('ascii').splitlines() if line.strip()]
    except (OSError, ValueError, http.client.HTTPException) as problem:
        raise errors.Oops('Could not ask Have I Been Pwned (' + str(problem) + '). At most the first five characters of the fingerprint went out.')
    if not lines or not all(re.fullmatch(r'[0-9A-F]{35}:[0-9]+', line) for line in lines):  # a captive portal's page is not "never leaked"
        raise errors.Oops('Have I Been Pwned answered with something that is not its list of fingerprints. Nothing was decided; try again later.')
    return next((int(line[36:]) for line in lines if line[:35] == fingerprint[5:]), 0)  # padding lines count 0


def verdict(count):
    """What to tell the person once the count is in."""
    if count:
        return 'Leaked. This exact password shows up ' + format(count, ',') + ' times in known breaches. Change it everywhere you use it.'
    return 'Not in any known leak. That means nobody has leaked it yet, not that it is a good password.'


def do_password(state=None):
    """Asks for a password without showing it, checks it, and forgets it. It is never kept or written anywhere, and
    MCP has no tool for it: an AI that drives this tool would read the password."""
    print('Check whether a password of yours is in a known leak. It is not shown, not kept, and never leaves this computer:\n'
          'only the first five characters of its SHA-1 fingerprint go to Have I Been Pwned.')
    password = prompts.read_prompt('Password (Enter to skip): ', secret=True)
    if not password:
        print('Nothing checked.')
        return
    print(verdict(times_leaked(password)))


def attempt(action, gap=''):
    try:
        return action() and 0 or 0  # whatever a command returns, working is 0
    except errors.Oops as problem:
        print(gap + str(problem))
    except (EOFError, KeyboardInterrupt):
        print('\nStopped. Nothing was lost.')
        return 130
    except (OSError, smtplib.SMTPException) as problem:
        print(gap + outbound.explain(problem))
    return 1


def do_update_list(args):
    try:
        files = dict(item.split('=', 1) for item in args.files)
        if any(key not in [source['key'] for source in registry.SOURCES] for key in files) or any('=' not in item for item in args.files):
            raise errors.Oops('Use --from KEY=FILE with one of: ' + ', '.join(source['key'] for source in registry.SOURCES))
        report = registry.write_list(args.file, files)
    except (errors.Oops, ValueError) as problem:
        print(str(problem))
        return 1
    print(''.join(label + name + '\n' for label, key in (('new:  ', 'new'), ('gone: ', 'gone'), ('problem: ', 'problems')) for name in report[key]) + report['line'])
    return 0


def do_find(state, text):
    found = roster.find_brokers(state, text)
    # Issue 115: each letter's reference under its company, for a reply whose subject line lost it.
    print(''.join('  ' + broker['name'] + '  <' + (broker['email'] or 'no email, form only') + '>  ' + broker['status'] + '\n'
                  + ''.join('      ' + '  '.join(part for part in (r['ref'], 'sent ' + r['sent'] if r['sent'] else '', tracker.STATE_WORDS.get(r['state'], r['state']), 'their number ' + r['theirs'] if r['theirs'] else '') if part) + '\n' for r in broker['requests'])
                  for broker in found['brokers'])
          + str(found['matching']) + ' brokers match.' + (' Showing the first 50.' if found['matching'] > 50 else ''))


def do_list(state, text='', page=1, hide=False, theirs=None):
    """Every request on one line, with the broker's own number for it (issue 115)."""
    if theirs:
        request = tracker.set_their_ref(state, theirs[0], theirs[1])
        return print('Noted: ' + request['ref'] + ' is ' + request['their_ref'] + ' to them.')
    shown = tracker.listing(state, text, page, hide)
    if not shown['rows']:
        return print('No requests' + (' to a company whose name contains "' + text + '"' if text else ' yet. Run "letters" to write the first ones') + '.')
    head = {'ref': 'reference', 'sent': 'sent', 'state': 'where it stands', 'theirs': 'their number', 'company': 'company'}
    rows = [head] + [dict(row, sent=row['sent'] or 'not sent') for row in shown['rows']]
    width = {key: max(len(row[key]) for row in rows) for key in ('ref', 'sent', 'state', 'theirs')}
    print(''.join('  ' + '  '.join(row[key].ljust(width[key]) for key in width) + '  ' + row['company'] + '\n' for row in rows)
          + str(shown['requests']) + (' request.' if shown['requests'] == 1 else ' requests.') + (' Page ' + str(shown['page']) + ' of ' + str(shown['pages']) + '.' if shown['pages'] > 1 else '')
          + (' Next: list --page ' + str(shown['page'] + 1) + '.' if shown['page'] < shown['pages'] else '')
          + ('' if hide else ' Their number shows once a reply gives one; "list --theirs REF NUMBER" notes one by hand.'))


def do_skip(state, text, undo):
    done = roster.skip_brokers(state, text, undo)
    if 'set_aside' in done:
        return print('Set aside, not sent: ' + (', '.join(done['set_aside']) or 'nothing was waiting to go for that request') + '.')
    names = done['brokers']
    print(('No longer skipping ' if undo else 'Skipping ') + str(len(names)) + ' brokers' + (': ' + ', '.join(names[:8]) + (' ...' if len(names) > 8 else '') if names else '.'))


def do_business(state, switch=None):
    """Turn letters to work-contact sellers on or off. From the menu (no switch given) it explains and asks."""
    if switch is None:
        now = roster.business(state)
        print('\n' + now['what'] + '\n\nRight now they are ' + ('written to.' if now['written_to'] else 'not written to.'))
        switch = {'y': 'on', 'n': 'off'}.get(prompts.ask('Write to them? (y/n, Enter to leave it as it is)').lower()[:1], '')
    done = roster.business(state, {'on': True, 'off': False}.get(switch))
    print(str(done['companies']) + ' companies on your list sell work contacts. They are ' + ('written to: the next "letters" or "auto" includes them.' if done['written_to'] else 'not written to.')
          + ('' if switch else ' Run "business on" or "business off" to change it.'))


SAVED_EMAILS = 'Saved emails'


def do_saved(state):
    """Read the emails you saved as files in the Saved emails folder of your data folder. One that was read moves to its
    "read" folder; one the tool could not place stays, so you can name its request."""
    folder = storage.home() / SAVED_EMAILS
    folder.mkdir(exist_ok=True)
    files = sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith('.'))
    if not files:
        print('No saved emails waiting. Save each broker email as a file (its raw source, or its text) in:\n  ' + str(folder))
        return
    done, read = folder / 'read', 0
    for path in files:
        if path.stat().st_size > inbound.READ_FILE_LIMIT:
            print(path.name + ': too big to be one email; left where it is.')
            continue
        try:
            item = inbound.read_saved_mail(state, path.read_bytes(), path.name)
        except errors.Oops as problem:
            print(path.name + ': ' + str(problem))
            continue
        print(path.name + ' - ' + item['broker'] + ': ' + item['meaning'] + '\n')
        if item['kind'] != 'unmatched':
            done.mkdir(exist_ok=True)
            target = done / path.name
            while target.exists():
                target = done / ('1-' + target.name)
            path.replace(target)
            read += 1
    print(str(read) + ' of ' + str(len(files)) + ' read. Read ones moved to: ' + str(done))


def do_stranger(state, key, answer):
    """Your answer about a reply from a sender the tool did not know; after "theirs", the inbox is read at once."""
    print(inbound.answer_stranger(state, key, answer == 'theirs'))
    if answer == 'theirs' and os.environ.get('FDB_SMTP_PASS') and inbound.imap_host(person.need_profile(state)):
        print()
        do_inbox(state)


def do_mailbox(state, address='', how=''):
    """How each of your addresses is read (and, for the address of your requests, sent from): with an app password, or
    through Thunderbird. With an address and a way, switch it."""
    main = str(person.need_profile(state).get('email', '')).strip().lower()
    if not address:
        for each in mailboxes.own_addresses(state):
            print(each + (' (your address for requests: sends and reads)' if each == main else ' (read only)') + ': ' + mailboxes.way(state, each))
        print('\nSwitch one: mailbox ADDRESS thunderbird   or   mailbox ADDRESS direct')
        return
    address = address.strip().lower()
    if address not in mailboxes.own_addresses(state):
        raise errors.Oops(address + ' is not one of your addresses. Run "setup" to add it first.')
    if not how:
        print(address + ': ' + mailboxes.way(state, address))
        return
    if not mailboxes.can_choose(address):
        raise errors.Oops(mailboxes.known(mailboxes.domain_of(address)))
    mailboxes.set_route(state, address, how)
    if how == 'direct':
        if address == main:
            print(address + ' now sends and reads with its app password again. Setup.cmd saves one if none is saved yet.')
        else:
            print(address + ' is now read with an app password: run "readers add ' + address + '" to give it one.')
        return
    tbridge.register()
    xpi = tbridge.build_xpi()
    ready = address in ((state.get('thunderbird') or {}).get('accounts') or [])
    print(address + ' now ' + ('sends and reads' if address == main else 'is read') + ' through Thunderbird, the way it did with an app password.')
    if not ready:
        print('To finish, once:\n'
              '  1. In Thunderbird, add ' + address + ': Account Settings, then Add Mail Account. It signs in with ' +
              ('Google\'s' if mailboxes.known(mailboxes.domain_of(address)) == mailboxes.GOOGLE else 'your provider\'s') + ' own window.\n'
              '  2. Install the add-on if it is not there yet (or to update it): Add-ons Manager, the gear, Install Add-on From File:\n     ' + str(xpi) + '\n'
              '  3. Restart Thunderbird. The dashboard\'s mailbox panel then says the add-on is connected.')
    if address == main:
        print('Then run "tbtest" to send a test letter to yourself through it.')


def do_readers(state, action='list', address='', server=''):
    """Your other addresses: which are read, and adding or removing one. Reading only: nothing is ever sent from them."""
    if action == 'list':
        found = mailboxes.readers(state)
        print('\n'.join(a + ' at ' + r['host'] + ': ' + (r['problem'] or ('read ' + clock.day(r['last_read']) if r.get('last_read') else 'not read yet')) for a, r in sorted(found.items()))
              or 'None of your other addresses are read. Add one: readers add ADDRESS')
        return
    if not address:
        raise errors.Oops('Give the address too: readers ' + action + ' you@example.com')
    if action == 'remove':
        print(('No longer read: ' if mailboxes.remove(state, address) else 'It was not being read: ') + address + '. Its saved password is deleted.')
        return
    host, how = server, ''
    if not host:
        found = mailboxes.find_server(address, online=prompts.read_prompt('Ask Thunderbird\'s public list of providers which server reads ' + mailboxes.domain_of(address) + '? Only the domain is sent. [y/N] ').strip().lower().startswith('y'))
        if isinstance(found, str):
            raise errors.Oops(found)
        if found:
            host, how = found
        else:
            host = prompts.read_prompt('Its reading (IMAP) server, such as imap.' + mailboxes.domain_of(address) + ': ').strip()
    print('Reading server: ' + host + ('\n' + how if how else ''))
    secret = prompts.read_prompt('App password for ' + address + ' (typed, not shown): ', secret=True)
    if not ''.join(secret.split()):
        raise errors.Oops('No password typed; nothing was added.')
    mailboxes.test_login(host, address, ''.join(secret.split()))
    mailboxes.add(state, address, host)
    mailboxes.save_password(address, secret)
    print('Signed in, read only. Replies at ' + address + ' are read with every inbox check from now on. Nothing is ever sent from it.')


def do_again(state, ref, address=''):
    print(tracker.write_again(state, ref, address))
    print('Your send page: ' + pages.write_send_page(state))


def do_changes(state):
    shown = history.recent(state)
    if not shown:
        return print('Nothing yet. Your clicks on a request (Submitted, Form demands ID, Ignore, Write again and the like) show here, and can be undone.')
    for item in shown:
        print('  ' + item['when'] + '  ' + item['name'] + ': you ' + item['what'] + '.'
              + ('  (undone)' if item['undone'] else '  undo ' + item['id'] if item['can_undo'] else '  (changed since: cannot be undone)'))


def do_noid(state, ref):
    result = tracker.form_demands_id(state, ref)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result.get('answer'):
        print('\nYour answer is written and on your send page:\n  ' + pages.write_send_page(state) + '\n\n' + result['answer']['body'])


def do_notmine(state, ref):
    do_wall(state, ref, 'not_resident')


def do_wall(state, ref, kind):
    result = tracker.form_wall(state, ref, kind)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result.get('answer'):
        print('\nYour answer is written and on your send page:\n  ' + pages.write_send_page(state) + '\n\n' + result['answer']['body'])


def do_checkform(state, ref, url=''):
    found = formcheck.form_check(state, ref, url)
    print('\n' + found['broker'] + ': ' + found['url'] + '\n' + found['meaning'])
    for field in found['fields']:
        if field['required'] != 'no' or field['asks'] not in ('', *formcheck.LETTER_GIVES):
            print('  ' + {'yes': 'required ', 'sometimes': 'sometimes', 'no': 'optional '}[field['required']] + '  ' + field['label'] + ('  (' + field['asks'] + ')' if field['asks'] else ''))


def do_auto(state, limit, send, read):
    done = tracker.routine(state, limit, send, read)
    sending = send and mailboxes.main_via_thunderbird(state) and bool(state.get('tb_send'))
    if read or sending:
        tbridge.wake_up(state, 'send' if sending else 'read')
    for label, value, page in [('Brokers new to the list: ', done['new_brokers'], None), ('Letters written:         ', done['letters_written'], None), ('Reminders written:       ', done['reminders_written'], None),
                               ('Sent:                    ', sum('(bounced' not in s for s in done['sent']), None), ('Waiting for you to send: ', done['waiting_to_send'], 'send_page'), ('Forms waiting for you:   ', done['forms_waiting'], 'forms_page')]:
        print(label + str(value) + ('   ' + done[page] if page and value else ''))
    if done['complaints_ready']:
        print('Brokers to complain about: ' + str(done['complaints_ready']) + '   run "chase" to see where')
    print('\n'.join(done['notes']), end='\n' if done['notes'] else '')


def persona_list():
    print('\nBe someone else for the trackers. Data brokers love a profile; give them the wrong one.\n')
    people = list(persona.everyone().values())
    for number, who in enumerate(people, 1):
        print('  {}. {} ({}){}\n       {}'.format(number, who['name'], who['key'], '  [yours]' * who['yours'], who['about']))
    return people


def persona_wear(name, minutes=5, show=False):
    """One session. The state is read and saved around it, never held while the browser reads: a session takes
    minutes, and a scheduled "auto" must not be kept waiting for it."""
    with storage.one_at_a_time():
        runs = (storage.load().get('persona') or {}).get('runs', [])
    if not name and not runs:
        raise errors.Oops('Which persona? Run "persona" to see them, then "persona run NAME".')
    who = persona.get(name or runs[-1]['persona'])
    if not 1 <= minutes <= 60:
        raise errors.Oops('A session lasts 1 to 60 minutes.')
    if not runs:
        print('\n' + persona.WHAT_IT_IS)
    print('\nFor up to ' + str(minutes) + ' minute' + 's' * (minutes != 1) + ' you are: ' + who['name'] + '. Ctrl+C stops it.')
    done = persona.session(who, minutes, show)
    with storage.one_at_a_time():
        state = storage.load()
        persona.record(state, done)
        storage.save(state)
    print('Read ' + str(len(done['read'])) + ' page' + 's' * (len(done['read']) != 1) + ' as ' + who['name'] + '.' + (' ' + str(len(done['failed'])) + ' would not open.') * bool(done['failed'])
          + ' Once is a blip: put "persona run ' + who['key'] + '" on a schedule and let it pile up.')


def do_persona(action='list', name='', minutes=5, show=False):
    if action == 'list':
        persona_list()
        print('\nWear one:  persona run NAME      Add your own:  persona template, then persona add FILE\n\n' + persona.WHAT_IT_IS)
    elif action == 'template':
        print(json.dumps(persona.STARTER, indent=1))
    elif action == 'status':
        with storage.one_at_a_time():
            rows = persona.history(storage.load())
        print(''.join('  {persona}: {sessions} sessions, {pages_read} pages read, {first} to {last}\n'.format(**row) for row in rows) or 'No persona worn yet. Run "persona" to pick one.')
    elif action == 'run':
        persona_wear(name, minutes, show)
    elif not name:
        raise errors.Oops('Say which one: persona ' + action + (' FILE' if action == 'add' else ' NAME'))
    elif action == 'show':
        who = persona.get(name)
        print(who['name'] + '\n' + who['about'] + ''.join('\n  ' + url for url in who['sites']) + ('\nPages last checked ' + who['checked']) * ('checked' in who))
    elif action == 'add':
        who = persona.add(name)
        print('Added ' + who['name'] + ' with ' + str(len(who['sites'])) + ' pages. Wear it: persona run ' + who['key']
              + '\nWorth sharing? Open a pull request that puts the file in the tool\'s personas folder.')
    elif action == 'remove':
        print('Removed ' + persona.remove(name)['name'] + '.')


def persona_menu(state=None):
    people = persona_list()
    print('\n' + persona.WHAT_IT_IS)
    number = prompts.menu_number(prompts.ask('\nWear which one for 5 minutes? (number, or Enter to go back)'), len(people))
    if number:
        persona_wear(people[number - 1]['key'], show=True)
