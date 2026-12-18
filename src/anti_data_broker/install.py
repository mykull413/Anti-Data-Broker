"""Setup on Windows (Setup.cmd runs this with the Python inside the program folder) and the daily run the task starts.

Setup: check where the folder sits, clear the download mark, bring over an earlier version's records if asked, your
details, the app password (saved encrypted), a mailbox test, Thunderbird and its add-on for the addresses that need
it, the daily task and a desktop shortcut."""

import getpass
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import errors, mailboxes, moving, storage, tbridge, updater, winsys


def ask(question, default=True):
    hint = ' [Y/n] ' if default else ' [y/N] '
    try:
        answer = input(question + hint).strip().lower()
    except EOFError:
        return default
    return default if not answer else answer.startswith('y')


def heading(text):
    print('\n== ' + text + ' ==')


def install(limit=40, at='09:00'):
    """The guided setup. Returns 0 when it finished, 1 when it stopped."""
    from . import cli  # cli imports this module
    top = storage.install_folder() or winsys.launcher().parent
    print('\n  ' + winsys.APP_NAME + '\n  Asks data brokers to delete what they hold about you, and keeps after them until they do.\n'
          '  Everything you type stays on this computer, in ' + str(storage.home()))
    for kind, message in winsys.place_problems(top):
        print('\n' + message)
        if kind == 'stop' or not ask('Set up here anyway?', False):
            return 1
    if not winsys.can_write(top):
        print('\nThis folder cannot be written to, and the program keeps your records in it: ' + str(top) +
              '\nMove the AntiDataBroker folder somewhere like Documents and run Setup.cmd from there.')
        return 1
    winsys.unblock(top)

    if moving.earlier() and not (storage.home() / 'state.json').exists():
        print('\nFound records from an earlier version in ' + str(storage.LEGACY_HOME) + '.')
        if ask('Copy them into this folder and carry on with them?'):
            try:
                print(moving.bring_over())
            except errors.Oops as problem:
                print(str(problem) + '\nRun Setup again when that is sorted out.')
                return 1

    heading('1. Your details')
    print('Best: make a new free Gmail account just for this. It sends the letters and gets the brokers\' replies,\n'
          'so none of it lands in your own inbox. Your real email addresses go under "other email addresses".')
    if cli.main(['setup']) != 0 or not storage.load().get('profile'):
        print('Setup stopped before your details were saved. Run Setup.cmd again.')
        return 1

    main = storage.load()['profile']['email']
    if mailboxes.can_choose(main):
        print('\nThe tool sends your letters from ' + main + ' and reads the replies there. It can do that with an app password\n'
              '(a code you make in your account settings), or through Thunderbird, the free mail app, which signs in with\n'
              'your provider\'s own window and needs no app password. Either way it works the same.')
        through = ask('Use Thunderbird for ' + main + '?', mailboxes.main_via_thunderbird(storage.load()))
        with storage.one_at_a_time():
            current = storage.load()
            mailboxes.set_route(current, main, 'thunderbird' if through else 'direct')
            storage.save(current)
    if mailboxes.main_via_thunderbird(storage.load()):
        heading('2. Your address sends and reads through Thunderbird')
        print(storage.load()['profile']['email'] + ' takes no app password from this tool. Thunderbird signs in to it and our add-on'
              ' sends and reads for the tool; that is step 4.')
    else:
        heading('2. App password for the sending mailbox')
        print('The tool sends from that mailbox with an "app password": a code just for this tool, not your normal password.\n'
              'For Gmail:\n'
              '  1. Sign in to the sending Gmail account in your browser.\n'
              '  2. Turn on 2-Step Verification:  https://myaccount.google.com/signinoptions/twosv\n'
              '  3. Create an app password:       https://myaccount.google.com/apppasswords\n'
              '     Name it ' + winsys.APP_NAME + ' and copy the 16-letter code it shows.\n'
              '  4. Paste it below (right-click pastes). Nothing shows as you type; that is normal.\n'
              'Other providers: Yahoo, AOL and iCloud have app passwords in their security settings too.\n'
              'The code is saved encrypted, so only your Windows account on this PC can read it.')
        if winsys.secret_file().is_file() and not ask('An app password is already saved. Replace it?', False):
            print('Keeping the saved one.')
        else:
            while True:
                typed = ''.join(getpass.getpass('App password: ').split())
                if typed:
                    break
                print('Nothing was pasted. Paste the code, then press Enter.')
            winsys.save_password(typed)
            typed = None
            print('Saved.')

        print('\n-- Test the mailbox (reads only, sends nothing) --')
        os.environ.pop('FDB_SMTP_PASS', None)
        winsys.with_saved_password()
        try:
            if cli.main(['inbox']) != 0:
                print('The mailbox test did not pass. Check the app password and run Setup.cmd again.')
        finally:
            os.environ.pop('FDB_SMTP_PASS', None)

    heading('3. Replies at your other addresses (read only)')
    other_addresses()

    heading('4. Addresses through Thunderbird')
    thunderbird_step()

    heading('5. Daily run')
    print('Every day at ' + at + ' it writes up to ' + str(limit) + ' new letters, sends them, reads replies and chases late brokers.\n'
          'The PC needs to be on, or it runs when it next is. Logs go to ' + str(storage.home() / 'logs'))
    if ask('Set up the daily run?'):
        try:
            name = winsys.make_task(limit, at)
            print('Done. It shows in Task Scheduler as "' + name + '".')
        except errors.Oops as problem:
            print(problem)

    heading('6. Desktop shortcut')
    try:
        link = winsys.make_shortcut()
        print('Added "' + link.stem + '" to your desktop. It opens the dashboard: where everything stands, and a button\n'
              'for everything. It runs in the background with no window; press Stop on the page to close it.')
    except errors.Oops as problem:
        print(problem)

    from . import extension
    try:
        extension.write(storage.load())  # the browser button's folder is ready: the dashboard only has to show how to add it
    except OSError as problem:
        print('Could not write the browser button\'s folder (' + str(problem) + '); the dashboard writes it when asked.')

    heading('All set')
    print('Some brokers only take requests through a form on their website. They show under "Forms to Fill" in the\n'
          'dashboard. Its "Show the setup steps" adds the browser button, which fills those forms in with one click.\n'
          'If you move this folder later, run Setup.cmd again from its new place.\n'
          'To stop the daily run and forget the app password: Setup.cmd remove')
    if ask('Open the dashboard now?'):
        subprocess.Popen(winsys.program('dashboard', windowless=True), cwd=str(winsys.launcher().parent), creationflags=winsys.NO_WINDOW)
    return 0


THUNDERBIRD_WAIT = 300
READ_FOR = 15  # seconds the Thunderbird steps stay on screen at least, before Setup moves on


def pause(seconds):
    if seconds > 0:
        time.sleep(seconds)


def thunderbird_step(read_line=input, wait=THUNDERBIRD_WAIT):
    """For the addresses the tool cannot sign in to itself: Thunderbird, our add-on, and a check that they talk."""
    state = storage.load()
    wanted = mailboxes.via_thunderbird(state)
    if not wanted:
        print('Every address of yours is read directly: Thunderbird is not needed.')
        return True
    print('These go through Thunderbird: ' + ', '.join(wanted) + '.\n' + mailboxes.THUNDERBIRD_HELP + '\n'
          'The add-on reads their Inbox and Junk folders' + (' and sends your letters from ' + state['profile']['email'] if mailboxes.main_via_thunderbird(state) else '') +
          '.\nIt never moves, deletes or marks your mail, and talks only to this tool, on this computer.')
    while not tbridge.thunderbird_exe():
        answer = read_line('\nThunderbird is not installed. Install it free from https://www.thunderbird.net, then press Enter (or type skip): ').strip().lower()
        if answer == 'skip':
            print('Skipped. Run Setup.cmd again when Thunderbird is installed.')
            return False
    try:
        tbridge.register()
    except OSError as problem:
        print('Could not tell Thunderbird where this program is (' + str(problem)[:120] + ').')
        return False
    xpi = tbridge.build_xpi()
    from . import extension
    copied = extension.to_clipboard(str(xpi))
    print('\n  1. Open Thunderbird. Add each address above if it is not there yet: menu (three lines), Account Settings,\n'
          '     Account Actions, Add Mail Account. Sign in in the window your provider shows.\n'
          '  2. Install the add-on: menu, Add-ons and Themes, the gear button, Install Add-on From File, and choose\n'
          '     ' + str(xpi) + ('\n     (that path is copied: paste it in the file box)' if copied else '') + '\n'
          '     Thunderbird asks to let it read your mail, send mail and talk to this program: Add.\n'
          '  3. Thunderbird must be running for Anti Data Broker to read and write your emails. It is best to leave it\n'
          '     running in the background for the daily routine task.\n'
          '\nWaiting for the add-on to connect (up to ' + str(wait // 60) + ' minutes)...')
    started, until, asked, told = time.time(), time.time() + wait, 0, None
    while time.time() < until:
        if time.time() - asked >= 20:  # an add-on already running tells its accounts again; a new one does at start
            with storage.one_at_a_time():
                current = storage.load()
                tbridge.ask_hello(current)
                storage.save(current)
            asked = time.time()
        info = storage.load().get('thunderbird') or {}
        if info.get('seen_at', 0) >= started - 1:
            missing = [a for a in wanted if a not in (info.get('accounts') or [])]
            if not missing:
                pause(READ_FOR - (time.time() - started))  # time to read the steps above
                print('The add-on is connected: ' + ', '.join(wanted) + '.')
                return True
            if missing != told:  # said once, under the steps: this keeps checking, and an added account counts
                print('\nThe add-on is connected, but Thunderbird has no account for ' + ', '.join(missing) + '.\n'
                      'Add it in Thunderbird (step 1). No restart needed: this notices within a minute.')
                told = missing
        pause(3)
    print('The add-on has not said hello yet. When it is installed and Thunderbird is open, the dashboard shows it as connected.')
    return False


def other_addresses(read_line=input, read_secret=None):
    """Offer to read each of your other addresses: brokers write there, above all to confirm your email after a form.
    Read only: nothing is ever sent from them."""
    read_secret = read_secret or getpass.getpass
    state = storage.load()
    others = mailboxes.other_addresses(state.get('profile') or {})
    if not others:
        print('You gave no other addresses, so there is nothing more to read.')
        return
    print('Brokers know you by your other addresses, and forms give them one, so they often write there: "please confirm\n'
          'your email", "your data is deleted". The tool can read those mailboxes too, to keep the dashboard up to date.\n'
          'It only looks: nothing is sent from them, and nothing in them is moved, deleted or marked as read.\n'
          'Each needs an app password of its own, made in that account\'s security settings.')
    for address in others:
        print('')
        if mailboxes.route(state, address) == 'thunderbird':
            if mailboxes.known(mailboxes.domain_of(address)) == mailboxes.MICROSOFT or not ask(address + ' is read through Thunderbird (the next step). Do you have an app password for it instead?', False):
                print(address + ': through Thunderbird.')
                continue
            with storage.one_at_a_time():
                current = storage.load()
                mailboxes.set_route(current, address, 'direct')
                storage.save(current)
        if mailboxes.route(state, address) == 'none':
            print(mailboxes.known(mailboxes.domain_of(address)) + ' Skipped.')
            continue
        if address in mailboxes.readers(state) and mailboxes.password(address):
            if not ask(address + ' is read already. Give it a new app password?', False):
                continue
        elif not ask('Read replies sent to ' + address + '?'):
            continue
        found = mailboxes.find_server(address)
        if found is None and ask('Its provider is not one I know. Ask Thunderbird\'s public list of providers? Only "'
                                 + mailboxes.domain_of(address) + '" is sent, not your address.', False):
            found = mailboxes.find_server(address, online=True)
        if isinstance(found, str):
            print(found + ' Skipped.')
            continue
        if found:
            host, how = found
        else:
            guess = 'imap.' + mailboxes.domain_of(address)
            host = read_line('Its reading (IMAP) server, from your provider\'s help pages [' + guess + ']: ').strip() or guess
            how = 'Look in that account\'s security settings for an "app password"; some providers take your normal password.'
        print('Reading server: ' + host + '\n' + how + '\nPaste the app password below (right-click pastes). Nothing shows as you type.')
        for attempt in range(3):
            typed = ''.join(read_secret('App password for ' + address + ': ').split())
            if not typed:
                print('Nothing was pasted. Skipped.')
                break
            try:
                mailboxes.test_login(host, address, typed)
            except errors.Oops as problem:
                print(problem)
                if attempt < 2 and ask('Try again?'):
                    continue
                if ask('Read it through Thunderbird instead?'):
                    with storage.one_at_a_time():
                        current = storage.load()
                        mailboxes.set_route(current, address, 'thunderbird')
                        storage.save(current)
                break
            with storage.one_at_a_time():
                current = storage.load()
                mailboxes.add(current, address, host)
                storage.save(current)
            mailboxes.save_password(address, typed)
            print('Signed in, read only. Saved encrypted, for your Windows account only.')
            break
        typed = None


def remove(ask_first=False):
    """Undo the setup of this copy: the daily run, the shortcut, the saved passwords, Thunderbird's link to it, and a
    dashboard still running. Another copy on the same PC keeps its own. The records stay, unless you ask to delete
    them too (Uninstall.cmd asks)."""
    from . import dashboard  # it imports a good deal: only now
    top, data = storage.install_folder() or winsys.launcher().parent, storage.home()
    if ask_first:
        print('\n  Uninstall ' + winsys.APP_NAME + ' from ' + str(top) + '\n')
        if not ask('Stop the daily run and remove the shortcut and saved passwords of this copy?', False):
            print('Nothing was changed.')
            return 1
    if dashboard.stop_running():
        print('Stopped the dashboard.')
    removed = winsys.remove_tasks()
    print('Removed the task "' + '", "'.join(removed) + '".' if removed else 'No daily task to remove.')
    print('Removed the desktop shortcut.' if winsys.remove_shortcut() else 'No desktop shortcut to remove.')
    if winsys.secret_file().is_file():
        winsys.secret_file().unlink()
        print('Deleted the saved app password. Also revoke it in your email account\'s security settings.')
    else:
        print('No saved app password.')
    if tbridge.unregister():
        print('Thunderbird no longer starts this program. Remove the Anti Data Broker add-on in Thunderbird\'s Add-ons and Themes too.')
    readers = mailboxes.forget_all()
    if readers:
        print('Deleted the ' + str(readers) + ' saved password(s) for reading your other addresses. Revoke those in their account settings too.')
    if (data / 'browser-extension').is_dir():
        print('Remove the "Anti Data Broker form filler" button from your browser too: its extensions page, then Remove.')
    if ask_first and data.is_dir():
        print('\nYour details, requests, letters and the brokers\' replies are in ' + str(data) + '.')
        if ask('Delete them too? This cannot be undone.', False):
            print(delete_data(data))
            print('\nTo remove the program too, close this window and delete the folder ' + str(top) + '.')
            return 0
    print('Your details, requests, letters and replies are still in ' + str(data) + '. Delete the folder to remove them too.')
    if ask_first:
        print('To remove the program too, close this window and delete the folder ' + str(top) + '.')
    return 0


def delete_data(data):
    """Delete the data folder. A file Windows holds open (Thunderbird's helper writing, say) is left and named."""
    left = []
    note = lambda function, path, problem: left.append(path)
    if sys.version_info >= (3, 12):
        shutil.rmtree(data, onexc=note)
    else:
        shutil.rmtree(data, onerror=note)
    if not left:
        return 'Deleted ' + str(data) + '.'
    return ('Deleted all but ' + str(len(left)) + ' file(s) in use (close Thunderbird and the dashboard, then delete ' + str(data) +
            ' yourself), for example ' + str(left[0]) + '.')


LOG_DAYS = 60


def look_for_update():
    """After the daily run: with Auto update on, install a newer version; off, only look, so Status can say one is out."""
    if not updater.repo():
        return ''
    try:
        with storage.one_at_a_time():
            state = storage.load()
            if updater.is_on(state):
                said = updater.install(state)
            else:
                found = updater.check(state)
                said = (state.get('update') or {}).get('problem') or ('Anti Data Broker ' + found['version'] + ' is out. Auto update is off: '
                                                                       'press Check for updates in the dashboard.' if found else 'Up to date.')
            storage.save(state)
        return 'Update: ' + said
    except Exception as problem:  # the run itself is done: an update that fails waits for the next one
        return 'Update: ' + (str(problem) or type(problem).__name__)[:200]


def daily(limit=40):
    """One scheduled run, with no window: refresh, write, send, read replies, chase, all written to logs/auto-DATE.log."""
    logs = storage.home() / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / ('auto-' + time.strftime('%Y-%m-%d') + '.log')
    words = ['auto', '--limit', str(int(limit)), '--send', '--inbox']

    def write(line):
        with open(log, 'a', encoding='utf-8') as out:
            out.write(line.rstrip('\n') + '\n')
        if sys.stdout:
            print(line.rstrip('\n'))

    winsys.with_saved_password()
    if not os.environ.get('FDB_SMTP_PASS') and not mailboxes.main_via_thunderbird(storage.load()):
        write(time.strftime('%Y-%m-%dT%H:%M:%S') + '  No saved app password: run Setup.cmd first. Running without sending.')
        words = words[:3]
    write('==== ' + time.strftime('%Y-%m-%dT%H:%M:%S') + '  ' + ' '.join(words))
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
    try:
        with subprocess.Popen(winsys.program(*words, windowless=True), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                              env=env, encoding='utf-8', errors='replace', cwd=str(winsys.launcher().parent),
                              creationflags=winsys.NO_WINDOW if os.name == 'nt' else 0) as run:
            for line in run.stdout:
                write(line)
        code = run.returncode
    finally:
        os.environ.pop('FDB_SMTP_PASS', None)
    write('==== exit code ' + str(code))
    said = look_for_update()
    if said:
        write(time.strftime('%Y-%m-%dT%H:%M:%S') + '  ' + said)
    if mailboxes.via_thunderbird(storage.load()):  # it reads your mail and sends the letters asked for above
        note = tbridge.start_minimised()
        if note:
            write(note)
    cutoff = time.time() - LOG_DAYS * 86400
    for old in logs.glob('auto-*.log'):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            pass
    return code
