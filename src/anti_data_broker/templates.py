"""The letters: first requests, reminders, answers to excuses and the final notice."""

from . import clock, errors, laws, person


def details(profile):
    """The details a letter gives: only the ones you chose to put in letters (person.uses)."""
    profile = person.used_in(profile, 'letters')
    emails = person.lookup_emails(profile)
    lines = ['  Full legal name: ' + profile['name'], '  Email address: ' + emails[0]] + ['  Other email address: ' + address for address in emails[1:]]
    town = ' '.join(part for part in (profile.get('region', ''), profile.get('postcode', '')) if part)
    place = ', '.join(part for part in (profile.get('street', ''), profile.get('city', ''), town, profile.get('country', '')) if part)
    if place:
        lines.append(('  Postal address: ' if profile.get('street') else '  Location (no street address): ') + place)
    lines += ['  Phone number: ' + profile['phone']] if profile.get('phone') else []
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


def reminder_letter(profile, broker, law, request):
    return 'Re: ' + request['subject'], '\n\n'.join([
        'To the privacy contact at ' + broker['name'] + ',',
        'I sent you a privacy request on ' + clock.day(request['sent_at']) + ' (reference ' + request['ref'] + '). That was ' + str(max(1, (clock.now() - request['sent_at']) // clock.DAY)) + ' days ago' + (' and I have no answer.' if request['state'] == 'sent' else ', and you have not confirmed that it was carried out.'),
        'Please act on it now and confirm the action taken and the date, or state the specific reason any part is declined. If you hold no record matching the details in that request, a reply saying so settles it.',
        profile['name'],
    ])


ANSWERS = {
    'use_form': 'You have directed this request to your web form or portal. I made it in writing to this address, which you publish for privacy matters. Please act on it using the details in my original request and the information you hold. If you will not accept a request by email, reply stating the legal requirement you rely on.',
    'wants_id': 'You have asked for an identity document. I do not agree to send one. Please verify this request from the details already provided and the information you hold. At the least, act on it as a request to stop publishing, selling and sharing the personal information that matches those details; that part discloses nothing to the requester. If you will not act without a document, reply stating the specific legal requirement you rely on.',
    'not_resident': 'You have directed this request to your web form, but that form accepts requests only from residents of certain states, and I am not one of them. I made this request in writing to the address you publish for privacy matters. Please act on it using the details in my original request and the information you hold. At the least, please stop selling and sharing my personal information. If you will not act on it, reply saying so.',
    'form_broken': 'You have directed this request to your web form, but I tried it and it would not submit. I made this request in writing to the address you publish for privacy matters. Please act on it using the details in my original request and the information you hold. If you will not act on it, reply saying so.',
    'site_blocked': 'You have directed this request to your web form, but your website blocks me, so I cannot reach it. I made this request in writing to the address you publish for privacy matters. Please act on it using the details in my original request and the information you hold. If you will not act on it, reply saying so.',
    'wants_details': 'You have asked for more details. The details in my original request are the ones I am providing. Please act on them, or reply stating which single further detail is strictly necessary and why.',
    'refused': 'You have declined this request. Please act on it at least as a request to stop publishing, selling and sharing the personal information that matches the details I provided. If you will not, reply stating the specific legal requirement you rely on.',
}
CCPA_OPT_OUT = 'California\'s regulations (11 CCR section 7026) do not allow a business to require a verifiable consumer request for an opt-out of sale or sharing.'


def answer_letter(profile, broker, law, request, kind):
    parts = ['To the privacy contact at ' + broker['name'] + ',', '', 'This concerns my privacy request ' + request['ref'] + ' of ' + clock.day(request['sent_at']) + '.', '', ANSWERS[kind]]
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


def final_notice(profile, broker, law, request):
    regulator = laws.REGULATOR[law][0]
    if not regulator:
        raise errors.Oops(laws.REGULATOR[law][1])
    deadline = clock.day(clock.now() + laws.NOTICE_DAYS * clock.DAY)
    return 'Re: ' + request['subject'], '\n\n'.join([
        'To the privacy contact at ' + broker['name'] + ',',
        'This concerns my privacy request ' + request['ref'] + ' of ' + clock.day(request['sent_at']) + '. You have declined it again.',
        'I would like to settle this with you directly. Please act on the request, or reply with a way to verify it that I can complete by email, by ' + deadline + '.',
        'If the request is still refused after that date, I will file a complaint about this refusal with ' + regulator + ' and will include this request and your replies.',
        'If you hold no record matching the details I provided, a reply saying so settles this request.',
        profile['name'],
    ])


def form_text(profile, law, ref):
    return laws.LAW_TEXT[law] + ' Please locate only records matching me; do not affect people who share my name. Reference ' + ref + '. ' + profile['name']


ID_WALL = 'Your web form will not accept this request without a government identity document, which I do not agree to provide. This letter is my request, made in writing to the address you publish for privacy matters.'


NOT_RESIDENT = 'Your web form accepts requests only from residents of certain states, and I am not one of them. This letter is my request, made in writing to the address you publish for privacy matters.'


FORM_BROKEN = 'I tried to use your web form for this request, but it would not submit. This letter is my request, made in writing to the address you publish for privacy matters.'


SITE_BLOCKED = 'Your website blocks me, so I cannot reach your web form. This letter is my request, made in writing to the address you publish for privacy matters.'


def with_id_wall(body, ref, why=ID_WALL):
    """A first letter that goes by email because the broker's form demanded ID (or was not for you) says why, just
    before its reference."""
    return body.replace('\n\nReference ' + ref + '.', '\n\n' + why + '\n\nReference ' + ref + '.')
