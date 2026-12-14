"""The form helper: open each broker's form in a browser window, fill in what your letter already gives them, and
wait while you do the rest.

You are the person making the request, so you solve any CAPTCHA, check the form and press submit yourself. Nothing
is submitted for you, no CAPTCHA is touched, and nothing is filled in beyond what a letter gives a broker: your name,
your emails, the place you chose, and the request text. A field that wants more (phone, street address, birthday,
ID) is left empty and pointed out to you. Details are filled in only on the broker's own site or a known privacy
form service, unless you say otherwise for that page."""

import json
import re
import time
import urllib.parse

from . import addresses, browser, clock, errors, formcheck, person, prompts, records, storage, tracker


# Read every visible field on the page, number it, and say what it seems to ask. Runs inside the page.
COLLECT = r'''(() => {
  const txt = s => (s || '').replace(/\s+/g, ' ').trim();
  const shown = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const own = el => {
    let t = el.labels && el.labels.length ? [...el.labels].map(l => l.innerText).join(' ') : '';
    const by = el.getAttribute('aria-labelledby');
    if (!t && by) t = by.split(/\s+/).map(id => (document.getElementById(id) || {}).innerText || '').join(' ');
    if (!t) t = el.getAttribute('aria-label') || el.placeholder || el.getAttribute('title') || '';
    if (!t) { const p = el.closest('label'); if (p) t = p.innerText; }
    return txt(t).slice(0, 200);
  };
  const question = el => {
    const f = el.closest('fieldset');
    if (f && f.querySelector('legend')) return txt(f.querySelector('legend').innerText).slice(0, 200);
    const g = el.closest('[role=radiogroup],[role=group]');
    if (g && g.getAttribute('aria-label')) return txt(g.getAttribute('aria-label')).slice(0, 200);
    let n = el.parentElement;
    for (let up = 0; n && up < 4; up++, n = n.parentElement) {
      const t = txt(n.innerText);
      if (t.length > own(el).length + 3) return t.slice(0, 200);
    }
    return '';
  };
  const fields = [];
  window.__fdb = [];
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'reset', 'image', 'password', 'search'].includes(type) || el.disabled || el.readOnly || !shown(el)) continue;
    window.__fdb.push(el);
    fields.push({i: window.__fdb.length - 1, tag: el.tagName.toLowerCase(), type: type, name: el.name || el.id || '',
                 label: own(el) || txt(el.name || el.id || ''), group: (type === 'radio' || type === 'checkbox') ? question(el) : '',
                 required: el.required || el.getAttribute('aria-required') === 'true', filled: (type === 'checkbox' || type === 'radio') ? el.checked : !!el.value,
                 options: el.tagName === 'SELECT' ? [...el.options].map(o => txt(o.text)) : []});
  }
  const captcha = !!document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], iframe[src*="challenges.cloudflare"], .g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey]');
  const frames = [...document.querySelectorAll('iframe')].filter(f => shown(f) && !/recaptcha|hcaptcha|turnstile|cloudflare/.test(f.src || '')).length;
  return JSON.stringify({url: location.href, fields: fields, captcha: captcha, frames: frames, text: txt(document.body ? document.body.innerText : '').slice(0, 3000)});
})()'''

# Put the chosen values in, the way typing would (so pages built with React and the like notice), and outline each
# field: green for filled in, orange for one that waits for you.
APPLY = r'''((plan) => {
  const setValue = (el, v) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : el.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, v);
  };
  let done = 0;
  for (const step of plan) {
    const el = (window.__fdb || [])[step.i];
    if (!el) continue;
    if (step.mark) { el.style.outline = '3px solid #f59e0b'; continue; }
    el.focus();
    if ('check' in step) { if (el.checked !== step.check) el.click(); }
    else if ('option' in step) { el.selectedIndex = step.option; }
    else { setValue(el, step.value); }
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
    el.blur();
    el.style.outline = '3px solid #16a34a';
    done++;
  }
  const c = document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile');
  if (c) { c.style.outline = '3px solid #f59e0b'; c.scrollIntoView({block: 'center'}); }
  return done;
})'''

DELETE = r'\b(?:delet|eras|remov)\w*|right to be forgotten'
OPT_OUT = r'do not (?:sell|share)|don.t (?:sell|share)|opt.?out|stop (?:selling|sharing)|limit (?:the )?(?:use|sale)|sale or sharing'
REQUEST_TYPE = r'\b(?:request|right)s?\b.{0,40}\b(?:type|kind|like|want|exercise|make|submit)\b|\btype of request\b|what (?:would|do) you|how can we help|which (?:right|request)'
SELF = r'\b(?:myself|my ?self|for me|my own|i am the (?:consumer|individual|data subject|person)|the data subject|consumer \(?(?:myself|me)\)?|self)\b'
AGENT = r'\bagent\b|on behalf|someone else|another person|authori[sz]ed|representative|parent|guardian'
WHO = r'\bwho\b|\brelationship\b|\bbehalf\b|\bare you\b|\bi am\b|submitting'
FREE_TEXT = r'\b(?:detail|request|message|comment|describe|description|additional|more information|explain|anything else)\b'
ATTEST = r'\b(?:certify|attest|declare|swear|affirm|penalty of perjury|i agree|i consent|i understand|i acknowledge|terms)\b'
DONE_WORDS = r'\b(?:thank you|thanks)\b.{0,80}\b(?:request|submission)\b|\b(?:request|submission) (?:has been|was|is) (?:received|submitted|sent)\b|\bwe have received\b|\bconfirmation (?:number|id|code)\b'


# Words that belong with the surname after them ("Van Buren", "de la Cruz") and endings that stay with it ("Smith Jr").
PARTICLES = {'van', 'von', 'der', 'den', 'de', 'del', 'della', 'di', 'da', 'du', 'la', 'le', 'st', 'st.', 'bin', 'ibn', 'al', 'el', 'mac', 'ter', 'ten'}
SUFFIXES = {'jr', 'jr.', 'sr', 'sr.', 'ii', 'iii', 'iv', 'v'}


def name_parts(full):
    """First, middle and last name. "Last name" gets the surname alone; the middle name goes only in a box of its own."""
    words = full.split()
    if not words:
        return '', '', ''
    if len(words) == 1:
        return words[0], '', words[0]
    end = len(words) - 1
    while end > 1 and words[end].lower() in SUFFIXES:
        end -= 1
    start = end
    while start > 1 and words[start - 1].lower() in PARTICLES:
        start -= 1
    return words[0], ' '.join(words[1:start]), ' '.join(words[start:])


def what_text_field(field):
    """What a text box wants: 'first', 'last', 'name', 'email', 'city', 'region', 'country', 'body', or what else it
    asks for that the letter never gave (a phone number, an address, ...), or '' when it cannot tell."""
    label = (field['label'] + ' ' + field['name']).lower()
    if field['type'] == 'email':
        return 'email'
    if re.search(r'middle.?(?:name|initial)|\bm\.?i\.?(?!\w)|\bmname\b', label):
        return 'middle initial' if re.search(r'initial|\bm\.?i\.?(?!\w)', label) else 'middle'
    asks = formcheck.asks_for(field['label'] or field['name'])
    if asks == 'name' or re.search(r'first.?name|given.?name|last.?name|sur.?name|family.?name|full.?name', label):
        if re.search(r'first|given|fname', label):
            return 'first'
        if re.search(r'last|sur.?name|family|lname', label):
            return 'last'
        if re.search(r'company|business|employer|organi[sz]ation|agent', label):
            return 'company name'
        return 'name'
    if asks:
        return asks
    if field['tag'] == 'textarea' and (re.search(FREE_TEXT, label) or not field['label']):
        return 'body'
    return ''


def pick_option(options, wanted):
    """The index of the option that is `wanted` (a place, compared as words), or None."""
    wanted = ' '.join(str(wanted).lower().split())
    if not wanted:
        return None
    for rule in (lambda o: o == wanted, lambda o: o.startswith(wanted) or wanted.startswith(o) and len(o) > 3):
        for index, option in enumerate(options):
            if rule(' '.join(option.lower().split())):
                return index
    return None


def plan(fields, profile, body):
    """Decide what goes where. Returns the steps for the page, and what is left for you: a list of short notes.
    Only what a letter gives a broker is ever filled in; anything else is pointed out and left empty."""
    first, middle, last = name_parts(profile['name'])
    emails = person.lookup_emails(profile)
    values = {'first': first, 'last': last, 'name': profile['name'], 'email': emails[0] if emails else '',
              'city': profile.get('city', ''), 'region': profile.get('region', ''), 'country': profile.get('country', ''), 'body': body}
    steps, left, radios_set = [], [], set()
    for field in fields:
        label, group, kind = field['label'], field['group'], field['type']
        if kind in ('checkbox', 'radio'):
            text = (label + ' ' + group).lower()
            option = label.lower()
            if kind == 'checkbox' and re.search(ATTEST, option):
                left.append('Read and tick it yourself if it is true: "' + label[:90] + '"')
                steps.append({'i': field['i'], 'mark': True})
            elif re.search(DELETE, option) and not re.search(r'\bnot\b|correct|access|know', option):
                steps.append({'i': field['i'], 'check': True})
                if kind == 'radio':
                    radios_set.add(group)
            elif kind == 'checkbox' and re.search(OPT_OUT, option):
                steps.append({'i': field['i'], 'check': True})
            elif kind == 'radio' and re.search(SELF, option) and not re.search(AGENT, option) and re.search(WHO, text):
                steps.append({'i': field['i'], 'check': True})
                radios_set.add(group)
            elif field['required'] and not field['filled'] and not (kind == 'radio' and group in radios_set):
                left.append('A choice for you: "' + (group or label)[:90] + '"')
                steps.append({'i': field['i'], 'mark': True})
            continue
        if field['tag'] == 'select':
            want = formcheck.asks_for(label, 'Select') or ('request' if re.search(REQUEST_TYPE, label.lower()) else 'who' if re.search(WHO, label.lower()) else '')
            index = None
            if want in ('region', 'country', 'city'):
                index = pick_option(field['options'], values[want])
            elif want == 'request':
                index = next((n for n, o in enumerate(field['options']) if re.search(DELETE, o.lower())), None)
                index = index if index is not None else next((n for n, o in enumerate(field['options']) if re.search(OPT_OUT, o.lower())), None)
            elif want == 'who':
                index = next((n for n, o in enumerate(field['options']) if re.search(SELF, o.lower()) and not re.search(AGENT, o.lower())), None)
            if index is not None:
                steps.append({'i': field['i'], 'option': index})
            elif field['required'] or want:
                left.append('Pick one yourself: "' + label[:90] + '"')
                steps.append({'i': field['i'], 'mark': True})
            continue
        if kind == 'file':
            left.append('It wants a file uploaded ("' + label[:60] + '"). If that is your ID, close the tab and choose "n".')
            steps.append({'i': field['i'], 'mark': True})
            continue
        what = what_text_field(field)
        if what in ('middle', 'middle initial'):
            if not field['filled'] and middle:  # its own box: the middle name goes there, never into "last name"
                steps.append({'i': field['i'], 'value': middle[0] if what == 'middle initial' else middle})
            continue
        if what in values and values[what]:
            if not field['filled']:
                steps.append({'i': field['i'], 'value': values[what]})
        elif field['required'] and not field['filled']:
            left.append('It insists on ' + (what or '"' + label[:60] + '"') + ', which your letter never gave them. Fill it in only if you are willing to.')
            steps.append({'i': field['i'], 'mark': True})
    return steps, left


class FormBrowser(browser.Browser):
    """A visible browser window that you work in. A page's own pop-up questions are left for you to answer."""

    def heard(self, event):
        if 'method' in event:
            self.events.append(event['method'])

    def run(self, expression, wait=15):
        got = self.call('Runtime.evaluate', {'expression': expression, 'returnByValue': True}, tab=True, wait=wait)
        if 'exceptionDetails' in got:
            raise errors.Oops('The page would not let the helper read it.')
        return (got.get('result') or {}).get('value')

    def open(self, url):
        self.events = []
        if self.call('Page.navigate', {'url': url}, tab=True).get('errorText'):
            return False
        self.listen(browser.LOAD_WAIT, 'Page.loadEventFired')
        return True

    def read_fields(self, settle=8):
        """The page's fields. Many forms are built by scripts after the page loads, so it looks again for a few seconds."""
        until = time.monotonic() + settle
        while True:
            page = json.loads(self.run(COLLECT) or '{}')
            if page.get('fields') or time.monotonic() > until:
                return page
            self.listen(1)


def fill_page(window, state, request, ask=prompts.read_prompt):
    """Fill in the page the window shows now. Returns a few lines to tell you what happened."""
    broker, profile = state['brokers'][request['broker']], state['profile']
    page = window.read_fields()
    url = page.get('url', '')
    host = (urllib.parse.urlsplit(url).hostname or '')
    if not page.get('fields'):
        hint = ' The form may be inside a box from another site; fill that part in by hand.' if page.get('frames') else ''
        return ['No form fields on this page yet. If it is their privacy page, click through to the request form, then press Enter.' + hint]
    if not formcheck.form_host_allowed(url, broker, request.get('form_url', '')):
        if not ask('This page is on ' + host + ', which is not ' + broker['name'] + '\'s own site or a known privacy form service. Fill in your details here anyway? [y/N] ').strip().lower().startswith('y'):
            return ['Nothing was filled in on ' + host + '.']
    steps, left = plan(page['fields'], profile, request['body'])
    filled = window.run(APPLY + '(' + json.dumps(steps) + ')') or 0
    lines = ['Filled in ' + str(filled) + ' field' + 's' * (filled != 1) + ' (outlined green).']
    lines += ['  - ' + note for note in left]
    if page.get('captcha'):
        lines.append('  - There is a CAPTCHA (outlined orange): that one is yours.')
    if page.get('frames'):
        lines.append('  - Part of this page is a box from another site; the helper cannot fill that in. Check it.')
    return lines


CHOICES = ('\n  [d] I submitted it      [Enter] fill this page again (after "Next", or once you reach the form)'
           '\n  [s] skip for now       [n] it demands ID: carry on without the form       [q] stop\n> ')


def fill_forms(state, limit=10, match='', ask=prompts.read_prompt, window_class=FormBrowser):
    """Go through the forms waiting for you, one at a time. Returns the references you submitted."""
    person.need_profile(state)
    tracker.prepare_forms(state, limit, match)
    waiting = [r for r in state['requests'].values() if records.form_waiting(r)
               and (not match or match.lower() in state['brokers'][r['broker']]['name'].lower())][:max(0, limit)]
    if not waiting:
        print('No forms are waiting. Brokers that only take a form show up here after "letters", "forms" or "auto".')
        return []
    print(str(len(waiting)) + ' form' + 's' * (len(waiting) != 1) + ' to go. A browser window will open; it has its own profile, apart from your everyday browser.\n'
          'For each form: the helper fills in what your letter already gives them. You check it, do the CAPTCHA, press their submit button, then come back here.')
    submitted = []
    with window_class(show=True, profile=storage.home() / 'form-browser') as window:
        for number, request in enumerate(waiting, 1):
            broker = state['brokers'][request['broker']]
            url = formcheck.request_form(state, request)
            print('\n[' + str(number) + '/' + str(len(waiting)) + '] ' + addresses.printable(broker['name']) + '  ' + request['ref'] + '\n' + url)
            if not url or not url.lower().startswith('https://') or not window.open(url):
                print('Their form page would not open. It stays on your forms page (outbox/forms.html).')
                continue
            while True:
                print('\n'.join(fill_page(window, state, request, ask)))
                page_text = (json.loads(window.run(COLLECT) or '{}').get('text') or '')
                if re.search(DONE_WORDS, page_text, re.IGNORECASE):
                    print('  (The page reads like a confirmation. If you submitted it, press d.)')
                choice = ask(CHOICES).strip().lower()
                if choice == 'd':
                    submitted += tracker.mark_sent(state, [request['ref']])
                    storage.save(state)
                    print('Recorded as submitted. ' + broker['name'] + ' has until ' + clock.day(request['due_at']) + ' to act.')
                    break
                if choice == 'n':
                    result = tracker.form_demands_id(state, request['ref'])
                    storage.save(state)
                    print(result['meaning'])
                    break
                if choice == 's':
                    break
                if choice == 'q':
                    return submitted
    return submitted
