"""The command line: every command, its options, and the entry point."""

import argparse
import json
import sys

from . import commands, dashboard, errors, extension, formfill, history, install, mailsetup, manage, mcp_server, menu, moving, person, registry, replies, report, roster, storage, tbridge, tracker, winsys


# Every command: its name, what it does, and what it takes.
COMMANDS = [
    ('setup', 'tell it who you are', [('--details-only', dict(action='store_true', help='do not go over your email settings'))]), ('brokers', 'download the public list of data brokers', []),
    ('details', 'the dashboard: save the details you changed there', []), ('mail-password', 'the dashboard: test and save the password typed there', []),
    ('schedule', 'turn the daily run on or off, or change when it starts and the most new letters each run writes', [('at', dict(help='like 09:00, or 09:00,13:00,18:00 for several times a day; or on, or off')), ('limit', dict(type=int, nargs='?', default=None, help='new letters per run (left out: as it is)'))]),
    ('add', 'add one broker by hand', [('name', {}), ('email', dict(nargs='?', default='')), ('website', dict(nargs='?', default=''))]),
    ('letters', 'write deletion letters as drafts', [('--limit', dict(type=int, default=20)), ('--match', dict(default='', help='only brokers whose name contains this text'))]),
    ('apps', 'companies that are not data brokers but may hold your data: links to their privacy pages', [('text', dict(nargs='?', default=''))]),
    ('find', 'look through the broker list by name', [('text', dict(nargs='?', default=''))]),
    ('list', 'every request on one line, with the broker\'s own number for it', [('text', dict(nargs='?', default='', help='only companies whose name contains this text')), ('--page', dict(type=int, default=1)),
                                                                              ('--hide', dict(action='store_true', help='leave out the companies and their numbers, to share the list')),
                                                                              ('--theirs', dict(nargs=2, metavar=('REF', 'NUMBER'), help='note the broker\'s own number for a request by hand'))]),
    ('skip', 'never write to brokers whose name contains this text; with a req-... reference, leave out the broker of an unsent first letter, or set aside what waits to go for that request (REF:LABEL for one of several)', [('text', {}), ('--undo', dict(action='store_true', help='stop skipping them'))]),
    ('business', 'companies that sell work contacts: on unless you turn it off', [('switch', dict(nargs='?', default='', choices=['', 'on', 'off']))]),
    ('reask', 'how many days after a broker finished your request it is asked again: ' + str(tracker.AGAIN_DAYS) + ' unless you change it', [('days', dict(type=int, nargs='?', default=None, help='from ' + str(tracker.LEAST_AGAIN) + ' to ' + str(tracker.MOST_AGAIN)))]),
    ('openmail', 'what opens your saved emails: your default mail program, another one, or the built-in reader', [('program', dict(nargs='?', default=''))]),
    ('registered', 'write only to brokers on a government registry: off unless you turn it on', [('switch', dict(nargs='?', default='', choices=['', 'on', 'off']))]),
    ('noid', 'a form demanded your ID: carry the request on without it', [('ref', {}), ('address', dict(nargs='?', default='', help='their address to write to, if the one on record is dead or wrong'))]),
    ('notmine', 'a form is only for residents of somewhere you do not live: carry the request on without it', [('ref', {}), ('address', dict(nargs='?', default='', help='their address to write to, if the one on record is dead or wrong'))]),
    ('opened', 'the dashboard opened the form of this request: the browser button fills it in as that one', [('ref', {})]),
    ('ignore', 'stop pursuing one broker (a req-... reference or its key): no more letters, reminders, answers or forms', [('which', {}), ('--undo', dict(action='store_true', help='unignore it'))]),
    ('stranger', 'a reply from a sender it did not know: theirs, or not', [('key', {}), ('answer', dict(choices=['theirs', 'not']))]),
    ('link', 'a reply the inbox checks missed: count mail from its address as that broker\'s, and read it', [('address', dict(help='the address the reply came from')), ('ref', dict(help='the req-... reference of your request to that broker')), ('--undo', dict(action='store_true', help='take it back'))]),
    ('saved', 'read broker emails you saved as files (from a mailbox the tool cannot read) in the Saved emails folder', []),
    ('again', "write a request's letter again, to a new address if you give one; it goes when you send", [('ref', {}), ('address', dict(nargs='?', default=''))]),
    ('broken', "their form does not work (or, with --blocked, their site blocks you): carry the request on by email", [('ref', {}), ('address', dict(nargs='?', default='', help='their address to write to, if the one on record is dead or wrong')), ('--blocked', dict(action='store_true'))]),
    ('unreachable', 'no address or form of a broker works: nothing waits for it, and its website is looked at again each month', [('ref', {}), ('--undo', dict(action='store_true', help='put the request back where it was'))]),
    ('refuses', 'a broker will not delete you, such as one that serves only some states: stop writing to it and waiting for it', [('ref', {}), ('--undo', dict(action='store_true', help='put the request back where it was'))]),
    ('notlisted', 'you searched their site and found nothing about you: close the request', [('ref', {})]),
    ('use', 'choose where one of your details goes: into letters, or into the forms the browser button fills in',
     [('detail', dict(choices=[key for key, _ in person.DETAILS])), ('where', dict(choices=list(person.PLACES_USED))), ('on', dict(choices=['on', 'off']))]),
    ('setstatus', 'say yourself where a request stands, to fix a mistake: nothing is sent', [('ref', {}), ('status', dict(choices=list(manage.STATUSES))), ('--email', dict(default='', help='only for the form of this email address of yours, when each has its own')),
                                                                                             ('--fresh', dict(action='store_true', help='their time to answer starts again now')), ('--keep', dict(action='store_true', help='what waits to go to them still goes'))]),
    ('toform', 'put a broker\'s form back on your list to fill in, whatever its status is', [('ref', {}), ('--email', dict(default='', help='only the form of this email address of yours'))]),
    ('formlink', 'give the right address of a broker\'s form', [('ref', {}), ('url', {})]),
    ('newemail', 'give the right privacy address of a broker, without writing to it now', [('ref', {}), ('address', {})]),
    ('changes', 'what you pressed lately, newest first, and which can still be undone', []),
    ('undo', 'take back one of your recent changes (its number from "changes")', [('which', {})]),
    ('expired', 'their "confirm your email" link expired or does not work: ask them again for a new one', [('ref', {})]),
    ('confirmed', 'you clicked their "confirm your email" link: the request goes back to waiting on them', [('ref', {})]),
    ('pagedeleted', 'their page said your data is deleted, after their form or confirm link: that step is recorded too, and the request closes', [('ref', {})]),
    ('message', 'you read the message in their portal: say what it said', [('ref', {}), ('said', dict(choices=list(tracker.MESSAGE_SAID)))]),
    ('each', 'a broker wants one form for each of your email addresses: its form goes on your list once for each', [('ref', {})]),
    ('redo', 'start a request over: their form goes back on your list, or with no form your letter is written again', [('ref', {})]),
    ('readers', 'your other addresses, which brokers know you by: read their replies too (read only)', [('action', dict(nargs='?', default='list', choices=['list', 'add', 'remove'])),
                                                                                                         ('address', dict(nargs='?', default='')), ('--server', dict(default='', help='the reading (IMAP) server, if it is not found by itself'))]),
    ('mailbox', 'choose how each of your addresses is read and sent from: App Password, or Mozilla Thunderbird Add-on', [('address', dict(nargs='?', default='')), ('how', dict(nargs='?', default='', choices=['', 'app-password', 'thunderbird', 'direct', 'none']))]),
    ('checkform', 'read a broker\'s form and say what it would take from you, before you fill it', [('ref', {}), ('url', dict(nargs='?', default='', help='another page of their form, if the one on record is wrong'))]),
    ('send', 'send the drafts from your own mailbox', [('--limit', dict(type=int, default=20))]),
    ('forms', 'add brokers that take requests only by web form to your forms to fill', [('--limit', dict(type=int, default=10)), ('--match', dict(default='', help='only brokers whose name contains this text'))]),
    ('extension', 'set up the browser button that fills in the broker form you have open', []),
    ('dashboard', 'a page in your browser: where everything stands, and a button for every command', [('--port', dict(type=int, default=0, help='a fixed port; default: any free one')), ('--no-browser', dict(action='store_true', help='print the address instead of opening it'))]),
    ('update-list', '(maintainers) write the bundled brokers.json', [('file', dict(nargs='?', default=str(registry.BUNDLED_LIST))), ('--from', dict(dest='files', action='append', default=[], metavar='KEY=FILE', help='a registry file downloaded by hand, for example or=oregon.csv'))]),
    ('index-lists', '(maintainers) write index.json for the broker lists after editing one', []),
    ('tbhost', 'started by Thunderbird: talks to the Anti Data Broker add-on', []),
    ('tbtest', 'send a test letter to yourself through Thunderbird, or see how it went', []),
    ('thunderbird-here', 'connect Thunderbird to this copy of the program, when another copy has it', []),
    ('sent', 'record that you sent drafts yourself', [('refs', dict(nargs='+', help='references, or "all"; REF:LABEL when several emails wait for one request'))]),
    ('reply', 'read a broker reply and get your answer', [('ref', dict(nargs='?', help='the req-... reference; leave out if the reply contains it')), ('file', dict(nargs='?', help='file with the reply text; otherwise paste it'))]),
    ('chase', 'reminders and complaint routes', []), ('share', 'print what you taught it, with nothing about you in it, to post as an issue', []),
    ('teach', 'it misread a reply: tell it what a few words meant, and it reads the next one itself', [('kind', {}), ('phrase', {})]),
    ('auto', 'the whole routine in one command; put it on a schedule', [('--limit', dict(type=int, default=20, help='how many new letters each run (default 20)')), ('--send', dict(action='store_true', help='also send, using the app password in FDB_SMTP_PASS')), ('--inbox', dict(action='store_true', help='also read replies from your mailbox, with the same app password'))]),
    ('inbox', 'read the brokers\' replies straight from your own mailbox; it only looks', []),
    ('update', 'bring the lists up to date, and install a newer version from GitHub if there is one; "check" only looks for a newer version; "on" or "off" sets Auto update, "lists-on" or "lists-off" the same for the broker lists', [('switch', dict(nargs='?', default='', choices=['', 'check', 'on', 'off', 'lists-on', 'lists-off']))]),
    ('password', 'is a password of yours in a known leak? only 5 characters of its fingerprint leave your computer', []),
    ('bring-over', 'copy the records of an earlier version into this folder', [('--from', dict(dest='old', default='', help='the earlier data folder (default: ~/.fuck_data_brokers)'))]),
    ('install', 'the guided setup (on Windows, Setup.cmd runs it)', [('--limit', dict(type=int, default=None, help='new letters per run (default 40)')), ('--at', dict(default=None, help='time of the daily run (default 09:00)')), ('--remove', dict(action='store_true', help='stop the daily run, remove the shortcut, forget the app password')),
                                                       ('--uninstall', dict(action='store_true', help='as --remove, asking first, and offering to delete your records'))]),
    ('daily', 'the scheduled run, with the saved app password, written to the log', [('--limit', dict(type=int, default=40))]),
    ('status', 'where things stand', []), ('more', 'free official steps beyond brokers, for where you live', []), ('mcp', 'run as an MCP server for your AI', []),
]

# Still there and still working, but left out of --help: tools for maintainers and power users, not for family setups.
HIDDEN = {'tbhost', 'thunderbird-here', 'tbtest', 'mcp', 'update-list', 'index-lists', 'share', 'teach', 'password', 'bring-over', 'install', 'daily', 'readers', 'opened', 'stranger', 'details', 'mail-password'}


def main(argv=None):
    quiet_window()
    try:
        return run_cli(argv)
    except errors.QuitRequested:
        return 0


def quiet_window():
    """Run with no window (pythonw: the shortcut and the daily task), there is nowhere to print: what would be
    printed goes to logs/background.log instead of stopping the program."""
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(storage.log_file('background.log'), 'a', encoding='utf-8', errors='replace', buffering=1)


def run_cli(argv=None):
    parser = argparse.ArgumentParser(prog='anti_data_broker', description='Anti Data Broker: make data brokers delete you. Run with no command for the menu.')
    parser.add_argument('--version', action='version', version=commands.version_line())
    sub = parser.add_subparsers(dest='command', metavar='{' + ','.join(name for name, _, _ in COMMANDS if name not in HIDDEN) + '}')
    for name, text, takes in COMMANDS:
        command = sub.add_parser(name) if name in HIDDEN else sub.add_parser(name, help=text)
        for flag, options in takes:
            command.add_argument(flag, **options)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # a console that cannot print a broker's fancy apostrophe must not crash the tool
        try:
            stream.reconfigure(errors='replace')
        except (AttributeError, ValueError):
            pass
    if args.command == 'index-lists':
        return commands.do_index_lists()
    if not args.command:
        saved_password_here(storage.load())
    if args.command in (None, 'mcp', 'update-list'):
        return menu.menu() if not args.command else mcp_server.mcp_serve() if args.command == 'mcp' else commands.do_update_list(args)
    if args.command == 'dashboard':  # its buttons run commands of their own, and each takes the lock for itself
        winsys.with_saved_password()  # for its send and inbox buttons
        return commands.attempt(lambda: dashboard.serve(args.port, not args.no_browser))
    if args.command == 'install':  # runs setup and the rest itself, each taking the lock as it needs
        if args.uninstall:
            return install.remove(ask_first=True)
        return install.remove() if args.remove else install.install(args.limit, args.at)
    if args.command == 'tbhost':  # Thunderbird started it: it takes the lock for each message, and prints nothing
        return tbridge.serve()
    if args.command == 'daily':
        return install.daily(args.limit)
    if args.command == 'bring-over':  # moves a whole state in: loading and saving one here would write over it
        return commands.attempt(lambda: print(moving.bring_over(args.old or None)))
    if args.command == 'mailbox':  # takes the lock only to write: you may be a while making an app password
        return commands.attempt(lambda: commands.do_mailbox(None, args.address, args.how))
    if args.command == 'mail-password':  # typed on the dashboard; comes in unseen, as the details do
        return commands.attempt(lambda: mailsetup.save_typed(json.loads(sys.stdin.read() or '{}')))
    if args.command == 'thunderbird-here':  # touches no state
        return commands.attempt(lambda: print(tbridge.connect_here()))
    if args.command == 'schedule':  # touches no state
        return commands.attempt(lambda: commands.do_schedule(args.at, args.limit))
    if args.command == 'details':  # they come in unseen: a command line can be read by other programs
        args.given = json.loads(sys.stdin.read() or '{}')
    if args.command == 'password':  # touches no state
        return commands.attempt(commands.do_password)
    try:
        with storage.one_at_a_time():
            code = run_command(args)
    except errors.Oops as problem:  # another run is at work, or the state file cannot be read
        print(problem)
        return 1
    if args.command == 'setup' and not args.details_only and not code:
        return commands.attempt(mailsetup.follow_up)  # how to reach each new address, with your records let go too
    if args.command == 'details' and not code:
        return commands.attempt(mailsetup.main_to_thunderbird)
    tbridge.follow_up()  # a round asked of Thunderbird: waited for with your records let go, so it can write them
    return code


# Your own clicks on one request: a copy of that broker's records is kept first, so "undo" can put it back.
UNDOABLE = {'sent', 'noid', 'notmine', 'confirmed', 'expired', 'ignore', 'again', 'list', 'broken', 'notlisted', 'refuses', 'unreachable', 'message', 'pagedeleted', 'redo', 'each', 'setstatus', 'toform', 'formlink', 'newemail'}


def clicked_on(args):
    """The references (or broker keys) a click of yours changes, or none."""
    if args.command == 'sent':
        return [] if args.refs == ['all'] else args.refs
    if args.command == 'ignore':
        return [args.which]
    if args.command == 'list':
        return [args.theirs[0]] if args.theirs else []
    return [args.ref] if args.command in UNDOABLE else []


def saved_password_here(state):
    """On Linux these are typed in a terminal and use the saved password; on Windows the dashboard and the daily run take
    it up."""
    if not storage.windows():
        winsys.with_saved_password(state)


def run_command(args):
    state = storage.load()
    if args.command in ('send', 'inbox', 'auto', 'link', 'stranger'):
        saved_password_here(state)
    kept = history.before(state, clicked_on(args)) if args.command in UNDOABLE else {}
    if args.command not in ('brokers', 'auto') and not (args.command == 'update' and not args.switch):  # these bring the list up to date themselves, and say what came new
        roster.keep_current(state)
    run = {
        'setup': lambda: commands.do_setup(state), 'details': lambda: commands.do_details(state, args.given), 'brokers': lambda: commands.do_import(state), 'chase': lambda: commands.do_chase(state), 'status': lambda: report.show(state), 'more': lambda: commands.do_more(state),
        'add': lambda: commands.do_add(state, args.name, args.email, args.website),
        'letters': lambda: commands.do_letters(state, args.limit, args.match), 'apps': lambda: commands.do_apps(args.text), 'find': lambda: commands.do_find(state, args.text), 'list': lambda: commands.do_list(state, args.text, args.page, args.hide, args.theirs), 'skip': lambda: commands.do_skip(state, args.text, args.undo),
        'business': lambda: commands.do_business(state, args.switch), 'registered': lambda: commands.do_registered(state, args.switch), 'reask': lambda: commands.do_reask(state, args.days), 'update': lambda: commands.do_update(state, args.switch), 'openmail': lambda: commands.do_openmail(state, args.program), 'noid': lambda: commands.do_noid(state, args.ref, args.address), 'notmine': lambda: commands.do_notmine(state, args.ref, args.address), 'checkform': lambda: commands.do_checkform(state, args.ref, args.url), 'send': lambda: commands.do_send(state, args.limit), 'forms': lambda: commands.do_forms(state, args.limit, args.match),
        'extension': lambda: print(extension.install(state)),
        'confirmed': lambda: print(tracker.email_confirmed(state, args.ref)),
        'each': lambda: print(tracker.each_email(state, args.ref)),
        'setstatus': lambda: print(manage.set_status(state, args.ref, args.status, args.email, args.fresh, args.keep)),
        'toform': lambda: print(manage.back_to_form(state, args.ref, args.email)),
        'formlink': lambda: print(manage.form_link(state, args.ref, args.url)),
        'newemail': lambda: print(manage.new_email(state, args.ref, args.address)),
        'redo': lambda: print(tracker.ask_again(state, args.ref)),
        'pagedeleted': lambda: print(tracker.page_deleted(state, args.ref)),
        'message': lambda: print(tracker.message_read(state, args.ref, args.said)),
        'expired': lambda: print(tracker.link_expired(state, args.ref)),
        'again': lambda: commands.do_again(state, args.ref, args.address),
        'use': lambda: commands.do_use(state, args.detail, args.where, args.on == 'on'),
        'broken': lambda: commands.do_wall(state, args.ref, 'site_blocked' if args.blocked else 'form_broken', args.address),
        'unreachable': lambda: print(tracker.unreachable(state, args.ref, args.undo)),
        'refuses': lambda: print(tracker.refuses(state, args.ref, args.undo)),
        'notlisted': lambda: print(tracker.not_listed(state, args.ref)),
        'changes': lambda: commands.do_changes(state), 'undo': lambda: print(history.undo(state, args.which)),
        'ignore': lambda: print(roster.ignore_broker(state, args.which, args.undo)),
        'stranger': lambda: commands.do_stranger(state, args.key, args.answer),
        'link': lambda: commands.do_link(state, args.address, args.ref, args.undo),
        'saved': lambda: commands.do_saved(state),
        'tbtest': lambda: print(tbridge.do_test(state)),
        'opened': lambda: print(formfill.form_opened(state, args.ref)),
        'readers': lambda: commands.do_readers(state, args.action, args.address, args.server),
        'sent': lambda: print('Marked as sent: ' + (', '.join(tracker.record_sent(state, args.refs)) or 'nothing')), 'reply': lambda: commands.do_reply(state, args.ref, args.file), 'auto': lambda: commands.do_auto(state, args.limit, args.send, args.inbox), 'inbox': lambda: commands.do_inbox(state),
        'teach': lambda: print('Learned. Rules you taught it: ' + str(replies.teach(state, args.kind, args.phrase)['rules_you_taught']) + '. Run "share" to give them to everyone.'),
        'share': lambda: print('\n'.join(replies.share(state)) or 'Nothing taught yet.'),
    }
    code = commands.attempt(run[args.command])
    if kept:
        history.record(state, ('unignore' if args.undo else 'ignore') if args.command == 'ignore' else 'theirs' if args.command == 'list' else 'retry' if args.command == 'refuses' and args.undo else 'reachable' if args.command == 'unreachable' and args.undo else args.command, kept)
    return (code, storage.save(state))[0]
