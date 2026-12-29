"""The letters: first requests, reminders, answers to excuses and the final notice."""

from . import clock, errors, laws, person, rounds


def postal(profile):
    town = ' '.join(part for part in (profile.get('region', ''), profile.get('postcode', '')) if part)
    return ', '.join(part for part in (profile.get('street', ''), profile.get('city', ''), town, profile.get('country', '')) if part)


def details(profile):
    """The details a letter gives: only the ones you chose to put in letters (person.uses). Your street address, phone
    number and advertising ID are never among them: those go only to a broker that asks (tracker.send_it)."""
    profile = person.used_in(profile, 'letters')
    emails = person.lookup_emails(profile)
    lines = ['  Full legal name: ' + profile['name'], '  Email address: ' + emails[0]] + ['  Other email address: ' + address for address in emails[1:]]
    place = postal({**profile, 'street': ''})
    if place:
        lines.append('  Location (no street address): ' + place)
    return lines + ['  Date of birth: ' + person.birthday_as(profile)] if profile.get('birthday') else lines


def where(profile):
    return ', '.join(profile[key] for key in ('city', 'region', 'country') if profile.get(key))


BROKER_ASK = 'This request covers all records you hold about me, not just a single listing. Please locate only records matching me and the details below; do not affect people who share my name. Delete matching personal information, opt me out of its sale or sharing, and keep only the minimum suppression record needed to prevent re-listing. If you hold no matching record, please confirm that.'


def first_letter(profile, broker, law, ref):
    subject = laws.LAW_NAME[law] + ' from ' + profile['name'] + ' [' + ref + ']'
    body = '\n\n'.join([
        'To the privacy contact at ' + broker['name'] + ',',
        'I am ' + profile['name'] + '. This is my own request about my own personal information.',
        laws.LAW_TEXT[law],
        BROKER_ASK,
        'Details, provided only so that you can locate my records:\n' + '\n'.join(details(profile)),
        *filter(None, [person.reply_only_note(profile)]),
        'Please reply to this address with confirmation of the action taken and the date it was completed, or the specific reason any part of this request is declined. Please do not use these details for any purpose other than processing this request.',
        'Reference ' + ref + '.',
        profile['name'],
    ])
    return subject, body


def reminder_letter(profile, broker, law, request, form=False):
    """It stands on its own, for whoever reads it may never have seen the first letter: what you ask, and the details to
    look you up by. A form is given your details for forms instead (form_message)."""
    return 'Re: ' + request['subject'], '\n\n'.join([
        'To the privacy contact at ' + broker['name'] + ',',
        'I sent you a privacy request on ' + clock.day(request['sent_at']) + ' (reference ' + request['ref'] + ')'
        + (' and have not had an answer.' if request['state'] == 'sent' else '. You replied, but you have not confirmed that it was carried out.'),
        'I am asking you to delete the personal information you hold about me, and to stop selling or sharing it. Everything you need is below, so you do not have to look for my first request.',
        *([] if form else ['Details, provided only so that you can locate my records:\n' + '\n'.join(details(profile))]),
        'A short reply is enough, to tell me that it is done or that you hold nothing on me. If someone else handles these requests, please pass this on to them. Please follow your own privacy policy in handling this request.',
        *([] if form else filter(None, [person.reply_only_note(profile)])),
        profile['name'],
    ])


STREET_IS, PHONE_IS = 'My postal address is {street}.', 'My phone number is {phone}.'
ANSWERS = {
    'use_form': 'You have directed this request to your web form or portal. I made it in writing to this address, which you publish for privacy matters. Please act on it using the details in my original request and the information you hold. If you will not accept a request by email, reply stating the legal requirement you rely on.',
    'wants_id': 'You have asked for an identity document. I do not agree to send one. Please verify this request from the details already provided and the information you hold. At the least, act on it as a request to stop publishing, selling and sharing the personal information that matches those details; that part discloses nothing to the requester. If you will not act without a document, reply stating the specific legal requirement you rely on.',
    'not_resident': 'You have directed this request to your web form, but that form accepts requests only from residents of certain states, and I am not one of them. I made this request in writing to the address you publish for privacy matters. Please act on it using the details in my original request and the information you hold. At the least, please stop selling and sharing my personal information. If you will not act on it, reply saying so.',
    'form_broken': 'You have directed this request to your web form, but I tried it and it would not submit. I made this request in writing to the address you publish for privacy matters. Please act on it using the details in my original request and the information you hold. If you will not act on it, reply saying so.',
    'site_blocked': 'You have directed this request to your web form, but your website blocks me, so I cannot reach it. I made this request in writing to the address you publish for privacy matters. Please act on it using the details in my original request and the information you hold. If you will not act on it, reply saying so.',
    'no_work': 'You have asked where I work, or for a work email address. I do not agree to share that. Please search with the details in my original request and act on what you find. If they match nothing you hold, please reply saying so. Please follow your own privacy policy in handling this request.',
    'no_ad_id': 'You have asked for the advertising ID of my device. I do not agree to share it. Please search with the details in my original request and act on what you find. If they match nothing you hold, please reply saying so. Please follow your own privacy policy in handling this request.',
    'gives_ad_id': 'You have asked for the advertising ID of my device. It is {ad_id}. I give it only so that you can find and delete the records tied to it. Please do not add it to your records, link it to my name or email address, or share it. Please act on my original request for every record you hold under it, and confirm when it is done. Please follow your own privacy policy in handling this request.',
    **{'gives_' + kind: 'You have asked for more details to find my records. ' + given + ' I give this only so that you can find and delete my records. Please do not add it to your records, and do not use it for anything else or share it. If you asked for anything more, the details in this letter and in my original request are all I am providing. Please follow your own privacy policy in handling this request.'
       for kind, given in (('street', STREET_IS), ('phone', PHONE_IS), ('street_phone', STREET_IS + ' ' + PHONE_IS))},
    'wants_details': 'Please act on my request using the details in my original request and the information you already hold. If you need more information, please offer a way to proceed without it. If you found no matching record, a brief confirmation is enough. Please follow your own privacy policy in handling this request.',
    'refused': 'You have declined this request. Please act on it at least as a request to stop publishing, selling and sharing the personal information that matches the details I provided. If you will not, reply stating the specific legal requirement you rely on.',
}
# Answers in words this tool no longer sends: brokers still quote them back (see replies.our_letters).
OLD_ANSWERS = ('You have asked for more details. The details in my original request are the ones I am providing. Please act on them, or reply stating which single further detail is strictly necessary and why.',
               'Please act on it now and confirm the action taken and the date, or state the specific reason any part is declined. If you hold no record matching the details in that request, a reply saying so settles it.')
CCPA_OPT_OUT = 'California\'s regulations (11 CCR section 7026) do not allow a business to require a verifiable consumer request for an opt-out of sale or sharing.'


NO_ADDRESS = ('You have asked for my full street address. I do not agree to give it. Please act on this request using the details in my original request, '
              'and remove any record that matches them. If you cannot act on it without a street address, reply saying so.')


def answer_letter(profile, broker, law, request, kind, address=False):
    """`address`: what they ask for is your street address, which you chose not to put in letters, so the answer says no to that."""
    given, mine = ANSWERS[kind], person.used_in(profile, 'letters')
    for key, value in (('ad_id', mine.get('ad_id', '')), ('street', postal(mine)), ('phone', mine.get('phone', ''))):
        given = given.replace('{' + key + '}', value)
    if kind == 'wants_details' and any(answer.startswith('gives_') for answer in request['answers']):
        given = given.replace('in my original request', 'in my earlier letters')
    parts = ['To the privacy contact at ' + broker['name'] + ',', '', 'This concerns my privacy request ' + request['ref'] + ' of ' + clock.day(request['sent_at']) + '.', '', NO_ADDRESS if address else given]
    if law == 'ccpa' and kind in ('wants_id', 'refused'):
        parts += ['', CCPA_OPT_OUT]
    return 'Re: ' + request['subject'], '\n'.join(parts + ['', profile['name']])


def partial_letter(profile, broker, request, kind, missing):
    """Asks once about what an answer left out: the addresses it did not name, or, after a search by one email address
    only (kind 'one_email'), everything else the first letter gave. It gives nothing the first letter did not."""
    those = ' and '.join(missing) if len(missing) < 3 else ', '.join(missing[:-1]) + ' and ' + missing[-1]
    one = len(missing) == 1
    if kind == 'one_email':
        text = ('You said you found nothing under an email address. My request also gave my full name, ' + profile['name'] + ', and ' + ('this email address: ' if one else 'these email addresses: ') + those + '. '
                + ('The address I am writing from is one I use only for privacy requests, so a search by it alone will not find my records. ' if profile.get('reply_only') else '')
                + 'Please search by all the details in my request and act on any record that matches me. If you have already done so, or still find nothing, a reply saying so settles it.')
    else:
        text = ('You ' + {'done': 'confirmed that my request was carried out', 'no_record': 'said you hold no record'}[kind] + ' for some of the email addresses I gave you, but did not mention '
                + ('this one: ' if one else 'these: ') + those + '. Please apply my request to ' + ('that address' if one else 'those addresses')
                + ' too and confirm it. If you have already done so, or hold nothing under ' + ('it' if one else 'them') + ', a reply saying so settles it.')
    return 'Re: ' + request['subject'], '\n\n'.join([
        'To the privacy contact at ' + broker['name'] + ',',
        'Thank you for your reply to my privacy request ' + request['ref'] + ' of ' + clock.day(request['sent_at']) + '.', text, profile['name']])


DECLINED = 'You have declined it again.'
FORM_AGAIN = 'You have again directed it to a web form that does not accept requests from where I live.'


def final_notice(profile, broker, law, request, why=DECLINED):
    regulator = laws.REGULATOR[law][0]
    if not regulator:
        raise errors.Oops(laws.REGULATOR[law][1])
    deadline = clock.day(clock.now() + laws.NOTICE_DAYS * clock.DAY)
    return 'Re: ' + request['subject'], '\n\n'.join([
        'To the privacy contact at ' + broker['name'] + ',',
        'This concerns my privacy request ' + request['ref'] + ' of ' + clock.day(request['sent_at']) + '. ' + why,
        'I would like to settle this with you directly. Please act on the request, or reply with a way to verify it that I can complete by email, by ' + deadline + '.',
        'If the request is still refused after that date, I will file a complaint about this refusal with ' + regulator + ' and will include this request and your replies.',
        'If you hold no record matching the details I provided, a reply saying so settles this request.',
        profile['name'],
    ])


FORM_ASK = 'Please delete all personal information you hold about me, and opt me out of its sale, sharing and use for targeted ads.'
US_REQUEST = ' deletion and opt-out request'  # how the name of every US state's law goes on, in laws.LAW_NAME


def who_i_am(profile, reply_to=True):
    """Your name, the addresses brokers know you by and where to reply: only what you chose to use in forms."""
    mine = person.used_in(profile, 'forms')
    contact = mine['email']
    known = [address for address in person.lookup_emails(mine) if not (mine.get('reply_only') and address.lower() == contact.lower())]
    lines = ['Name: ' + mine['name']]
    if known:
        lines.append(('My email addresses, please search for each one: ' if len(known) > 1 else 'My email address: ') + ', '.join(known))
    if not reply_to:
        pass
    elif mine.get('reply_only'):
        lines.append('Reply to: ' + contact + " (only for privacy requests, please don't add it to my records)")
    elif len(known) > 1:
        lines.append('Reply to: ' + contact)
    return '\n'.join(lines)


def form_text(profile, law, ref, reply_to=True):
    """What goes in a form's message box: short and plain, with your name and every address together, so they see one
    person. A US state's law is named, not quoted; elsewhere the request keeps that law's own words."""
    name = laws.LAW_NAME[law]
    if law in ('us_other', 'policy'):
        ask, rule = FORM_ASK, 'any privacy law that applies'
    elif US_REQUEST in name:
        ask, rule = FORM_ASK, 'the ' * ('Act' in name) + name.replace(US_REQUEST, '')
    else:
        ask, rule = laws.LAW_TEXT[law], ''
    end = 'Please ' + ('follow your own privacy policy and ' + rule + ', and ') * bool(rule) + 'tell me when this is done or if you hold nothing about me.'
    return ask + '\n\n' + who_i_am(profile, reply_to) + '\n\n' + end + ' Reference ' + ref + '.'


def a_letter(request):
    return request['body'].startswith('To the privacy contact at ')


def form_message(profile, request, reply_to=True):
    """The message for a form still waiting, written from your details as they are now. A reminder that goes by form keeps its own words.
    reply_to is off where the form gets the address brokers know: a mailbox made for these requests is not named there.
    A broker that wants one form per email address gets only the one its form is for."""
    profile = rounds.only(profile, request)
    return request['body'] + '\n\n' + who_i_am(profile, reply_to) if a_letter(request) else form_text(profile, request['law'], request['ref'], reply_to)


ID_WALL = 'Your web form will not accept this request without a government identity document, which I do not agree to provide. This letter is my request, made in writing to the address you publish for privacy matters.'


NOT_RESIDENT = 'Your web form accepts requests only from residents of certain states, and I am not one of them. This letter is my request, made in writing to the address you publish for privacy matters.'


FORM_BROKEN = 'I tried to use your web form for this request, but it would not submit. This letter is my request, made in writing to the address you publish for privacy matters.'


SITE_BLOCKED = 'Your website blocks me, so I cannot reach your web form. This letter is my request, made in writing to the address you publish for privacy matters.'


def with_id_wall(body, ref, why=ID_WALL):
    """A first letter that goes by email because the broker's form demanded ID (or was not for you) says why, just
    before its reference."""
    return body.replace('\n\nReference ' + ref + '.', '\n\n' + why + '\n\nReference ' + ref + '.')
