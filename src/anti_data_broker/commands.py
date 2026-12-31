"""What each menu item and command does when a person runs it."""

import hashlib
import http.client
import os
import re
import smtplib
import sys
import urllib.request
from pathlib import Path

from . import VERSION, addresses, clock, errors, formcheck, formwatch, history, inbound, keep, laws, mailboxes, mailopen, mailsetup, outbound, pages, person, prompts, records, registry, replies, roster, storage, tbmail, tbridge, tracker, updater, winsys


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
    letters = [label.lower() for key, label in saved if person.uses(profile, key, 'letters') and key not in person.ONLY_WHEN_ASKED]
    kept = [label.lower() for key, label in saved if (key in person.ONLY_WHEN_ASKED or not person.uses(profile, key, 'letters')) and person.uses(profile, key, 'forms')]
    return (('Letters give your name, email' + ''.join(', ' + w for w in letters) + '.') + (' Forms also get your ' + ', '.join(kept) + '.' if kept else ''))


def do_use(state, key, where, on):
    print(person.set_use(state, key, where, on))
    if where == 'letters':
        rewritten = tracker.redraft(state)
        if rewritten:
            print(str(len(rewritten)) + ' letter' + 's' * (len(rewritten) != 1) + ' not sent yet were written again with this choice.')


def do_setup(state):
    before = state.get('profile') or {}
    old = dict(before)
    print('\nWhose details should the brokers remove? Your answers are saved on this computer.')
    print('When you send a request, the broker receives the details in that letter.')
    print('Enter to continue | Ctrl+Q to quit')
    print('Location details are optional: give as much or as little as you like (just your state is fine). Leave a blank to skip it, or type - to clear a saved value.')
    print('A street address, ZIP, phone number and date of birth are left out of your first letters unless you choose, and a street address and phone number always are; the browser button can fill them into forms.')
    fields = [('name', 'Your full legal name'), ('email', 'The email address that sends the letters, from any provider (brokers reply here)'),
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
    mailsetup.NEW[:] = mailboxes.start_new(state, before)
    saved, known = state['profile'], person.lookup_emails(state['profile'])
    print('Saved. No ID, ever. ' + uses_line(state['profile']) + ' Change what goes where in the dashboard, under Your info and Settings.'
          + ('\nEach broker is written from an address of its own at ' + saved['alias_domain'] + ', which it is asked not to add to your records. Letters give brokers '
             + ', '.join(known) + ' to find you by.' if saved.get('alias_domain')
             else '\nLetters give brokers only ' + ', '.join(known) + ' to find you by, and are sent from ' + saved['email'] + ', which they are asked not to add to your records.' if saved.get('reply_only')
             else ('\nLetters will list both email addresses so brokers can find either one.' if len(known) == 2 else '\nLetters will list all ' + str(len(known)) + ' email addresses so brokers can find any of them.') * ('email2' in saved)))
    rewritten = tracker.redraft(state)
    if rewritten:
        print(str(len(rewritten)) + ' letter' + 's' * (len(rewritten) != 1) + ' not sent yet now carry these details.')
    if old['place'] == 'california':
        print('\n' + person.DROP_TIP)


# What the dashboard's Your info and Settings can change, besides the ticks of "use".
EDITABLE = ('name', 'email', 'email2', 'alias_domain', 'street', 'city', 'region', 'postcode', 'country', 'phone', 'birthday', 'ad_id', 'place', 'reply_only')


def do_details(state, given):
    """Save the details changed on the dashboard; the ones not in `given` stay as they are. Setup asks the same in a
    console window."""
    before = dict(state.get('profile') or {})
    new = {**before, **{key: value for key, value in given.items() if key in EDITABLE}}
    text = lambda key: str(new.get(key) or '')
    place = text('place')
    if not given.get('place') and ('country' in given or 'region' in given):  # you moved: the law goes with you, unless you had picked another yourself
        if not place or place == laws.guess_place(before.get('country', ''), before.get('region', '')):
            place = laws.guess_place(text('country'), text('region')) or place
    if not place:
        raise errors.Oops('Choose where you live under "Law for your letters".')
    saved = person.set_profile(state, text('name'), text('email'), text('city'), text('region'), text('country'), place, text('email2'), new.get('reply_only') is True,
                               text('alias_domain'), text('street'), text('postcode'), text('phone'), text('birthday'), text('ad_id'))
    said, main, own = ['Saved.'], mailboxes.main_address(state), mailboxes.own_addresses(state)
    added, had = mailboxes.start_new(state, before), mailboxes.own_addresses({'profile': before})
    if place != before.get('place'):
        said.append('Your letters now use the law for: ' + laws.PLACES[place][0] + '.')
    if main in added:
        if mailboxes.route(state, main) == 'none':  # you had chosen not to read it; now it sends your letters
            mailboxes.set_route(state, main, mailboxes.default_way(main))
        if mailboxes.route(state, main) == 'thunderbird':
            mailsetup.NEW[:] = [main]  # what is left to do in Thunderbird is said once your records are let go
        else:
            said.append('Your letters go out from ' + main + ' once you give it an app password: ' + ('under Your email addresses, press New app password.' if storage.windows() else
                        'run  python3 anti_data_broker.py mailbox ' + main))
        if had and had[0] not in own:
            said.append('Replies to letters already sent still go to ' + had[0] + ', which is not read any more. To have it read, add it to your other email addresses.')
    for address in [a for a in added if a != main and mailboxes.reached(state, a) != 'direct']:
        mailboxes.set_route(state, address, 'none')  # nothing is read before you say how
        said.append(address + (' is not read yet. ' + ('Choose how under Your email addresses.' if storage.windows() else 'To have it read, run  python3 anti_data_broker.py mailbox ' + address)))
    for address in [a for a in had[1:] if a not in own]:
        mailboxes.set_route(state, address, 'none')
        said.append(address + ' is no longer read.')
    rewritten = tracker.redraft(state)
    if rewritten:
        said.append(str(len(rewritten)) + ' letter' + 's' * (len(rewritten) != 1) + ' not sent yet now carry these details.')
    print('\n'.join(said + [uses_line(saved)]))


def do_schedule(at, limit=None):
    """Change the daily run: `at` is its times ("09:00", or "09:00,13:00,18:00"), or on or off, which keeps them. `limit`
    is the most new letters each run writes; None keeps it. Setup makes the task; this only changes it."""
    now, words = winsys.daily_run(), str(at).strip().lower()
    times = sorted({time.strip() for time in words.split(',') if time.strip()}) if words not in ('on', 'off') else None
    if times is not None and not (times and all(re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', time) for time in times)):
        raise errors.Oops('Give the time like 09:00 or 17:30, with a comma between two: 09:00,17:30.')
    if times and len(times) > winsys.MOST_TIMES:
        raise errors.Oops('The daily run can start at most ' + str(winsys.MOST_TIMES) + ' times a day.')
    if limit is not None and not 1 <= int(limit) <= 500:
        raise errors.Oops('The most new letters per run is a number from 1 to 500.')
    if not now:
        raise errors.Oops('There is no daily run to change. Run Setup.cmd to create one.' if storage.windows() else
                          'There is no daily run to change. To have cron start one, run  python3 anti_data_broker.py install')
    times, limit, on = times or now['times'], int(limit or now['limit']), words == 'on' or words != 'off' and now['on']
    winsys.make_task(limit, times, on)
    when = 'every day at ' + ', '.join(times)
    each = 'writes up to ' + str(limit) + ' new letters' + (' each time: up to ' + str(limit * len(times)) + ' a day.' if len(times) > 1 else '.')
    print('The daily run is on. It starts ' + when + ' and ' + each if on else
          'The daily run is off. No letters, reminders or answers go out and no replies are read until you turn it on again, or press Run daily task now. Its times are kept: ' + when + '.')


def do_import(state):
    print('\nLoading brokers from public registries and reviewed sources...')
    result = roster.load_brokers(state)
    if result['pulled'] or updater.repo():
        print(result['pulled'] or 'The lists on GitHub have nothing newer.')
    print('Loaded {in_registry:,} entries from {from}.'.format(**result))
    print('New to your list: {new:,} | With an email address: {with_email:,} | Removed: {dropped:,}'.format(**result))
    print(registry.REGISTRY_CREDIT)


BROKER_REGIONS = {
    'Africa': {'south_africa'},
    'Asia': {'india', 'israel', 'japan', 'philippines', 'singapore', 'south_korea', 'turkey'},  # Türkiye with Israel under Western Asia, as the UN M49 regions place them
    'Europe': {'eu', 'uk', 'switzerland'},
    'North America': set(laws.US_PLACES) | {'quebec', 'canada_other', 'mexico'},
    'Oceania': {'australia', 'new_zealand'},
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
    for broker in state['brokers'].values():
        if broker.get('same_as'):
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


def do_letters(state, limit=20, match=None):
    if person.need_profile(state) and not state['brokers']:  # no list yet (the region menu can be left without one): get it now
        print('\nGetting the list of data brokers first...')
        roster.load_brokers(state)
    if match is None:
        match = prompts.ask('\nWrite to every broker, or only names containing a word? (Enter for every broker)')
    made = tracker.prepare(state, limit, match)
    if not made:
        print('\nNo new letters to write. Everyone ' + ('matching "' + match + '" ' if match else '') + 'has been asked, publishes no email address (see "forms"), or you have no brokers yet (run "brokers").')
        return
    print('\nEach letter includes your name and email address, plus any second email, locality, region and country or territory you supplied.')
    print('\nWrote ' + str(len(made)) + ' letters. Drafts are in ' + str(storage.home() / 'outbox') + '\n')
    for request in made[:5]:
        broker = state['brokers'][request['broker']]
        print('  ' + request['ref'] + '  ' + broker['name'] + '  <' + broker['email'] + '>')
    if len(made) > 5:
        print('  ... and ' + str(len(made) - 5) + ' more.')
    if not pages.HAND_PAGES:
        print('\nSending costs nothing: the next daily run sends them from your own mailbox, or run "send" now. ' + outbound.SMTP_HELP)
        return
    print('\nSending costs nothing. Use the free mailbox you already have. Two ways:')
    print('  1. Open this page and click one button per letter, then run "sent all" (in the menu: "' + pages.MENU_SEND + '", then yes):')
    print('       ' + pages.send_page(state))
    print('  2. Or run "send" and let this tool send them all. ' + outbound.SMTP_HELP + ' ' + outbound.NO_PASSWORD)
    print('\nTip: a separate free address just for this keeps their replies out of your real inbox.')


def do_forms(state, limit=10, match=''):
    tracker.prepare_forms(state, limit, match)
    waiting = [r for r in state['requests'].values() if records.form_waiting(r)]
    if not waiting:
        print('\nNo form-only brokers' + (' matching "' + match + '"' if match else '') + ' waiting. Either you did them all, or run "brokers" first.')
        return
    print('\n' + str(len(waiting)) + ' brokers insist on their own form. Of course they do.')
    if not pages.HAND_PAGES:
        print('They are in the Form Submission Tool: open the dashboard and click the "Forms" box. It opens each form and helps you fill it in.\n'
              'You press submit and you do the CAPTCHA, then press Form Submitted. If a form demands a photo of your ID, close it and use the Something\'s Wrong dropdown.')
        return
    print('Open this page. It has each form and your details ready to paste:\n  ' + pages.forms_page(state))
    print('You press submit and you do the CAPTCHA. Then run "sent" with the references you finished (in the menu: "' + pages.MENU_SEND + '", then yes).')
    print('If a form demands a photo of your ID, close the tab and run "noid" with its reference. The request carries on without it.')


def do_send(state, limit=20):
    person.need_profile(state)
    through = mailboxes.main_via_thunderbird(state)
    if through and not tbmail.direct(state):
        tracker.send_all(state, limit)
        waiting = len(tracker.to_send(state, limit))
        if waiting:
            tbridge.wake_up(state, 'send')  # the command waits for Thunderbird once it lets go of your records
            print(str(waiting) + ' to send through Thunderbird.')
        else:
            print('Nothing is waiting to be sent.')
        return
    if not through and not outbound.smtp_host(person.need_profile(state)):  # a provider it does not know (issue #44): ask, the way it asks for the password
        host = prompts.ask('Sending (SMTP) server for ' + addresses.email_domain(state['profile']['email']) + ', from your provider\'s help pages (Enter if you do not know it)')
        if host:  # never guessed; kept for this run only, so "inbox" in the same session finds it too
            os.environ['FDB_SMTP_HOST'] = host
    if not through:
        outbound.check_sign_in(state['profile'])
    password = None if through or os.environ.get('FDB_SMTP_PASS') or not outbound.smtp_host(state['profile']) else prompts.read_prompt('App password for ' + state['profile']['email'] + ' (not saved): ', secret=True)
    done = tracker.send_all(state, limit, password)
    went, refused = [line for line in done if tracker.REFUSED not in line], [line for line in done if tracker.REFUSED in line]
    print(''.join('Not sent: ' + line.replace(tracker.REFUSED, ' (') + '\n' for line in refused), end='')
    if went or not refused:
        print(('Sent: ' + ', '.join(went) + '\nThe clock is running. They hate that.') if went else 'Nothing is waiting to be sent.')
    if tracker.held(state):
        waiting = sorted({state['brokers'][state['requests'][ref]['broker']]['name'] + ' <' + state['brokers'][state['requests'][ref]['broker']].get('email', '') + '>' for ref in tracker.held(state)})
        print('\nNot sent: ' + ', '.join(waiting) + '. ' + tracker.held_why() + pages.send_page(state, '\n  '))


def send_menu(state):
    """The menu's send step. The free way is the send page's buttons, and the menu had no way to say they were used: a
    letter sent from the page stayed a draft, nothing chased it, and the broker's reply to it was refused (issue #96)."""
    if pages.HAND_PAGES and (records.unsent(state) or any(records.form_waiting(r) for r in state['requests'].values())):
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
            print('\nYour answer is written' + pages.say('. Reply to their email with this text. It is also on your send page:\n  ', ' and goes out with the next send:') + pages.send_page(state) + '\n\n' + answer['body'])
        else:
            print('\nYour answer is written. Reply to their email with this text:\n\n' + answer['body'])


def do_chase(state):
    out = tracker.chase(state)
    if not out['reminders'] and not out['complaints']:
        print('\nNobody to chase today. Come back when they are late. They will be late.')
    print(''.join('\nReminder for ' + item['broker'] + (' placed ' + pages.forms_place() + '.\n' if item.get('form') else ' written.\n') for item in out['reminders']), end='')
    if any(item.get('to') for item in out['reminders']):
        print(pages.say('\nSend the reminders from your send page, or run "send":\n  ', '\nThe reminders go out with the next send. To send them now, run "send".') + pages.send_page(state))
    if pages.HAND_PAGES and any(item.get('form') for item in out['reminders']):
        print('\nSubmit the form reminders from your forms page, then run "sent" with their references:\n  ' + pages.forms_page(state))
    for item in out['complaints']:
        print('\n' + item['broker'] + ' ' + item['why'] + '.\nComplain to ' + item['regulator'] + '. ' + item['how'] + '\nInclude: ' + item['include'])


def do_inbox(state):
    missing = []
    found = inbound.inbox(state, None if mailboxes.main_via_thunderbird(state) or not inbound.imap_host(person.need_profile(state)) or os.environ.get('FDB_SMTP_PASS') else prompts.read_prompt('App password for ' + state['profile']['email'] + ' (not saved): ', secret=True), missing=missing)
    print('\n\n'.join(item['broker'] + ': ' + item['meaning'] for item in found) or 'No new replies.')
    for line in tbmail.problems():
        print('\n' + line)
    if missing:
        print('\n' + inbound.MISSING_FOLDERS + ', '.join(missing))
    if any(item['answer'] and item['answer'].get('to', True) for item in found):
        print(pages.say('\nYour answers are written. Send them from your send page, or run "send":\n  ', '\nYour answers are written and go out with the next send. To send them now, run "send".') + pages.send_page(state))
    for item in formcheck.find_forms_in_policies(state):
        print('\n' + item['broker'] + ': their form link was only their privacy policy or home page. The request form (or privacy policy) it links to is now ' + pages.forms_place() + ':\n  ' + item['form'])
    for line in formwatch.look_ahead(state):
        print('\n' + line)
    tbridge.wake_up(state, 'read')  # addresses read through Thunderbird: the command waits for its round afterwards


def do_more(state):
    print('\n' + ('\n\n'.join(person.more(state)) or 'Nothing checked for where you live yet. The letters are still yours to send.'))


def version_line():
    return 'Anti Data Broker ' + VERSION


def do_update(state, switch=''):
    """Check for updates: bring the lists up to date, then install a newer version of the program if there is one. Or only
    look for one ("check"), or turn Auto update, or Auto update - broker lists, on or off. New versions come from the project's GitHub releases, named in
    data/update.json; a copy with none set says so and keeps the program it has."""
    if switch in ('on', 'off'):
        print(updater.set_auto(state, switch == 'on'))
        return
    if switch in ('lists-on', 'lists-off'):
        print(roster.set_auto_lists(state, switch == 'lists-on'))
        return
    if switch != 'check':
        if attempt(lambda: do_import(state)):  # the lists you have still work, and the program is looked at all the same
            print('The lists were not brought up to date.')
        print()
    if not updater.repo():
        print('This is Anti Data Broker ' + VERSION + '. No update source is set for this copy, so it cannot look for a newer one.\n'
              'A newer copy comes from whoever gave you this one.')
        return
    if switch == 'check':
        found = updater.check(state)
        info = state.get('update') or {}
        print(info.get('problem') or ('Anti Data Broker ' + found['version'] + ' is out (this is ' + VERSION + '). Press Check for updates to install it.'
                                      if found else 'Anti Data Broker ' + VERSION + ' is up to date.'))
        return
    print(updater.install(state))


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


def do_index_lists():
    """After editing a broker list: write its checksum and a new version into index.json, so copies of the program pick it up."""
    from . import brokerlists  # only here: nothing else in this file needs it
    changed, stamp = brokerlists.write_index()
    print(('index.json written: version ' + stamp + '. Commit and push the lists with it.') if changed else 'No list changed: index.json stays at version ' + stamp + '.')
    return 0


def do_apps(text=''):
    """Companies that are not data brokers but may hold your data: their own pages, to open yourself."""
    found = roster.apps(text)
    for company in found:
        print('\n' + company['name'] + '\n' + '\n'.join('  ' + (label + ':').ljust(21) + url for label, url in company['links'] + [['Privacy email', company['email']]] if url))
    print('\n' + 'Companies shown: ' + str(len(found)) + '. They are not data brokers, so nothing is written to them: open their pages yourself.')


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


def do_add(state, name, email, website):
    broker = state['brokers'][roster.add_broker(state, name, email, website)]
    nxt = ('The daily run writes to ' + broker['email'] + '.' if broker['email'] else 'With no email address, the daily run puts its website in your Forms.' if broker['website']
           else 'With no email address or website, nothing can be sent to it.')
    print('Added ' + broker['name'] + '. ' + nxt + ' List updates never change or remove a broker you added. To stop the program dealing with it, use Ignore.')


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


def do_reask(state, days=None):
    """Set how long after a broker finished your request it is asked again. No number given: say where it stands."""
    if days is not None:
        tracker.set_again_days(state, days)
    now = tracker.again_days(state)
    due = sum(1 for closed in tracker.could_ask_again(state) if closed >= now)
    print('A broker that deleted your data, or said it has none, is asked again ' + str(now) + ' days after you last asked, in case it bought your data again: by a new letter, or by its form where it takes no email. '
          + ('Due now: ' + str(due) + '. They go with the next runs, within the most new letters per run; forms go on your Forms list.' if due else 'None is due now.')
          + ('' if days is not None else ' Run "reask" with a number of days to change it.'))


def do_openmail(state, program=''):
    """Choose what opens your saved emails. Nothing given: say what does now and what there is to pick from."""
    if program:
        mailopen.choose(state, program)
    now, there = mailopen.chosen(state), mailopen.choices()
    print('Your saved emails open in: ' + dict(there)[now] + '.')
    if not program:
        print('\nTo change it, run "openmail" with one of these:\n' + '\n'.join('  ' + ident + '  ' + name for ident, name in there))


def do_registered(state, switch=None):
    """Write to every broker, or only to the ones on a government registry. No switch given: say where it stands."""
    done = roster.registered(state, {'on': True, 'off': False}.get(switch))
    print(done['what'] + ('\n\n' + done['warning'] if done.get('warning') and switch != 'off' else '') + '\n\n' + str(done['not_registered']) + ' of the ' + str(done['companies']) + ' companies on your list are on no registry. They are '
          + ('not written to.' if done['registered_only'] else 'written to: the next "letters" or "auto" includes them.')
          + (' Letters to them that had not gone out were thrown away: ' + str(done['letters_thrown_away']) + '. Requests already sent carry on.' if done['letters_thrown_away'] else '')
          + ('' if switch else ' Run "registered on" or "registered off" to change it.'))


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
    """Your answer about a reply from a sender the tool did not know; after "theirs", its saved copy is read at once, or
    the inbox when there is none."""
    said = inbound.answer_stranger(state, key, answer == 'theirs')
    print(said)
    if said.endswith('The next inbox check reads this reply.'):
        read_now(state)


def read_now(state):
    """Read the inbox at once when that needs no question; else the next inbox check does it."""
    if mailboxes.main_via_thunderbird(state) or os.environ.get('FDB_SMTP_PASS') and inbound.imap_host(person.need_profile(state)):
        print()
        do_inbox(state)


def do_link(state, address, ref, undo=False):
    print(inbound.link_sender(state, ref, address, undo))
    if not undo:
        print('Only mail that came after your letter (or after their form was put on your list), in a mailbox this program reads, can be found.')
        read_now(state)


def do_mailbox(state, address='', how=''):
    """How each of your addresses is read (and, for the address of your requests, sent from): with an app password, or
    through the Mozilla Thunderbird add-on. With an address, choose for it. `state` None: see mailsetup."""
    saved = mailsetup.look(state)
    main = str(person.need_profile(saved).get('email', '')).strip().lower()
    if not address:
        for each in mailboxes.own_addresses(saved):
            print(each + (' (your address for requests: sends and reads)' if each == main else ' (read only)') + ': ' + mailboxes.way(saved, each) + (', but none is saved on this computer yet' if mailsetup.missing(saved, each) else '')
                  + ('\n    Choices: ' + ' or '.join(label for _, label in mailboxes.choices(each)) if storage.windows() else ''))
        if not storage.windows():
            return print('\nGive one its app password, or change it: mailbox ADDRESS\nStop reading one: mailbox ADDRESS none')
        print('\nChange one: mailbox ADDRESS\nOr without the question: mailbox ADDRESS app-password   or   mailbox ADDRESS thunderbird')
        return
    address = address.strip().lower()
    if address not in mailboxes.own_addresses(saved):
        raise errors.Oops(address + ' is not one of your addresses. Run "setup" to add it first.')
    if how == 'none':
        if address == main:
            raise errors.Oops(address + ' sends your letters and gets the replies, so it has to be read.')
        mailsetup.change(state, lambda current: mailboxes.set_route(current, address, 'none'))
        return print(address + ' is not read any more. A saved app password for it is kept, in case you change your mind.')
    if mailsetup.set_up(state, address, 'direct' if how == 'app-password' else how) == 'thunderbird':
        mailsetup.thunderbird_steps(state, address)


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
    address, server, own = address.strip().lower(), server.strip().lower(), mailboxes.own_addresses(state)
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address):
        raise errors.Oops('That does not look like an email address.')
    if address == mailboxes.main_address(state):
        raise errors.Oops('That is the mailbox for your requests; it is read already. To change how, run: mailbox ' + address)
    if server and not re.fullmatch(mailboxes.HOST, server):
        raise errors.Oops('That does not look like a mail server name, such as imap.example.com.')
    if mailsetup.set_up(state, address, '' if address in own and not server else 'direct', server) != 'thunderbird':
        return
    if address in own:
        return mailsetup.thunderbird_steps(state, address)
    state['routes'].pop(address)  # the add-on reads only the addresses in your details
    raise errors.Oops('To read ' + address + ' through Thunderbird, add it to your other email addresses first: run "setup".')


def do_again(state, ref, address=''):
    print(tracker.write_again(state, ref, address))
    if pages.HAND_PAGES:
        print('Your send page: ' + pages.send_page(state))


def do_changes(state):
    shown = history.recent(state)
    if not shown:
        return print('Nothing yet. Your clicks on a request (Submitted, Form demands ID, Ignore, Write again and the like) show here, and can be undone.')
    for item in shown:
        print('  ' + item['when'] + '  ' + item['name'] + ': you ' + item['what'] + '.'
              + ('  (undone)' if item['undone'] else '  undo ' + item['id'] if item['can_undo'] else '  (changed since: cannot be undone)'))


def do_noid(state, ref, address=''):
    result = tracker.form_demands_id(state, ref, address)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result.get('answer'):
        print('\nYour answer is written and ' + pages.say('on your send page:\n  ', 'goes out with the next send:') + pages.send_page(state) + '\n\n' + result['answer']['body'])


def do_notmine(state, ref, address=''):
    do_wall(state, ref, 'not_resident', address)


def do_wall(state, ref, kind, address=''):
    result = tracker.form_wall(state, ref, kind, address)
    print('\n' + result['broker'] + ': ' + result['meaning'])
    if result.get('answer'):
        print('\nYour answer is written and ' + pages.say('on your send page:\n  ', 'goes out with the next send:') + pages.send_page(state) + '\n\n' + result['answer']['body'])


def do_checkform(state, ref, url=''):
    found = formcheck.form_check(state, ref, url)
    print('\n' + found['broker'] + ': ' + found['url'] + '\n' + found['meaning'])
    for field in found['fields']:
        if field['required'] != 'no' or field['asks'] not in ('', *formcheck.LETTER_GIVES):
            print('  ' + {'yes': 'required ', 'sometimes': 'sometimes', 'no': 'optional '}[field['required']] + '  ' + field['label'] + ('  (' + field['asks'] + ')' if field['asks'] else ''))


def do_auto(state, limit, send, read):
    done = tracker.routine(state, limit, send, read)
    sending = send and mailboxes.main_via_thunderbird(state) and bool(state.get('tb_send'))
    later = False
    if read or sending:
        asked = tbridge.wake_up(state, 'send' if sending else 'read')
        if asked:  # what Thunderbird reads and sends goes in the same counts, so those are said once it is done
            read_here, later = done.get('replies_read', 0), sending
            said_after = {tracker.THUNDERBIRD_SENDS} if sending else set()
            if read:
                said_after.add(inbound.replies_line(read_here))
            done['notes'] = [note for note in done['notes'] if note not in said_after]
            tbridge.DAILY = {'read': read_here if read else None, 'sent': tbridge.bridge(state).get('sent', 0), 'done': done if sending else None, 'show': show_auto}
    if not later:
        show_auto(done)


def show_auto(done, through=0):
    """What the daily run did. `through` is how many letters Thunderbird sent for it."""
    for label, value, page in [('Brokers new to the list: ', done['new_brokers'], None), ('Letters written:         ', done['letters_written'], None), ('Reminders written:       ', done['reminders_written'], None),
                               ('Sent:                    ', sum('(bounced' not in s and tracker.REFUSED not in s for s in done['sent']) + through, None), ('Waiting for you to send: ', done['waiting_to_send'], 'send_page'), ('Forms waiting for you:   ', done['forms_waiting'], 'forms_page')]:
        print(label + str(value) + ('   ' + done[page] if page and value and done[page] else ''))
    print(''.join('Not sent: ' + line.replace(tracker.REFUSED, ' (') + '\n' for line in done['sent'] if tracker.REFUSED in line), end='')
    if done['complaints_ready']:
        print('Brokers to complain about: ' + str(done['complaints_ready']) + '   run "chase" to see where')
    print('\n'.join(done['notes']), end='\n' if done['notes'] else '')
