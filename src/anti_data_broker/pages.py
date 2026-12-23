"""The send page and the forms page: plain HTML with copy buttons, no setup needed. Turned off for now: see HAND_PAGES."""

import html
import os
import time
import urllib.parse

from . import formcheck, person, records, storage, templates


# The switch for both pages. Off: neither page is built, the copies built before are deleted, and the messages speak of the
# next send and the dashboard's Form Submission Tool instead. True brings the pages and their messages back; the dashboard's
# buttons for them were taken out of dashboard.PAGE (its open_page, behind them, is still there).
HAND_PAGES = False


def say(with_pages, without):
    """The words for a message that names a page, or the ones to use while the pages are off."""
    return with_pages if HAND_PAGES else without


def send_page(state, lead=''):
    """Build the send page and return its path after `lead`; '' while the pages are off."""
    return lead + write_send_page(state) if HAND_PAGES else ''


def forms_page(state, lead=''):
    return lead + write_forms_page(state) if HAND_PAGES else ''


def forms_place():
    return say('on your forms page', 'in the Form Submission Tool on your dashboard')


def letter_waits():
    """Where a letter or answer just written is, for the end of a message."""
    return say('It is on your send page.', 'It goes out with the next send.')


def delete_pages():
    """Copies built before the pages were turned off: they hold your details and nothing brings them up to date."""
    for name in ('send.html', 'forms.html', 'send.html.tmp', 'forms.html.tmp'):
        try:
            (storage.home() / 'outbox' / name).unlink()
        except OSError:  # not there, or open in another program: the next save tries again
            pass


def refresh_pages(state):
    """A page that was written once is written again whenever what it shows changes, so it never offers a letter
    that already went out, or one with details you have since changed."""
    if not HAND_PAGES:
        delete_pages()
    if state.get('profile'):
        for name, write in (('send.html', write_send_page), ('forms.html', write_forms_page)):
            if (storage.home() / 'outbox' / name).exists():
                try:
                    write(state)
                except OSError:  # a page is a convenience: one that cannot be written now is written at the next save
                    pass
        from . import extension  # here, not at the top: it needs the form helper, which needs storage, which needs this
        try:
            extension.refresh(state)
        except OSError:
            pass


# The copy buttons. Browsers differ: the modern clipboard can be missing or refused, so there is an older method
# behind it, and if both fail the button says so and the letter is right there to select by hand.
COPY_SCRIPT = ('<script>document.addEventListener("click",function(e){var b=e.target,v=b.getAttribute&&b.getAttribute("data-copy");if(v===null||v===undefined)return;'
               'function done(){b.textContent="Copied"}'
               'function old(){var t=document.createElement("textarea");t.value=v;t.setAttribute("readonly","");t.style.position="fixed";t.style.top="0";t.style.opacity="0";'
               'document.body.appendChild(t);t.select();var ok=false;try{ok=document.execCommand("copy")}catch(x){}document.body.removeChild(t);'
               'if(ok)done();else b.textContent="Could not copy. Select the text below."}'
               'if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(v).then(done,old);else old();});</script>')


def gmail_link(to, subject, body):
    return 'https://mail.google.com/mail/?view=cm&fs=1&to=' + urllib.parse.quote(to) + '&su=' + urllib.parse.quote(subject) + '&body=' + urllib.parse.quote(body)


def write_send_page(state):
    """One page with every unsent email: a button that opens it in your mail program, and copy buttons if that fails.
    Free, works with any mailbox, needs no password and no setup."""
    cards, e, items = [], html.escape, records.unsent(state)
    follow_ups = [item['ref'] for item in items if item['label'] != 'request']
    for item in items:
        to, subject, body = item['to'], item['subject'], item['body']
        link, paste = mail_link(to, subject, body)
        # A mail link cannot choose the From address, and the letter says which one it is written from
        sender = person.for_broker(state['profile'], state['brokers'][state['requests'][item['ref']]['broker']])['email']
        own = '' if sender == state['profile']['email'] else '<p><b>From:</b> ' + e(sender) + ' <button data-copy="' + e(sender) + '">Copy from address</button></p>'
        kind = '' if item['label'] == 'request' else ' <small>' + e(records.mail_label(item['label'])) + '</small>'
        # Several emails for one request: REF:LABEL is what sent and skip take for this one.
        name = item['ref'] + (':' + item['label'] if follow_ups.count(item['ref']) > 1 and item['label'] != 'request' else '')
        cards.append('<section><h2>' + e(item['broker']) + ' <small>' + e(name) + '</small>' + kind + '</h2>'
                     + own + '<p><a class="go" href="' + e(link) + '">Open in my mail app</a> '
                     '<a class="go" href="' + e(gmail_link(to, subject, body)) + '" target="_blank" rel="noopener">Open in Gmail</a></p>'
                     + ('<p><strong>This letter is too long for some mail apps to open in one go.</strong> If it opens empty, press Copy letter and paste it in.</p>' if paste else '') +
                     '<p>Or copy and paste: <button data-copy="' + e(to) + '">Copy address</button> <button data-copy="' + e(subject) + '">Copy subject</button> '
                     '<button data-copy="' + e(body) + '">Copy letter</button></p><pre>' + e(body) + '</pre></section>')
    return write_page('send.html', 'Letters to send', 'letters to send', 'Each button opens a ready letter in your own email. Press send, then come back for the next one. '
                      'If "Open in my mail app" does nothing, use the copy buttons and paste the letter into the mail you use in your browser. '
                      'When you are done, run <code>sent all</code> so the clock starts (in the menu: &quot;' + MENU_SEND + '&quot;, then yes). To leave one out, run <code>skip</code> with its reference first.', cards)


PAGE = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>%s</title>'
        '<style>html{background:#fff;color-scheme:light}body{background:#fff;color:#000;font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem}section{border-top:2px solid #000;padding:1rem 0}'
        'pre{white-space:pre-wrap;background:#f4f4f4;padding:1rem}small{font-weight:400;color:#555}.go,button{display:inline-block;margin:.2rem .3rem .2rem 0;padding:.5rem .8rem;'
        'border:2px solid #000;background:#fff;color:#000;text-decoration:none;font:inherit;cursor:pointer}.go{background:#000;color:#fff}</style><h1>%d %s</h1><p>%s</p>%s')


def write_page(name, title, heading, intro, cards):
    """Write the page whole and then put it in place. On Windows a virus scanner, the search indexer or a sync program
    often holds a file it has just seen being written for a moment, so a page rewritten soon after is refused
    (PermissionError); a short wait and another try gets through."""
    page, temp = storage.outbox(name), storage.outbox(name + '.tmp')
    for attempt in range(6):
        try:
            temp.write_text(PAGE % (title, len(cards), heading, intro, ''.join(cards)) + COPY_SCRIPT, encoding='utf-8')
            os.replace(temp, page)
            return str(page)
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.25 * (attempt + 1))
    return str(page)


def mailto(to, subject, body):
    return 'mailto:' + urllib.parse.quote(to) + '?subject=' + urllib.parse.quote(subject) + '&body=' + urllib.parse.quote(body)


MAILTO_LIMIT = 1900  # some mail programs cut a longer link short, and a letter cut in half is worse than none
# The menu step that records what you sent from these pages; someone in the menu cannot type "sent" (issue #96).
MENU_SEND = 'Send reviewed letters by email'


def mail_link(to, subject, body):
    """The link behind "Open in my mail app". Returns it and whether the letter has to be pasted in by hand."""
    full = mailto(to, subject, body)
    if len(full) <= MAILTO_LIMIT:
        return full, False
    return 'mailto:' + urllib.parse.quote(to) + '?subject=' + urllib.parse.quote(subject), True


def write_forms_page(state):
    profile, cards, e = person.need_profile(state), [], html.escape
    location_buttons = ''.join('<button data-copy="' + e(profile[key]) + '">Copy ' + label + '</button> '
                               for key, label in (('city', 'locality'), ('region', 'region'), ('country', 'country or territory'))
                               if profile.get(key))
    for request in state['requests'].values():
        if not records.form_waiting(request):
            continue
        broker = state['brokers'][request['broker']]
        kind = ' <small>reminder</small>' if request.get('reminded') else ''
        cards.append('<section><h2>' + e(broker['name']) + ' <small>' + e(request['ref']) + '</small>' + kind + '</h2>'
                     '<p><a class="go" href="' + e(formcheck.request_form(state, request)) + '" target="_blank" rel="noopener noreferrer">Open their form</a></p>'
                     + ('<p><b>What it asks:</b> ' + e(request['form_check']['meaning']) + '</p>' if request.get('form_check') else '') +
                     '<p>Paste as needed: <button data-copy="' + e(profile['name']) + '">Copy name</button> '
                     + ''.join('<button data-copy="' + e(address) + '">Copy ' + 'other ' * bool(n) + 'email</button> ' for n, address in enumerate(person.lookup_emails(profile)))
                     + location_buttons + '<button data-copy="' + e(templates.form_message(profile, request, False)) + '">Copy request text</button></p>'
                     '<pre>' + e(templates.form_message(profile, request, False)) + '</pre></section>')
    return write_page('forms.html', 'Forms to fill in', 'brokers that hide behind a form', 'These ones will not act on an email, so you fill in their form. Open it, pick "delete" and "do not sell or share", '
                      'paste your details, do their CAPTCHA, submit. Give them only what is on this page. If a form demands a photo of your ID, close the tab '
                      'and run <code>noid</code> with that reference: the request carries on without the form. If it is only for residents of a state you do not live in, '
                      'do not tick that box: run <code>notmine</code> with that reference instead. '
                      'When you are done, run <code>sent</code> with the references you submitted (in the menu: &quot;' + MENU_SEND + '&quot;, then yes).', cards)
