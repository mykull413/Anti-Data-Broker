"""Setup (on Windows, Setup.cmd runs this with the Python inside the program folder) and the daily run the task starts.

Setup: check where the folder sits, clear the download mark, bring over an earlier version's records if asked, your
details, how each address is reached (an app password, tested and saved encrypted, or Thunderbird and its add-on),
the daily task and a desktop shortcut. On Linux the same, without Thunderbird and the shortcut: install_on_linux."""

import os
import shutil
import subprocess
import sys
import time

from . import cron, errors, mailboxes, mailsetup, moving, storage, tbmail, tbridge, updater, winsys


def ask(question, default=True):
    hint = ' [Y/n] ' if default else ' [y/N] '
    try:
        answer = input(question + hint).strip().lower()
    except EOFError:
        return default
    return default if not answer else answer.startswith('y')


def heading(text):
    print('\n== ' + text + ' ==')


def policy_notice():
    """Shown before Setup asks for anything."""
    where = 'https://github.com/' + updater.repo() + '/blob/main/policy.md' if updater.repo() else 'policy.md, in the project'
    return ('  By using this software, you accept its use and privacy policy. You use it at your own risk, with no warranty.\n'
            '  Read it here: ' + where)


def install(limit=None, at=None):
    """The guided setup. Returns 0 when it finished, 1 when it stopped. A daily run already there keeps the times and the
    number of letters you gave it, unless `limit` or `at` say otherwise."""
    if not storage.windows():
        return install_on_linux(limit, at)
    top = storage.install_folder() or winsys.launcher().parent
    print('\n  ' + winsys.APP_NAME + '\n  Asks data brokers to delete what they hold about you, and keeps after them until they do.\n'
          '  Everything you type stays on this computer, in ' + str(storage.home()) + '\n\n' + policy_notice())
    for kind, message in winsys.place_problems(top):
        print('\n' + message)
        if kind == 'stop' or not ask('Set up here anyway?', False):
            return 1
    if not winsys.can_write(top):
        print('\nThis folder cannot be written to, and the program keeps your records in it: ' + str(top) +
              '\nMove the AntiDataBroker folder somewhere like Documents and run Setup.cmd from there.')
        return 1
    winsys.unblock(top)
    if not bring_earlier() or not your_details('Setup.cmd'):
        return 1

    main = storage.load()['profile']['email']
    heading('2. How the program reads and sends your mail')
    print('Your letters go out from ' + main + ', and brokers reply there. Any email address works, in one of two ways:\n'
          '  App Password: a code you make in your account\'s security settings. The program signs in by itself.\n'
          '  Mozilla Thunderbird Add-on: Thunderbird, a free mail app, signs in with your provider\'s own window, and our\n'
          '  add-on for it reads and sends for this program. No app password needed.\n'
          'The one marked (default) is our suggestion for that address. You can pick either.')
    done = mailsetup.set_up(None, main)
    if done == 'thunderbird':
        print(main + ' sends and reads through Thunderbird. Setting that up is step 4.')
    elif not done:
        print('To change it later, run Setup.cmd again, or use "Your info and Settings" on the dashboard.')

    heading('3. Replies at your other addresses (read only)')
    other_addresses()

    heading('4. Addresses through Thunderbird')
    thunderbird_step()

    heading('5. Daily run')
    had = winsys.daily_run() or {}
    limit, times = limit or had.get('limit', 40), [at] if at else had.get('times', ['09:00'])
    print('Every day at ' + ', '.join(times) + ' it writes up to ' + str(limit) + ' new letters, sends them, reads replies and chases late brokers.\n'
          'The PC needs to be on, or it runs when it next is. Logs go to ' + str(storage.home() / 'logs'))
    if ask('Set up the daily run?'):
        try:
            name = winsys.make_task(limit, times)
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
    print('Some brokers only take requests through a form on their website. They show under "Forms" in the\n'
          'dashboard. Its "Show the setup steps" adds the browser button, which fills those forms in with one click.\n'
          'If you move this folder later, run Setup.cmd again from its new place.\n'
          'To stop the daily run and forget the app password: Setup.cmd remove')
    if ask('Open the dashboard now?'):
        subprocess.Popen(winsys.program('dashboard', windowless=True), cwd=str(winsys.launcher().parent), creationflags=winsys.NO_WINDOW)
    return 0


def bring_earlier():
    """An earlier version's records, copied in if you say so. False when that went wrong."""
    if moving.earlier() and not (storage.home() / 'state.json').exists():
        print('\nFound records from an earlier version in ' + str(storage.LEGACY_HOME) + '.')
        if ask('Copy them into this folder and carry on with them?'):
            try:
                print(moving.bring_over())
            except errors.Oops as problem:
                print(str(problem) + '\nRun Setup again when that is sorted out.')
                return False
    return True


def your_details(again):
    """The first step. False when you stopped before your details were saved; `again` is what starts setup."""
    from . import cli  # cli imports this module
    heading('1. Your details')
    print('Best: make a new free Gmail account just for this. It sends the letters and gets the brokers\' replies,\n'
          'so none of it lands in your own inbox. Your real email addresses go under "other email addresses".')
    if cli.main(['setup', '--details-only']) != 0 or not storage.load().get('profile'):
        print('Setup stopped before your details were saved. Run ' + again + ' again.')
        return False
    return True


LINUX_SETUP = 'python3 anti_data_broker.py install'


def install_on_linux(limit=None, at=None):
    """The guided setup on Linux: your details, a password for each address, and the daily run in your crontab."""
    top = winsys.launcher().parent
    print('\n  ' + winsys.APP_NAME + '\n  Asks data brokers to delete what they hold about you, and keeps after them until they do.\n'
          '  Everything you type stays on this computer, in ' + str(storage.home()) + '\n\n' + policy_notice())
    if hasattr(os, 'geteuid') and os.geteuid() == 0 and not ask('\nYou are running this as root. It is safer as your normal user. Go on as root anyway?', False):
        return 1
    if not winsys.can_write(top):
        print('\nThis folder cannot be written to, and the program keeps your records in it: ' + str(top) + '\nPut it in your home folder and run setup from there.')
        return 1
    if not bring_earlier() or not your_details(LINUX_SETUP):
        return 1

    main = storage.load()['profile']['email']
    heading('2. The password for your mail')
    print('Your letters go out from ' + main + ', and brokers reply there. The program signs in by itself, with an app\n'
          'password: a code you make in your account\'s security settings.')
    try:
        mailsetup.set_up(None, main)
    except errors.Oops as problem:
        print(problem)

    heading('3. Replies at your other addresses (read only)')
    other_addresses()

    heading('4. Daily run')
    had = winsys.daily_run() or {}
    limit, times = limit or had.get('limit', 40), [at] if at else had.get('times', ['09:00'])
    print('Every day at ' + ', '.join(times) + ' it writes up to ' + str(limit) + ' new letters, sends them, reads replies and chases late brokers.\n'
          'The computer has to be on at that time. cron starts it, and logs go to ' + str(storage.home() / 'logs'))
    if ask('Set up the daily run?', had.get('on', True)):
        try:
            winsys.make_task(limit, times)
            print('Done. To change the time: python3 anti_data_broker.py schedule 18:30   To stop it: python3 anti_data_broker.py schedule off')
            if not cron.running():
                print('But cron is not running on this computer. To start it: sudo systemctl enable --now cron   (crond on Fedora and similar)')
        except errors.Oops as problem:
            print(problem)

    from . import extension
    try:
        extension.write(storage.load())
    except OSError as problem:
        print('Could not write the browser button\'s folder (' + str(problem) + '); the dashboard writes it when asked.')

    heading('All set')
    print('Open the dashboard: python3 anti_data_broker.py dashboard\n'
          'From another computer: see step 3 in linux/README.md.\n'
          'If you move this folder later, run  ' + LINUX_SETUP + '  again from its new place.\n'
          'To stop the daily run and forget the passwords: ' + LINUX_SETUP + ' --remove')
    return 0


THUNDERBIRD_WAIT = 300
READ_FOR = 15  # seconds the Thunderbird steps stay on screen at least, before Setup moves on


def pause(seconds):
    if seconds > 0:
        time.sleep(seconds)


def thunderbird_step(read_line=input, wait=THUNDERBIRD_WAIT):
    """For the addresses that go through it: Thunderbird, our add-on, and a check that they talk."""
    state = storage.load()
    wanted = mailboxes.via_thunderbird(state)
    if not wanted:
        print('None of your addresses uses Thunderbird, so there is nothing to set up here.')
        return True
    main = mailboxes.main_via_thunderbird(state)
    print('These go through Thunderbird: ' + ', '.join(wanted) + '.\n' + mailboxes.THUNDERBIRD_HELP + '\n'
          'The add-on reads their Inbox and Junk folders' + (' and sends your letters from ' + state['profile']['email'] if main else '') +
          '.\nIt never moves, deletes or marks your mail, and talks only to this tool, on this computer.')
    while not tbridge.thunderbird_exe():
        answer = read_line('\nThunderbird is not installed. Install it free from https://www.thunderbird.net, then press Enter (or type skip): ').strip().lower()
        if answer == 'skip':
            print('Skipped. Run Setup.cmd again when Thunderbird is installed.')
            return False
    if not mailsetup.may_connect():
        return False
    try:
        tbridge.register()
    except OSError as problem:
        print('Could not tell Thunderbird where this program is (' + str(problem)[:120] + ').')
        return False
    xpi = tbridge.build_xpi()
    from . import extension
    copied = extension.to_clipboard(str(xpi))
    print('\n  1. Open Thunderbird (version 153 or later). Add each address above if it is not there yet: menu (three lines), Account Settings,\n'
          '     Account Actions, Add Mail Account. Sign in in the window your provider shows.\n' + tbridge.JUNK_STEP +
          '  2. Install the add-on: menu, Add-ons and Themes, the gear button, Install Add-on From File, and choose\n'
          '     ' + str(xpi) + ('\n     (that path is copied: paste it in the file box)' if copied else '') + '\n'
          '     Thunderbird asks to let it read your mail and talk to this program: Add.\n'
          + ('     Then a page opens in Thunderbird: press Allow sending, so that your letters can go out.\n' if main else '') +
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
            tbmail.poke()
            asked = time.time()
        info = storage.load().get('thunderbird') or {}
        if info.get('seen_at', 0) >= started - 1:
            missing = [a for a in wanted if a not in (info.get('accounts') or [])]
            may_not = main and not missing and info.get('can_send') is False
            if not missing and not may_not:
                pause(READ_FOR - (time.time() - started))  # time to read the steps above
                print('The add-on is connected: ' + ', '.join(wanted) + '.')
                return True
            if may_not and told != 'send':
                print('\nThe add-on is connected. ' + tbridge.MAY_NOT_SEND)
                told = 'send'
            if missing and missing != told:  # said once, under the steps: this keeps checking, and an added account counts
                print('\nThe add-on is connected, but Thunderbird has no account for ' + ', '.join(missing) + '.\n'
                      'Add it in Thunderbird (step 1). No restart needed: this notices within a minute.')
                told = missing
        pause(3)
    print('The add-on has not said hello yet. When it is installed and Thunderbird is open, the dashboard shows it as connected.')
    return False


def other_addresses():
    """Offer to read each of your other addresses: brokers write there, above all to confirm your email after a form.
    Read only: nothing is ever sent from them."""
    others = mailboxes.other_addresses(storage.load().get('profile') or {})
    if not others:
        print('You gave no other addresses, so there is nothing more to read.')
        return
    print('Brokers know you by your other addresses, and forms give them one, so they often write there: "please confirm\n'
          'your email", "your data is deleted". The tool can read those mailboxes too, to keep the dashboard up to date.\n'
          'It only looks: nothing is sent from them, and nothing in them is moved, deleted or marked as read.')
    for address in others:
        mailsetup.offer(None, address)


def remove(ask_first=False):
    """Undo the setup of this copy: the daily run, the shortcut, the saved passwords, Thunderbird's link to it, and a
    dashboard still running. Another copy on the same PC keeps its own. The records stay, unless you ask to delete
    them too (Uninstall.cmd asks)."""
    from . import dashboard  # it imports a good deal: only now
    top, data = storage.install_folder() or winsys.launcher().parent, storage.home()
    if ask_first:
        print('\n  Uninstall ' + winsys.APP_NAME + ' from ' + str(top) + '\n')
        if not ask('Stop the daily run and remove the ' + ('shortcut and ' if storage.windows() else '') + 'saved passwords of this copy?', False):
            print('Nothing was changed.')
            return 1
    if dashboard.stop_running():
        print('Stopped the dashboard.')
    if storage.windows():
        removed = winsys.remove_tasks()
        print('Removed the task "' + '", "'.join(removed) + '".' if removed else 'No daily task to remove.')
        print('Removed the desktop shortcut.' if winsys.remove_shortcut() else 'No desktop shortcut to remove.')
    else:
        print('Took the daily run out of your crontab.' if cron.remove() else 'No daily run in your crontab.')
    if winsys.secret_file().is_file():
        winsys.secret_file().unlink()
        print('Deleted the saved app password. Also revoke it in your email account\'s security settings.')
    else:
        print('No saved app password.')
    if storage.windows() and tbridge.unregister():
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
            print('\nTo remove the program too, ' + ('close this window and ' if storage.windows() else '') + 'delete the folder ' + str(top) + '.')
            return 0
    print('Your details, requests, letters and replies are still in ' + str(data) + '. Delete the folder to remove them too.')
    if ask_first:
        print('To remove the program too, ' + ('close this window and ' if storage.windows() else '') + 'delete the folder ' + str(top) + '.')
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
    """After the daily run: see updater.after_run."""
    return updater.after_run()


def daily(limit=40):
    """One scheduled run, with no window: refresh, write, send, read replies, chase, all written to logs/auto-DATE.log."""
    log = storage.daily_log()
    words = ['auto', '--limit', str(int(limit)), '--send', '--inbox']

    def write(line):
        with open(log, 'a', encoding='utf-8') as out:
            out.write(line.rstrip('\n') + '\n')
        if sys.stdout:
            print(line.rstrip('\n'))

    winsys.with_saved_password()
    if not os.environ.get('FDB_SMTP_PASS') and not mailboxes.main_via_thunderbird(storage.load()):
        words = words[:3]
    write('==== ' + time.strftime('%Y-%m-%dT%H:%M:%S') + '  ' + ' '.join(words))
    if len(words) == 3:
        if winsys.for_another_address():
            write('The saved app password belongs to the address your letters went out from before, so it is not used.')
        write(('No saved app password: run Setup.cmd first.' if storage.windows() else 'No saved app password: run  python3 anti_data_broker.py mailbox  first.') + ' Running without sending.')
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
    for old in log.parent.glob('auto-*.log'):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            pass
    return code
