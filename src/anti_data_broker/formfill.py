"""The form helper: open each broker's form in a browser window, fill in what your letter already gives them, and
wait while you do the rest.

You are the person making the request, so you solve any CAPTCHA, check the form and press submit yourself. Nothing
is submitted for you, no CAPTCHA is touched, and nothing is filled in beyond the details you chose to use in forms:
your name, your emails, where you live (a street address, ZIP and phone only if you saved them), and the request
text. A field that wants more (birthday, ID) is left empty and pointed out to you. Details are filled in only on the broker's own site or a known privacy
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
  // A drop-down styled by Select2, Chosen, Selectize and the like hides the real list and shows a look-alike beside it.
  const behind = el => el.tagName === 'SELECT' && !el.multiple && el.parentElement && shown(el.parentElement);
  const near = el => { // the label of a drop-down built from scratch: often a <label> just above it, tied to nothing
    for (let n = el.parentElement, up = 0; n && up < 3; up++, n = n.parentElement) { const l = n.querySelector('label'); if (l && !l.contains(el)) return txt(l.innerText).slice(0, 200); }
    return ''; };
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'reset', 'image', 'password', 'search'].includes(type) || el.disabled || el.readOnly || !(shown(el) || behind(el))) continue;
    window.__fdb.push(el);
    const select = el.tagName === 'SELECT', role = (el.getAttribute('role') || '').toLowerCase();
    fields.push({i: window.__fdb.length - 1, tag: el.tagName.toLowerCase(), type: type, name: el.name || el.id || '',
                 label: own(el) || near(el) || txt(el.name || el.id || ''), group: (type === 'radio' || type === 'checkbox') ? question(el) : '',
                 required: el.required || el.getAttribute('aria-required') === 'true', filled: (type === 'checkbox' || type === 'radio') ? el.checked : select ? el.selectedIndex > 0 : !!el.value,
                 options: select ? [...el.options].map(o => txt(o.text)) : [], values: select ? [...el.options].map(o => txt(o.value)) : [],
                 combo: !select && (role === 'combobox' || el.getAttribute('aria-autocomplete') === 'list' || el.getAttribute('aria-haspopup') === 'listbox')});
  }
  // Drop-downs built from scratch: a box you click that pops up a list. Their choices only exist once it is open.
  for (const el of document.querySelectorAll('[role=combobox], [aria-haspopup=listbox]')) {
    if (['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName) || el.querySelector('input, select, textarea') || el.closest('[aria-disabled=true]') || !shown(el)) continue;
    if (window.__fdb.some(f => f.contains && (f.contains(el) || el.contains(f)))) continue;
    window.__fdb.push(el);
    const label = own(el), shows = txt(el.innerText);
    fields.push({i: window.__fdb.length - 1, tag: 'combo', type: 'combo', name: el.id || '', label: (label && label !== shows ? label : near(el)) || label,
                 group: '', required: el.getAttribute('aria-required') === 'true', filled: false, options: [], values: [], combo: true});
  }
  const kinds = [['Cloudflare', 'iframe[src*="challenges.cloudflare"], iframe[src*="turnstile"], .cf-turnstile, #challenge-form, #cf-challenge-running'],
                 ['hCaptcha', 'iframe[src*="hcaptcha"], .h-captcha'], ['reCAPTCHA', 'iframe[src*="recaptcha"], .g-recaptcha'], ['CAPTCHA', '[data-sitekey]']];
  const hit = kinds.find(k => document.querySelector(k[1]));
  const captcha = hit ? hit[0] : '';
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
  const seen = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const outline = (el, colour) => { const box = seen(el) ? el : (el.nextElementSibling && seen(el.nextElementSibling) ? el.nextElementSibling : el.parentElement);
    if (box) box.style.outline = '3px solid ' + colour; };
  const choose = el => { // tell a styled look-alike that its hidden list changed
    const $ = window.jQuery, v = el.value;
    if ($) { try { $(el).trigger('change'); $(el).trigger('chosen:updated'); if ($.fn && $.fn.selectpicker) $(el).selectpicker('refresh'); } catch (e) {} }
    try { if (el.selectize) el.selectize.setValue(v, true); if (el.tomselect) el.tomselect.setValue(v, true); } catch (e) {} };
  let done = 0;
  const picks = [];
  window.__fdbMissed = [];
  for (const step of plan) {
    const el = (window.__fdb || [])[step.i];
    if (!el) continue;
    if (step.mark) { outline(el, '#f59e0b'); continue; }
    if (step.pick) { picks.push([el, step]); continue; }
    el.focus();
    if ('check' in step) { if (el.checked !== step.check) el.click(); }
    else if ('option' in step) { el.selectedIndex = step.option; setValue(el, el.value); }
    else { setValue(el, step.value); }
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
    if ('option' in step) choose(el);
    el.blur();
    outline(el, '#16a34a');
    done++;
  }
  const c = document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile');
  if (c) { c.style.outline = '3px solid #f59e0b'; c.scrollIntoView({block: 'center'}); }
  if (!picks.length) return done;
  // Drop-downs built from scratch: open each one (or type into its search box), wait for its list, click the right choice.
  const norm = s => String(s || '').toLowerCase().replace(/\./g, '').replace(/\s+/g, ' ').trim();
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const press = e => { for (const t of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) {
    const E = t.indexOf('pointer') === 0 && window.PointerEvent ? PointerEvent : MouseEvent;
    e.dispatchEvent(new E(t, {bubbles: true, cancelable: true, view: window})); } };
  const listed = el => { const ids = ((el.getAttribute('aria-controls') || '') + ' ' + (el.getAttribute('aria-owns') || '')).split(/\s+/).filter(Boolean);
    let found = [];
    for (const id of ids) { const l = document.getElementById(id); if (l) found = found.concat([...l.querySelectorAll('[role=option]')]); }
    if (!found.length) found = [...document.querySelectorAll('[role=option]')];
    return found.filter(seen); };
  const best = (options, names) => { const wanted = names.map(norm);
    return options.find(o => wanted.indexOf(norm(o.innerText)) >= 0)
      || options.find(o => wanted.some(w => w.length > 3 && norm(o.innerText).indexOf(w) === 0)) || null; };
  return (async () => {
    for (const [el, step] of picks) {
      el.scrollIntoView({block: 'center'});
      el.focus();
      if (el.tagName === 'INPUT') { setValue(el, step.type || step.pick[0]); el.dispatchEvent(new Event('input', {bubbles: true})); }
      else press(el);
      let hit = null;
      for (let wait = 0; wait < 25 && !hit; wait++) { await sleep(100); hit = best(listed(el), step.pick); }
      if (hit) { hit.scrollIntoView({block: 'nearest'}); press(hit); await sleep(150); outline(el, '#16a34a'); done++; }
      else { el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
        if (el.tagName === 'INPUT') { setValue(el, ''); el.dispatchEvent(new Event('input', {bubbles: true})); }
        outline(el, '#f59e0b'); window.__fdbMissed.push(step.label || 'a drop-down'); }
    }
    return done;
  })();
})'''

DELETE = r'\b(?:delet|eras|remov)\w*|right to be forgotten'
OPT_OUT = r'do not (?:sell|share)|don.t (?:sell|share)|opt.?out|stop (?:selling|sharing)|limit (?:the )?(?:use|sale)|sale or sharing'
REQUEST_TYPE = r'\b(?:request|right)s?\b.{0,40}\b(?:type|kind|like|want|exercise|make|submit)\b|\btype of request\b|what (?:would|do) you|how can we help|which (?:right|request)'
SELF = r'\b(?:myself|my ?self|for me|my own|i am the (?:consumer|individual|data subject|person)|the data subject|consumer \(?(?:myself|me)\)?|self)\b'
AGENT = r'\bagent\b|on behalf|someone else|another person|authori[sz]ed|representative|parent|guardian'
WHO = r'\bwho\b|\brelationship\b|\bbehalf\b|\bare you\b|\bi am\b|submitting'
FREE_TEXT = r'\b(?:detail|request|message|comment|describe|description|additional|more information|explain|anything else|notes?|reason|question|inquiry|enquiry|information|tell us|how can we help|help you)'
# A second email box for another address of yours ("Other email", "Alternate email address"), not "Confirm email".
OTHER_EMAIL = r'\b(?:other|additional|alternate|alternative|secondary|previous|old|another)\b.{0,25}e-?mail|e-?mail.{0,15}\b(?:2|two)\b'
ATTEST = r'\b(?:certify|attest|declare|swear|affirm|penalty of perjury|i agree|i consent|i understand|i acknowledge|terms)\b'
# "I confirm I am a California resident": a form for one state's residents. Never ticked or answered for you.
RESIDENT = r'\breside(?:nt|nts|ncy|nce)\b'
NOT_FOR_YOU = 'This form may be only for residents of one place: "{}". Tick or answer it only if it is true; if it is not, '
NOT_DELETE = r'\bnot\b|correct|access|know'
MIDDLE = r'middle.?(?:name|initial)|\bm\.?i\.?(?!\w)|\bmname\b'
MIDDLE_INITIAL = r'initial|\bm\.?i\.?(?!\w)'
NAME_WORDS = r'first.?name|given.?name|last.?name|sur.?name|family.?name|full.?name'
FIRST = r'first|given|fname'
LAST = r'last|sur.?name|family|lname'
# A name split into boxes labelled only "First", "Middle" and "Last" (under a heading the box does not carry).
NAME_PART = r'^\W*(first|middle|last)\W*$'
COMPANY = r'company|business|employer|organi[sz]ation|agent'
# A whole page that checks for robots before it shows the site (Cloudflare's "Just a moment...", and the like).
CHALLENGE = r'verify (?:that )?you are (?:a )?human|just a moment\.\.\.|checking if the site connection is secure|needs to review the security of your connection|press (?:&|and) hold|are you a robot'
DONE_WORDS = r'\b(?:thank you|thanks)\b.{0,80}\b(?:request|submission)\b|\b(?:request|submission) (?:has been|was|is) (?:received|submitted|sent)\b|\bwe have received\b|\bconfirmation (?:number|id|code)\b'


# A state or province by its name and its code, so "Ohio" also picks "OH" from a list and the other way round.
REGIONS = {
    'Alabama': 'AL', 'Alaska': 'AK', 'Arizona': 'AZ', 'Arkansas': 'AR', 'California': 'CA', 'Colorado': 'CO', 'Connecticut': 'CT',
    'Delaware': 'DE', 'District of Columbia': 'DC', 'Florida': 'FL', 'Georgia': 'GA', 'Hawaii': 'HI', 'Idaho': 'ID', 'Illinois': 'IL',
    'Indiana': 'IN', 'Iowa': 'IA', 'Kansas': 'KS', 'Kentucky': 'KY', 'Louisiana': 'LA', 'Maine': 'ME', 'Maryland': 'MD',
    'Massachusetts': 'MA', 'Michigan': 'MI', 'Minnesota': 'MN', 'Mississippi': 'MS', 'Missouri': 'MO', 'Montana': 'MT', 'Nebraska': 'NE',
    'Nevada': 'NV', 'New Hampshire': 'NH', 'New Jersey': 'NJ', 'New Mexico': 'NM', 'New York': 'NY', 'North Carolina': 'NC',
    'North Dakota': 'ND', 'Ohio': 'OH', 'Oklahoma': 'OK', 'Oregon': 'OR', 'Pennsylvania': 'PA', 'Rhode Island': 'RI',
    'South Carolina': 'SC', 'South Dakota': 'SD', 'Tennessee': 'TN', 'Texas': 'TX', 'Utah': 'UT', 'Vermont': 'VT', 'Virginia': 'VA',
    'Washington': 'WA', 'West Virginia': 'WV', 'Wisconsin': 'WI', 'Wyoming': 'WY', 'Puerto Rico': 'PR', 'Guam': 'GU',
    'U.S. Virgin Islands': 'VI', 'American Samoa': 'AS', 'Northern Mariana Islands': 'MP',
    'Alberta': 'AB', 'British Columbia': 'BC', 'Manitoba': 'MB', 'New Brunswick': 'NB', 'Newfoundland and Labrador': 'NL',
    'Nova Scotia': 'NS', 'Ontario': 'ON', 'Prince Edward Island': 'PE', 'Quebec': 'QC', 'Saskatchewan': 'SK',
    'Northwest Territories': 'NT', 'Nunavut': 'NU', 'Yukon': 'YT'}
COUNTRIES = [
    ['United States', 'United States of America', 'USA', 'US', 'U.S.', 'U.S.A.', 'America'],
    ['Canada', 'CA', 'CAN'],
    ['United Kingdom', 'UK', 'U.K.', 'GB', 'Great Britain', 'Britain', 'England'],
    ['Australia', 'AU', 'AUS'],
    ['Brazil', 'Brasil', 'BR']]


def place_names(value, kind):
    """Every name a list may give your state (region) or country under, yours first."""
    value = ' '.join(str(value or '').split())
    if not value:
        return []
    key = value.lower().replace('.', '')
    if kind == 'region':
        for name, code in REGIONS.items():
            if key in (name.lower().replace('.', ''), code.lower()):
                return list(dict.fromkeys([value, name, code]))
    if kind == 'country':
        for names in COUNTRIES:
            if key in (n.lower().replace('.', '') for n in names):
                return list(dict.fromkeys([value] + names))
    return [value]


def list_of_regions(options):
    """True for a list that is plainly states or provinces, whatever its label says."""
    known = {n.lower() for n in REGIONS} | {c.lower() for c in REGIONS.values()}
    return sum(' '.join(str(o).lower().replace('.', '').split()) in known for o in options) >= 10


def list_of_countries(options):
    """True for a list that is plainly countries: long, with the United States or Canada among them."""
    lowered = {' '.join(str(o).lower().split()) for o in options}
    return len(options) > 40 and bool(lowered & {'united states', 'united states of america', 'canada', 'usa'})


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


LINE_TWO = r'\b(?:line ?2|address ?2|address2|second line|apt|apartment|suite|unit|flat)\b'


def what_text_field(field):
    """What a text box wants: 'first', 'last', 'name', 'email', 'city', 'region', 'country', 'body', or what else it
    asks for that the letter never gave (a phone number, an address, ...), or '' when it cannot tell."""
    label = (field['label'] + ' ' + field['name']).lower()
    if re.search(OTHER_EMAIL, label):
        return 'other email'
    if field['type'] == 'email':
        return 'email'
    if re.search(MIDDLE, label):
        return 'middle initial' if re.search(MIDDLE_INITIAL, label) else 'middle'
    for part in (field['label'], field['name']):
        bare = re.match(NAME_PART, part.lower())
        if bare:
            return bare.group(1)
    asks = formcheck.asks_for(field['label'] or field['name'])
    if asks == 'name' or re.search(NAME_WORDS, label):
        if re.search(FIRST, label):
            return 'first'
        if re.search(LAST, label):
            return 'last'
        if re.search(COMPANY, label):
            return 'company name'
        return 'name'
    if asks == 'street address' and re.search(LINE_TWO, label):
        return 'address line 2'  # never the street a second time
    if asks:
        return asks
    if field['tag'] == 'textarea':  # a big box that asks for nothing else: the request goes in it
        return 'body'
    return ''


def pick_option(options, wanted, values=()):
    """The index of the option that is `wanted` (a place, or a list of the names it goes by), compared as words on
    the text each option shows and on the value behind it, or None. A whole match anywhere wins over a partial one."""
    names = [wanted] if isinstance(wanted, str) else list(wanted or [])
    names = [n for n in (' '.join(str(n).lower().replace('.', '').split()) for n in names) if n]
    if not names:
        return None
    norm = lambda o: ' '.join(str(o).lower().replace('.', '').split())
    shown, behind = [norm(o) for o in options], [norm(v) for v in values]
    for name in names:
        for index, option in enumerate(shown):
            if option == name or index < len(behind) and behind[index] == name:
                return index
    for name in names:
        for index, option in enumerate(shown):
            if len(name) > 3 and option.startswith(name) or len(option) > 3 and name.startswith(option):
                return index
    return None


def select_wants(field):
    """What a drop-down asks for: by its label, else by what its choices plainly are."""
    label = field['label'].lower()
    want = formcheck.asks_for(field['label'], 'Select') or ('request' if re.search(REQUEST_TYPE, label) else 'who' if re.search(WHO, label) else '')
    if not want and field['options']:
        want = 'region' if list_of_regions(field['options']) else 'country' if list_of_countries(field['options']) else ''
    return want


def form_emails(profile):
    """(the address a form gets for replies, your other addresses). Replies go to the mailbox the tool reads, so a
    "confirm your email" or "deleted" lands where the dashboard sees it; the addresses brokers know you by are named
    in the request text, so they still search for them."""
    contact = str(profile.get('email') or '').strip().lower()
    lookup = [e.lower() for e in person.lookup_emails(profile)]
    contact = contact or (lookup[0] if lookup else '')
    return contact, [e for e in lookup if e != contact]


def known_email(profile):
    """The address brokers know you by, for a form with nowhere to name it but its email box."""
    lookup = person.lookup_emails(profile)
    return (lookup[0] if lookup else str(profile.get('email') or '')).strip().lower()


def form_body(profile, body):
    """The request text for a form: the letter, with the addresses they know you by, and where to answer."""
    contact, others = form_emails(profile)
    if not others:
        return body
    words = ('Please search for and delete any records under these email addresses of mine as well: ' + ', '.join(others) + '. '
             + ('Please send your reply and any confirmation to ' + contact + '. ' if contact else '') + person.reply_only_note(profile))
    return body.rstrip() + chr(10) + chr(10) + words.strip()


def text_boxes(fields):
    """What each typed box wants, by its index."""
    return {f['i']: what_text_field(f) for f in fields if f['type'] not in ('checkbox', 'radio', 'file') and f['tag'] in ('input', 'textarea')}


def plan(fields, profile, body):
    """Decide what goes where. Returns the steps for the page, and what is left for you: a list of short notes.
    Only the details you chose to use in forms are ever filled in; anything else is pointed out and left empty."""
    profile = person.used_in(profile, 'forms')
    first, middle, last = name_parts(profile['name'])
    contact, others = form_emails(profile)
    wants = text_boxes(fields)
    # No box to name your other addresses in: the email box gets the one they know you by, so they can find you.
    by_text = 'body' in wants.values() or 'other email' in wants.values()
    values = {'first': first, 'last': last, 'name': profile['name'], 'email': contact if by_text else known_email(profile), 'other email': others[0] if others else '',
              'city': profile.get('city', ''), 'region': profile.get('region', ''), 'country': profile.get('country', ''), 'body': body, **more_values(profile)}
    names = {kind: place_names(profile.get(kind, ''), kind) for kind in ('city', 'region', 'country')}
    steps, left, radios_set, body_box = [], [], set(), None
    for field in fields:
        label, group, kind = field['label'], field['group'], field['type']
        if kind in ('checkbox', 'radio'):
            text = (label + ' ' + group).lower()
            option = label.lower()
            if re.search(RESIDENT, text):
                said = NOT_FOR_YOU.format((group or label)[:90]) + 'leave this form and choose "r".'
                if said not in left:  # one note for a Yes / No pair
                    left.append(said)
                steps.append({'i': field['i'], 'mark': True})
            elif kind == 'checkbox' and re.search(ATTEST, option):
                left.append('Read and tick it yourself if it is true: "' + label[:90] + '"')
                steps.append({'i': field['i'], 'mark': True})
            elif re.search(DELETE, option) and not re.search(NOT_DELETE, option):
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
        if field['tag'] == 'combo' or field.get('combo'):
            want = select_wants(field) if field['tag'] == 'combo' else what_text_field(field)
            if want in ('region', 'country') and names[want]:
                if not field['filled']:
                    steps.append({'i': field['i'], 'pick': names[want], 'type': values[want], 'label': label[:90]})
                continue
            if field['tag'] == 'combo':
                if field['required'] or want:
                    left.append('Pick one yourself: "' + label[:90] + '"')
                    steps.append({'i': field['i'], 'mark': True})
                continue
        if field['tag'] == 'select':
            want = select_wants(field)
            index = None
            if field['filled'] and want in ('region', 'country', 'city'):
                index = pick_option(field['options'], names[want], field.get('values', ()))
                if index is not None:
                    continue  # already showing your place
            if want in ('region', 'country', 'city'):
                index = pick_option(field['options'], names[want], field.get('values', ()))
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
        if what == 'body':  # the request goes in the first such box only
            if body_box is not None:
                continue
            body_box = field['i']
        if what == 'date of birth' and profile.get('birthday'):
            if not field['filled']:
                steps.append({'i': field['i'], 'value': birthday_for(field, profile)})
        elif what in values and values[what]:
            if not field['filled']:
                steps.append({'i': field['i'], 'value': values[what]})
        elif field['required'] and not field['filled']:
            left.append('It insists on ' + (what or '"' + label[:60] + '"') + ', which your letter never gave them. Fill it in only if you are willing to.')
            steps.append({'i': field['i'], 'mark': True})
    return steps, left


# The same plan as plan() above, for the "Fill this form" bookmark, which runs in your own browser. R holds the
# patterns above, so both read a form the same way; tests compare the two on the same fields.
PLAN_JS = r'''
const t = s => String(s || '').toLowerCase().split(/\s+/).filter(Boolean).join(' ');
const has = (p, s) => new RegExp(p).test(s);
const asks = (label, kind) => { const text = t(label); let what = '';
  for (const a of R.asks) { if (has(a[1], text)) { what = a[0]; break; } }
  if (kind === 'Select') return ['identity document', 'photo of you', 'region', 'country'].indexOf(what) >= 0 ? what : '';
  return what; };
const whatText = f => { const label = (f.label + ' ' + f.name).toLowerCase();
  if (has(R.otherEmail, label)) return 'other email';
  if (f.type === 'email') return 'email';
  if (has(R.middle, label)) return has(R.middleInitial, label) ? 'middle initial' : 'middle';
  for (const part of [f.label, f.name]) { const bare = new RegExp(R.namePart).exec(String(part || '').toLowerCase()); if (bare) return bare[1]; }
  const a = asks(f.label || f.name);
  if (a === 'name' || has(R.nameWords, label)) {
    if (has(R.first, label)) return 'first';
    if (has(R.last, label)) return 'last';
    if (has(R.company, label)) return 'company name';
    return 'name'; }
  if (a === 'street address' && has(R.lineTwo, label)) return 'address line 2';
  if (a) return a;
  if (f.tag === 'textarea') return 'body';
  return ''; };
const nd = s => t(String(s).replace(/\./g, ''));
const pick = (options, wanted, values) => { const names = (Array.isArray(wanted) ? wanted : [wanted]).map(nd).filter(Boolean);
  if (!names.length) return null;
  const shown = options.map(nd), behind = (values || []).map(nd);
  for (const w of names) for (let n = 0; n < shown.length; n++) if (shown[n] === w || (n < behind.length && behind[n] === w)) return n;
  for (const w of names) for (let n = 0; n < shown.length; n++) { const o = shown[n]; if ((w.length > 3 && o.indexOf(w) === 0) || (o.length > 3 && w.indexOf(o) === 0)) return n; }
  return null; };
const listOfRegions = options => options.filter(o => R.regions.indexOf(nd(o)) >= 0).length >= 10;
const listOfCountries = options => { const l = options.map(t); return options.length > 40 && ['united states', 'united states of america', 'canada', 'usa'].some(c => l.indexOf(c) >= 0); };
const selectWants = f => { const l = f.label.toLowerCase();
  let want = asks(f.label, 'Select') || (has(R.requestType, l) ? 'request' : has(R.who, l) ? 'who' : '');
  if (!want && f.options.length) want = listOfRegions(f.options) ? 'region' : listOfCountries(f.options) ? 'country' : '';
  return want; };
const firstOption = (options, test) => { for (let n = 0; n < options.length; n++) if (test(options[n].toLowerCase())) return n; return null; };
const plan = (fields, V0, middle) => { const steps = [], left = [], radios = {}; let bodyBox = null;
  const wants = fields.filter(f => ['checkbox', 'radio', 'file'].indexOf(f.type) < 0 && (f.tag === 'input' || f.tag === 'textarea')).map(whatText);
  const V = Object.assign({}, V0, {email: wants.indexOf('body') >= 0 || wants.indexOf('other email') >= 0 ? V0.email : V0['known email']});
  for (const f of fields) { const label = f.label, group = f.group, kind = f.type;
    if (kind === 'checkbox' || kind === 'radio') { const text = (label + ' ' + group).toLowerCase(), option = label.toLowerCase();
      if (has(R.resident, text)) { const said = R.notForYou.replace('{}', (group || label).slice(0, 90)) + 'leave this form and press "Form not for my state" in the dashboard.';
        if (left.indexOf(said) < 0) left.push(said); steps.push({i: f.i, mark: true}); }
      else if (kind === 'checkbox' && has(R.attest, option)) { left.push('Read and tick it yourself if it is true: "' + label.slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); }
      else if (has(R.del, option) && !has(R.notDelete, option)) { steps.push({i: f.i, check: true}); if (kind === 'radio') radios[group] = 1; }
      else if (kind === 'checkbox' && has(R.optOut, option)) steps.push({i: f.i, check: true});
      else if (kind === 'radio' && has(R.self, option) && !has(R.agent, option) && has(R.who, text)) { steps.push({i: f.i, check: true}); radios[group] = 1; }
      else if (f.required && !f.filled && !(kind === 'radio' && radios[group])) { left.push('A choice for you: "' + (group || label).slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); }
      continue; }
    const N = V.names || {};
    if (f.tag === 'combo' || f.combo) {
      const want = f.tag === 'combo' ? selectWants(f) : whatText(f);
      if ((want === 'region' || want === 'country') && N[want] && N[want].length) { if (!f.filled) steps.push({i: f.i, pick: N[want], type: V[want], label: label.slice(0, 90)}); continue; }
      if (f.tag === 'combo') { if (f.required || want) { left.push('Pick one yourself: "' + label.slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); } continue; } }
    if (f.tag === 'select') {
      const want = selectWants(f);
      let index = null;
      if (f.filled && (want === 'region' || want === 'country' || want === 'city') && pick(f.options, N[want], f.values) !== null) continue;
      if (want === 'region' || want === 'country' || want === 'city') index = pick(f.options, N[want], f.values);
      else if (want === 'request') { index = firstOption(f.options, o => has(R.del, o)); if (index === null) index = firstOption(f.options, o => has(R.optOut, o)); }
      else if (want === 'who') index = firstOption(f.options, o => has(R.self, o) && !has(R.agent, o));
      if (index !== null) steps.push({i: f.i, option: index});
      else if (f.required || want) { left.push('Pick one yourself: "' + label.slice(0, 90) + '"'); steps.push({i: f.i, mark: true}); }
      continue; }
    if (kind === 'file') { left.push('It wants a file uploaded ("' + label.slice(0, 60) + '"). If that is your ID, leave this form and press "Wants ID" in the dashboard.'); steps.push({i: f.i, mark: true}); continue; }
    const what = whatText(f);
    if (what === 'middle' || what === 'middle initial') { if (!f.filled && middle) steps.push({i: f.i, value: what === 'middle initial' ? middle[0] : middle}); continue; }
    if (what === 'body') { if (bodyBox !== null) continue; bodyBox = f.i; }
    if (what === 'date of birth' && V.birth && V.birth.iso) { const l = (f.label + ' ' + f.name).toLowerCase();
      if (!f.filled) steps.push({i: f.i, value: f.type === 'date' || has('yyyy-mm-dd', l) ? V.birth.iso : has('dd?[/.-]mm?', l) ? V.birth.dmy : has('mm?[/.-]dd?', l) ? V.birth.mdy : V[what]}); }
    else if (Object.prototype.hasOwnProperty.call(V, what) && V[what]) { if (!f.filled) steps.push({i: f.i, value: V[what]}); }
    else if (what === 'body') steps.push({i: f.i, mark: true});
    else if (f.required && !f.filled) { left.push('It insists on ' + (what || '"' + label.slice(0, 60) + '"') + ', which your letter never gave them. Fill it in only if you are willing to.'); steps.push({i: f.i, mark: true}); }
  }
  return [steps, left]; };
'''

# The bookmark's own part: work out which broker this page belongs to, fill it in, and show a small box saying what
# is left for you. Everything it shows is set as text, never as HTML, and it sends nothing anywhere.
PANEL_JS = r'''
const regDom = h => { const p = String(h).toLowerCase().replace(/^\.+|\.+$/g, '').split('.');
  return (p.length > 2 && p[p.length - 1].length === 2 && ['co', 'com', 'org', 'net', 'gov', 'ac'].indexOf(p[p.length - 2]) >= 0 ? p.slice(-3) : p.slice(-2)).join('.'); };
const bare = u => String(u || '').split(/[?#]/)[0].toLowerCase().replace(/\/+$/, '');
const here = bare(location.href), dom = regDom(location.hostname);
const score = e => (e.url && here.indexOf(bare(e.url)) === 0 ? 2 : 0) + (e.domains.indexOf(dom) >= 0 ? 1 : 0);
const scores = D.forms.map(score), best = Math.max.apply(null, [0].concat(scores));
const opened = D.opened && D.opened.ref && Date.now() / 1000 - D.opened.at < 10800 ? D.forms.filter(e => e.ref === D.opened.ref)[0] || null : null;
const matched = best > 0 && scores.filter(s => s === best).length === 1 ? D.forms[scores.indexOf(best)] : opened;
const old = document.getElementById('fdb-helper'); if (old) old.remove();
const host = document.createElement('div'); host.id = 'fdb-helper';
host.style.cssText = 'all:initial;position:fixed;top:12px;right:12px;z-index:2147483647';
const root = host.attachShadow({mode: 'open'}); document.documentElement.appendChild(host);
const el = (tag, css, text) => { const e = document.createElement(tag); if (css) e.style.cssText = css; if (text) e.textContent = text; return e; };
const run = entry => {
  let page; try { page = JSON.parse(collect()); } catch (e) { page = {fields: []}; }
  const V = Object.assign({}, D.values, {body: entry ? entry.body : ''});
  const r = plan(page.fields || [], V, D.middle);
  root.innerHTML = '';
  root.append(el('div', 'font:14px system-ui,Segoe UI,sans-serif;background:#fff;border:2px solid #1f5fd6;border-radius:10px;padding:10px 14px', 'Filling in...'));
  Promise.resolve((page.fields || []).length ? apply(r[0]) : 0).then(n => show(entry, page, r, n));
};
const show = (entry, page, r, n) => {
  (window.__fdbMissed || []).forEach(label => r[1].push('Pick one yourself: "' + label + '" (its list would not open for the helper)'));
  root.innerHTML = '';
  const box = el('div', 'font:14px/1.4 system-ui,Segoe UI,sans-serif;color:#16181d;background:#fff;border:2px solid #1f5fd6;border-radius:10px;padding:12px 14px;width:330px;max-height:80vh;overflow:auto;box-shadow:0 6px 24px rgba(0,0,0,.25)');
  const top = el('div', 'display:flex;align-items:center;gap:8px;margin-bottom:6px');
  top.append(el('b', 'flex:1', 'Data broker helper'));
  const x = el('button', 'border:0;background:none;font-size:18px;cursor:pointer', '×'); x.onclick = () => host.remove(); top.append(x);
  box.append(top);
  const which = el('select', 'width:100%;margin:2px 0 8px;font:inherit');
  which.append(el('option', '', entry ? 'Broker: ' + entry.company : 'Which broker is this? Pick one'));
  D.forms.forEach((e, k) => { const o = el('option', '', e.company + '  ' + e.ref); o.value = String(k); which.append(o); });
  which.onchange = () => { if (which.value !== '') run(D.forms[Number(which.value)]); };
  box.append(which);
  const say = (text, css) => box.append(el('div', 'margin:4px 0;' + (css || ''), text));
  if (!(page.fields || []).length) say('No form fields here yet. Click through to their request form, then click the bookmark again.' + (page.frames ? ' The form may be in a box from another site: fill that part in by hand.' : ''));
  else {
    say('Filled in ' + n + ' field' + (n === 1 ? '' : 's') + ' (outlined green).', 'color:#147a3d;font-weight:600');
    if (!entry) say('Pick the broker above to fill in the request text.', 'color:#a15c00');
    r[1].forEach(note => say('• ' + note, 'color:#a15c00'));
    if (page.captcha) say('• ' + page.captcha + ' check (outlined orange): that one is yours.', 'color:#a15c00');
    if (page.frames) say('• Part of this page is a box from another site: fill that in by hand.', 'color:#a15c00');
    say('Check it, press their submit button, then press "Submitted" in the dashboard.', 'color:#5d6472;margin-top:8px');
  }
  if (D.note) say(D.note, 'color:#5d6472;font-size:12px;margin-top:8px');
  root.append(box);
};
run(matched);
'''


def bookmark_patterns():
    """The patterns plan() reads a form with, for the bookmark's copy of it."""
    return {'asks': [list(pair) for pair in formcheck.ASKS], 'del': DELETE, 'optOut': OPT_OUT, 'requestType': REQUEST_TYPE,
            'self': SELF, 'agent': AGENT, 'who': WHO, 'freeText': FREE_TEXT, 'otherEmail': OTHER_EMAIL, 'attest': ATTEST, 'resident': RESIDENT, 'notForYou': NOT_FOR_YOU, 'notDelete': NOT_DELETE,
            'middle': MIDDLE, 'middleInitial': MIDDLE_INITIAL, 'lineTwo': LINE_TWO, 'nameWords': NAME_WORDS, 'first': FIRST, 'last': LAST, 'namePart': NAME_PART, 'company': COMPANY,
            'regions': sorted({n.lower().replace('.', '') for n in REGIONS} | {c.lower() for c in REGIONS.values()})}


def more_values(profile):
    """A street address, ZIP, phone number and date of birth, for the boxes that ask for them, if you saved them for forms."""
    return {'street address': profile.get('street', ''), 'postal code': profile.get('postcode', ''), 'phone number': profile.get('phone', ''),
            'date of birth': person.birthday_as(profile, 'local'),
            'birth': {how: person.birthday_as(profile, how) for how in ('iso', 'mdy', 'dmy')} if profile.get('birthday') else {}}


def birthday_for(field, profile):
    """Your date of birth the way this box wants it: a date picker takes 1980-04-23, and a box that shows its own
    pattern (MM/DD/YYYY, DD/MM/YYYY) gets that one; otherwise the way it is written where you live."""
    label = (field['label'] + ' ' + field['name']).lower()
    how = ('iso' if field['type'] == 'date' or re.search('yyyy-mm-dd', label) else 'dmy' if re.search('dd?[/.-]mm?', label)
           else 'mdy' if re.search('mm?[/.-]dd?', label) else 'local')
    return person.birthday_as(profile, how)


def bookmark_values(profile):
    profile = person.used_in(profile, 'forms')
    first, middle, last = name_parts(profile['name'])
    contact, others = form_emails(profile)
    return {'first': first, 'last': last, 'name': profile['name'], 'email': contact, 'other email': others[0] if others else '', 'known email': known_email(profile),
            'city': profile.get('city', ''), 'region': profile.get('region', ''), 'country': profile.get('country', ''), **more_values(profile),
            'names': {kind: place_names(profile.get(kind, ''), kind) for kind in ('city', 'region', 'country')}}, middle


def own_browser_queue(state):
    """The forms waiting for you, in the order to do them: the ones with a robot check first, as only you can do those."""
    waiting = [r for r in state['requests'].values() if records.form_waiting(r) and r['broker'] not in set(state.get('skip', []))]
    waiting.sort(key=lambda r: (not r.get('own_browser'), state['brokers'][r['broker']]['name'].lower()))
    return [{'ref': r['ref'], 'company': state['brokers'][r['broker']]['name'], 'url': formcheck.request_form(state, r),
             'domains': sorted(formcheck.their_domains(state['brokers'][r['broker']])), 'body': form_body(state['profile'], r['body']), 'own_browser': r.get('own_browser', '')}
            for r in waiting]


def form_opened(state, ref):
    """You opened this request's form from the dashboard: the browser button takes the page in front of you as its form,
    even where the form is on another company's site (a privacy-form service, a parent company)."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    state['form_opened'] = {'ref': request['ref'], 'at': int(clock.now())}
    return 'Opened the form of ' + state['brokers'][request['broker']]['name'] + '.'


def fill_data(state, note=''):
    """What filling a form in your own browser needs: your name, emails and place, and the request text for each form
    waiting, with the sites each belongs to."""
    values, middle = bookmark_values(state['profile'])
    forms = [{k: e[k] for k in ('ref', 'company', 'url', 'domains', 'body')} for e in own_browser_queue(state)]
    opened = state.get('form_opened') or {}
    return {'values': values, 'middle': middle, 'forms': forms, 'note': note, 'opened': opened if opened.get('ref') in {f['ref'] for f in forms} else {}}


def fill_code(data_expression):
    """The script that fills the page, given a JavaScript expression for its data."""
    return ('(()=>{const D=' + data_expression + ';const R=' + json.dumps(bookmark_patterns()) + ';const collect=()=>' + COLLECT.strip()
            + ';const apply=' + APPLY.strip() + ';' + PLAN_JS + PANEL_JS + '})()')


def bookmarklet(state):
    """The "Fill this form" bookmark: a javascript: link that fills a broker's form in your own browser. It holds your
    name, emails, place and the request text for each form waiting, and sends them nowhere; it only types them in."""
    count = len(own_browser_queue(state))
    data = fill_data(state, 'This bookmark holds ' + str(count) + ' form(s). A broker missing from the list? Drag a fresh bookmark from the dashboard.')
    return 'javascript:' + urllib.parse.quote(fill_code(json.dumps(data)), safe="()[]{};:,=!<>+*/'?&|.-_~$@")


def anti_bot(page):
    """Which robot check a page has, if any: those refuse a browser that a program drives, whoever clicks them."""
    if page.get('captcha'):
        return page['captcha']
    return 'robot check' if re.search(CHALLENGE, page.get('text') or '', re.IGNORECASE) else ''


def leave_for_own_browser(state, request, reason):
    request['own_browser'] = reason
    records.log(request, 'Its form has a ' + reason + ' check, which refuses the helper\'s browser: left for your own browser (dashboard, Form Submission Tool).')


class FormBrowser(browser.Browser):
    """A visible browser window that you work in. A page's own pop-up questions are left for you to answer."""

    def heard(self, event):
        if 'method' in event:
            self.events.append(event['method'])

    def run(self, expression, wait=15):
        got = self.call('Runtime.evaluate', {'expression': expression, 'returnByValue': True, 'awaitPromise': True}, tab=True, wait=wait)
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


def fill_page(window, state, request, ask=prompts.read_prompt, page=None):
    """Fill in the page the window shows now. Returns a few lines to tell you what happened."""
    broker, profile = state['brokers'][request['broker']], state['profile']
    page = page or window.read_fields()
    url = page.get('url', '')
    host = (urllib.parse.urlsplit(url).hostname or '')
    if not page.get('fields'):
        hint = ' The form may be inside a box from another site; fill that part in by hand.' if page.get('frames') else ''
        return ['No form fields on this page yet. If it is their privacy page, click through to the request form, then press Enter.' + hint]
    if not formcheck.form_host_allowed(url, broker, request.get('form_url', '')):
        if not ask('This page is on ' + host + ', which is not ' + broker['name'] + '\'s own site or a known privacy form service. Fill in your details here anyway? [y/N] ').strip().lower().startswith('y'):
            return ['Nothing was filled in on ' + host + '.']
    steps, left = plan(page['fields'], profile, form_body(profile, request['body']))
    filled = window.run(APPLY + '(' + json.dumps(steps) + ')', wait=60) or 0
    missed = window.run('window.__fdbMissed || []')
    left += ['Pick one yourself: "' + str(label) + '" (its list would not open for the helper)' for label in (missed if isinstance(missed, list) else [])]
    lines = ['Filled in ' + str(filled) + ' field' + 's' * (filled != 1) + ' (outlined green).']
    lines += ['  - ' + note for note in left]
    if page.get('captcha'):
        lines.append('  - There is a CAPTCHA (outlined orange): that one is yours.')
    if page.get('frames'):
        lines.append('  - Part of this page is a box from another site; the helper cannot fill that in. Check it.')
    return lines


CHOICES = ('\n  [d] I submitted it      [Enter] fill this page again (after "Next", or once you reach the form)'
           '\n  [s] skip for now       [n] it demands ID: carry on without the form       [q] stop'
           '\n  [r] it is only for residents of somewhere you do not live: carry on without the form\n> ')


def fill_forms(state, limit=10, match='', ask=prompts.read_prompt, window_class=FormBrowser):
    """Go through the forms waiting for you, one at a time. Returns the references you submitted."""
    person.need_profile(state)
    tracker.prepare_forms(state, limit, match)
    matching = [r for r in state['requests'].values() if records.form_waiting(r)
                and (not match or match.lower() in state['brokers'][r['broker']]['name'].lower())]
    waiting = [r for r in matching if not r.get('own_browser')][:max(0, limit)]
    yours = len([r for r in matching if r.get('own_browser')])
    if yours:
        print(str(yours) + ' form' + 's' * (yours != 1) + ' with a robot check wait for your own browser: open the dashboard, "Form Submission Tool".')
    if not waiting:
        print('No forms are waiting for the helper.' + ('' if yours else ' Brokers that only take a form show up here after "letters", "forms" or "auto".'))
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
            tried = False
            while True:
                page = window.read_fields()
                reason = '' if tried else anti_bot(page)
                if reason:
                    print('This page has a ' + reason + ' check. Those refuse a browser that a program drives, however you click them,\n'
                          'so this one is for your own browser: the dashboard lists it under "Form Submission Tool".')
                    choice = ask('  [Enter] leave it for your own browser      [t] try here anyway      [q] stop\n> ').strip().lower()
                    if choice == 'q':
                        return submitted
                    if choice != 't':
                        leave_for_own_browser(state, request, reason)
                        storage.save(state)
                        break
                    tried = True
                print('\n'.join(fill_page(window, state, request, ask, page)))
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
                if choice == 'r':
                    try:
                        result = tracker.form_not_for_me(state, request['ref'])
                    except errors.Oops as said:
                        print(str(said))
                        break
                    storage.save(state)
                    print(result['meaning'])
                    break
                if choice == 's':
                    break
                if choice == 'q':
                    return submitted
    return submitted
