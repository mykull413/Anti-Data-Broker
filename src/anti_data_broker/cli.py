"""The command line: every command, its options, and the entry point."""

import argparse
import os
import sys

from . import commands, dashboard, errors, extension, formfill, history, install, mcp_server, menu, moving, person, prompts, registry, replies, roster, storage, tbridge, tracker, winsys


# Every command: its name, what it does, and what it takes.
COMMANDS = [
    ('setup', 'tell it who you are', []), ('brokers', 'download the public list of data brokers', []),
    ('add', 'add one broker by hand', [('name', {}), ('email', {}), ('website', dict(nargs='?', default=''))]),
    ('letters', 'write deletion letters as drafts', [('--limit', dict(type=int, default=20)), ('--match', dict(default='', help='only brokers whose name contains this text')), ('--everything', dict(action='store_true', help='for a platform you name with --match: ask for all of it, your account included'))]),
    ('apps', 'social media, shops and big tech: their pages, and how to write to one', [('text', dict(nargs='?', default=''))]),
    ('find', 'look through the broker list by name', [('text', dict(nargs='?', default=''))]),
    ('list', 'every request on one line, with the broker\'s own number for it', [('text', dict(nargs='?', default='', help='only companies whose name contains this text')), ('--page', dict(type=int, default=1)),
                                                                              ('--hide', dict(action='store_true', help='leave out the companies and their numbers, to share the list')),
                                                                              ('--theirs', dict(nargs=2, metavar=('REF', 'NUMBER'), help='note the broker\'s own number for a request by hand'))]),
    ('skip', 'never write to brokers whose name contains this text; with a req-... reference, leave out the broker of an unsent first letter, or set aside what waits to go for that request (REF:LABEL for one of several)', [('text', {}), ('--undo', dict(action='store_true', help='stop skipping them'))]),
    ('business', 'companies that sell work contacts: off unless you turn it on', [('switch', dict(nargs='?', default='', choices=['', 'on', 'off']))]),
    ('noid', 'a form demanded your ID: carry the request on without it', [('ref', {})]),
    ('notmine', 'a form is only for residents of somewhere you do not live: carry the request on without it', [('ref', {})]),
    ('opened', 'the dashboard opened the form of this request: the browser button fills it in as that one', [('ref', {})]),
    ('ignore', 'stop pursuing one broker (a req-... reference or its key): no more letters, reminders, answers or forms', [('which', {}), ('--undo', dict(action='store_true', help='unignore it'))]),
    ('stranger', 'a reply from a sender it did not know: theirs, or not', [('key', {}), ('answer', dict(choices=['theirs', 'not']))]),
    ('saved', 'read broker emails you saved as files (from a mailbox the tool cannot read) in the Saved emails folder', []),
    ('again', "write a request's letter again, to a new address if you give one; it goes when you send", [('ref', {}), ('address', dict(nargs='?', default=''))]),
    ('broken', "their form does not work (or, with --blocked, their site blocks you): carry the request on by email", [('ref', {}), ('--blocked', dict(action='store_true'))]),
    ('notlisted', 'you searched their site and found nothing about you: close the request', [('ref', {})]),
    ('use', 'choose where one of your details goes: into letters, or into the forms the browser button fills in',
     [('detail', dict(choices=[key for key, _ in person.DETAILS])), ('where', dict(choices=list(person.PLACES_USED))), ('on', dict(choices=['on', 'off']))]),
    ('changes', 'what you pressed lately, newest first, and which can still be undone', []),
    ('undo', 'take back one of your recent changes (its number from "changes")', [('which', {})]),
    ('confirmed', 'you clicked their "confirm your email" link: the request goes back to waiting on them', [('ref', {})]),
    ('readers', 'your other addresses, which brokers know you by: read their replies too (read only)', [('action', dict(nargs='?', default='list', choices=['list', 'add', 'remove'])),
                                                                                                         ('address', dict(nargs='?', default='')), ('--server', dict(default='', help='the reading (IMAP) server, if it is not found by itself'))]),
    ('mailbox', 'how each of your addresses is read and sent from: with an app password, or through Thunderbird', [('address', dict(nargs='?', default='')), ('how', dict(nargs='?', default='', choices=['', 'thunderbird', 'direct']))]),
    ('checkform', 'read a broker\'s form and say what it would take from you, before you fill it', [('ref', {}), ('url', dict(nargs='?', default='', help='another page of their form, if the one on record is wrong'))]),
    ('send', 'send the drafts from your own mailbox', [('--limit', dict(type=int, default=20))]),
    ('forms', 'brokers with no email: their form and your details, ready to paste', [('--limit', dict(type=int, default=10)), ('--match', dict(default='', help='only brokers whose name contains this text'))]),
    ('extension', 'set up the browser button that fills in the broker form you have open', []),
    ('fill', 'open each broker form in a browser and fill in your details; you do the CAPTCHA and press submit', [('--limit', dict(type=int, default=10)), ('--match', dict(default='', help='only brokers whose name contains this text'))]),
    ('dashboard', 'a page in your browser: where everything stands, and a button for every command', [('--port', dict(type=int, default=0, help='a fixed port; default: any free one')), ('--no-browser', dict(action='store_true', help='print the address instead of opening it'))]),
    ('update-list', '(maintainers) write the bundled brokers.json', [('file', dict(nargs='?', default=str(registry.BUNDLED_LIST))), ('--from', dict(dest='files', action='append', default=[], metavar='KEY=FILE', help='a registry file downloaded by hand, for example or=oregon.csv'))]),
    ('tbhost', 'started by Thunderbird: talks to the Anti Data Broker add-on', []),
    ('tbtest', 'send a test letter to yourself through Thunderbird, or see how it went', []),
    ('sent', 'record that you sent drafts yourself', [('refs', dict(nargs='+', help='references, or "all"; REF:LABEL when several emails wait for one request'))]),
    ('reply', 'read a broker reply and get your answer', [('ref', dict(nargs='?', help='the req-... reference; leave out if the reply contains it')), ('file', dict(nargs='?', help='file with the reply text; otherwise paste it'))]),
    ('chase', 'reminders and complaint routes', []), ('share', 'print what you taught it, with nothing about you in it, to post as an issue', []),
    ('teach', 'it misread a reply: tell it what a few words meant, and it reads the next one itself', [('kind', {}), ('phrase', {})]),
    ('auto', 'the whole routine in one command; put it on a schedule', [('--limit', dict(type=int, default=20, help='how many new letters each run (default 20)')), ('--send', dict(action='store_true', help='also send, using the app password in FDB_SMTP_PASS')), ('--inbox', dict(action='store_true', help='also read replies from your mailbox, with the same app password'))]),
    ('inbox', 'read the brokers\' replies straight from your own mailbox; it only looks', []),
    ('persona', 'be someone else for the trackers: a browser here reads a made-up person\'s favourite sites', [('action', dict(nargs='?', default='list', choices=['list', 'show', 'run', 'add', 'remove', 'template', 'status'])), ('name', dict(nargs='?', default='', help='a persona, or for "add" the file to take in')), ('--minutes', dict(type=int, default=5, help='how long a session lasts (default 5)')), ('--show', dict(action='store_true', help='keep the browser window on screen'))]),
    ('update', 'which version this is, and how to get a newer one; it changes nothing itself', []),
    ('password', 'is a password of yours in a known leak? only 5 characters of its fingerprint leave your computer', []),
    ('bring-over', 'copy the records of an earlier version into this folder', [('--from', dict(dest='old', default='', help='the earlier data folder (default: ~/.fuck_data_brokers)'))]),
    ('install', 'Windows: the guided setup Setup.cmd runs', [('--limit', dict(type=int, default=40, help='new letters a day (default 40)')), ('--at', dict(default='09:00', help='time of the daily run (default 09:00)')), ('--remove', dict(action='store_true', help='stop the daily run, remove the shortcut, forget the app password'))]),
    ('daily', 'Windows: the scheduled run, with the saved app password, written to the log', [('--limit', dict(type=int, default=40))]),
    ('status', 'where things stand', []), ('more', 'free official steps beyond brokers, for where you live', []), ('mcp', 'run as an MCP server for your AI', []),
]

# Still there and still working, but left out of --help: tools for maintainers and power users, not for family setups.
HIDDEN = {'tbhost', 'tbtest', 'persona', 'mcp', 'update-list', 'share', 'teach', 'password', 'bring-over', 'install', 'daily', 'readers', 'opened', 'stranger'}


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
        logs = storage.home() / 'logs'
        logs.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(logs / 'background.log', 'a', encoding='utf-8', errors='replace', buffering=1)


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
    if args.command in (None, 'mcp', 'update-list'):
        return menu.menu() if not args.command else mcp_server.mcp_serve() if args.command == 'mcp' else commands.do_update_list(args)
    if args.command == 'dashboard':  # its buttons run commands of their own, and each takes the lock for itself
        if os.name == 'nt':  # its send and inbox buttons use the saved app password
            winsys.with_saved_password()
        return commands.attempt(lambda: dashboard.serve(args.port, not args.no_browser))
    if args.command == 'persona':  # takes the state only to read and to record: a session is minutes of browsing
        return commands.attempt(lambda: commands.do_persona(args.action, args.name, args.minutes, args.show))
    if args.command == 'install':  # runs setup and the rest itself, each taking the lock as it needs
        return install.remove() if args.remove else install.install(args.limit, args.at)
    if args.command == 'tbhost':  # Thunderbird started it: it takes the lock for each message, and prints nothing
        return tbridge.serve()
    if args.command == 'daily':
        return install.daily(args.limit)
    if args.command == 'bring-over':  # moves a whole state in: loading and saving one here would write over it
        return commands.attempt(lambda: print(moving.bring_over(args.old or None)))
    if args.command in ('update', 'password'):  # touch no state
        return commands.attempt(commands.do_update if args.command == 'update' else commands.do_password)
    try:
        with storage.one_at_a_time():
            code = run_command(args)
    except errors.Oops as problem:  # another run is at work, or the state file cannot be read
        print(problem)
        return 1
    tbridge.follow_up()  # a round asked of Thunderbird: waited for with your records let go, so it can write them
    return code


# Your own clicks on one request: a copy of that broker's records is kept first, so "undo" can put it back.
UNDOABLE = {'sent', 'noid', 'notmine', 'confirmed', 'ignore', 'again', 'list', 'broken', 'notlisted'}


def clicked_on(args):
    """The references (or broker keys) a click of yours changes, or none."""
    if args.command == 'sent':
        return [] if args.refs == ['all'] else args.refs
    if args.command == 'ignore':
        return [args.which]
    if args.command == 'list':
        return [args.theirs[0]] if args.theirs else []
    return [args.ref] if args.command in UNDOABLE else []


def run_command(args):
    state = storage.load()
    kept = history.before(state, clicked_on(args)) if args.command in UNDOABLE else {}
    if args.command not in ('brokers', 'auto'):  # these two bring the list up to date themselves, and say what came new
        roster.keep_current(state)
    run = {
        'setup': lambda: commands.do_setup(state), 'brokers': lambda: commands.do_import(state), 'chase': lambda: commands.do_chase(state), 'status': lambda: prompts.show(tracker.status(state)), 'more': lambda: commands.do_more(state),
        'add': lambda: print('Added ' + roster.add_broker(state, args.name, args.email, args.website)),
        'letters': lambda: commands.do_letters(state, args.limit, args.match, args.everything), 'apps': lambda: prompts.show(roster.apps(state, args.text)), 'find': lambda: commands.do_find(state, args.text), 'list': lambda: commands.do_list(state, args.text, args.page, args.hide, args.theirs), 'skip': lambda: commands.do_skip(state, args.text, args.undo),
        'business': lambda: commands.do_business(state, args.switch), 'noid': lambda: commands.do_noid(state, args.ref), 'notmine': lambda: commands.do_notmine(state, args.ref), 'checkform': lambda: commands.do_checkform(state, args.ref, args.url), 'send': lambda: commands.do_send(state, args.limit), 'forms': lambda: commands.do_forms(state, args.limit, args.match),
        'extension': lambda: print(extension.install(state)),
        'confirmed': lambda: print(tracker.email_confirmed(state, args.ref)),
        'again': lambda: commands.do_again(state, args.ref, args.address),
        'use': lambda: commands.do_use(state, args.detail, args.where, args.on == 'on'),
        'broken': lambda: commands.do_wall(state, args.ref, 'site_blocked' if args.blocked else 'form_broken'),
        'notlisted': lambda: print(tracker.not_listed(state, args.ref)),
        'changes': lambda: commands.do_changes(state), 'undo': lambda: print(history.undo(state, args.which)),
        'ignore': lambda: print(roster.ignore_broker(state, args.which, args.undo)),
        'stranger': lambda: commands.do_stranger(state, args.key, args.answer),
        'saved': lambda: commands.do_saved(state),
        'tbtest': lambda: print(tbridge.do_test(state)),
        'opened': lambda: print(formfill.form_opened(state, args.ref)),
        'readers': lambda: commands.do_readers(state, args.action, args.address, args.server),
        'mailbox': lambda: commands.do_mailbox(state, args.address, args.how),
        'fill': lambda: print('\nSubmitted: ' +(', '.join(formfill.fill_forms(state, args.limit, args.match)) or 'nothing')),
        'sent': lambda: print('Marked as sent: ' + (', '.join(tracker.record_sent(state, args.refs)) or 'nothing')), 'reply': lambda: commands.do_reply(state, args.ref, args.file), 'auto': lambda: commands.do_auto(state, args.limit, args.send, args.inbox), 'inbox': lambda: commands.do_inbox(state),
        'teach': lambda: print('Learned. Rules you taught it: ' + str(replies.teach(state, args.kind, args.phrase)['rules_you_taught']) + '. Run "share" to give them to everyone.'),
        'share': lambda: print('\n'.join(replies.share(state)) or 'Nothing taught yet.'),
    }
    code = commands.attempt(run[args.command])
    if kept:
        history.record(state, ('unignore' if args.undo else 'ignore') if args.command == 'ignore' else 'theirs' if args.command == 'list' else args.command, kept)
    return (code, storage.save(state))[0]
