"""Setup on Windows (Setup.cmd runs this with the Python inside the program folder) and the daily run the task starts.

Setup: check where the folder sits, clear the download mark, bring over an earlier version's records if asked, your
details, the app password (saved encrypted), a mailbox test, the daily task and a desktop shortcut."""

import getpass
import os
import subprocess
import sys
import time
from pathlib import Path

from . import errors, mailboxes, moving, storage, winsys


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

    heading('2. App password for the sending mailbox')
    print('The tool sends from that mailbox with an "app password": a code just for this tool, not your normal password.\n'
          'For Gmail:\n'
          '  1. Sign in to the sending Gmail account in your browser.\n'
          '  2. Turn on 2-Step Verification:  https://myaccount.google.com/signinoptions/twosv\n'
          '  3. Create an app password:       https://myaccount.google.com/apppasswords\n'
          '     Name it ' + winsys.APP_NAME + ' and copy the 16-letter code it shows.\n'
          '  4. Paste it below (right-click pastes). Nothing shows as you type; that is normal.\n'
          'Other providers: Outlook, Yahoo and iCloud have app passwords in their security settings too.\n'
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

    heading('3. Test the mailbox (reads only, sends nothing)')
    os.environ.pop('FDB_SMTP_PASS', None)
    winsys.with_saved_password()
    try:
        if cli.main(['inbox']) != 0:
            print('The mailbox test did not pass. Check the app password and run Setup.cmd again.')
    finally:
        os.environ.pop('FDB_SMTP_PASS', None)

    heading('4. Replies at your other addresses (read only)')
    other_addresses()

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

    heading('All set')
    print('Some brokers only take requests through a form on their website. They show under "Forms to fill" in the\n'
          'dashboard, and its "Set up the browser button" fills those forms in for you with one click.\n'
          'If you move this folder later, run Setup.cmd again from its new place.\n'
          'To stop the daily run and forget the app password: Setup.cmd remove')
    if ask('Open the dashboard now?'):
        subprocess.Popen(winsys.program('dashboard', windowless=True), cwd=str(winsys.launcher().parent), creationflags=winsys.NO_WINDOW)
    return 0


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
                break
            with storage.one_at_a_time():
                current = storage.load()
                mailboxes.add(current, address, host)
                storage.save(current)
            mailboxes.save_password(address, typed)
            print('Signed in, read only. Saved encrypted, for your Windows account only.')
            break
        typed = None


def remove():
    """Stop the daily run, take away the shortcut and forget the app password. The records stay."""
    removed = winsys.remove_tasks()
    print('Removed the task "' + '", "'.join(removed) + '".' if removed else 'No daily task to remove.')
    print('Removed the desktop shortcut.' if winsys.remove_shortcut() else 'No desktop shortcut to remove.')
    if winsys.secret_file().is_file():
        winsys.secret_file().unlink()
        print('Deleted the saved app password. Also revoke it in your email account\'s security settings.')
    else:
        print('No saved app password.')
    readers = mailboxes.forget_all()
    if readers:
        print('Deleted the ' + str(readers) + ' saved password(s) for reading your other addresses. Revoke those in their account settings too.')
    print('Your requests and letters are still in ' + str(storage.home()) + '. Delete the folder to remove them too.')
    return 0


LOG_DAYS = 60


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
    if not os.environ.get('FDB_SMTP_PASS'):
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
    cutoff = time.time() - LOG_DAYS * 86400
    for old in logs.glob('auto-*.log'):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            pass
    return code
