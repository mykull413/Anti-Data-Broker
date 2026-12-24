"""Problems found ahead of you, and the "Something's wrong" choices: a bounced letter's better address, warnings
from a form's page, a form that does not work, a site that blocks you, and a broker that has nothing on you."""

import contextlib
import copy
import io
import urllib.error
from unittest import mock

from anti_data_broker import cli, clock, dashboard, errors, formcheck, formwatch, history, inbound, keep, records, replies, report, storage, templates, tracker

from .support import FdbCase


class ProblemsTest(FdbCase):

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(list(argv))
        return code, out.getvalue()

    def bounced(self, page='https://www.broker1.example.com/privacy-request'):
        request = self.sent_request()
        self.state['brokers'][request['broker']]['rights_url'] = page
        replies.read_reply(self.state, request['ref'], 'Mail delivery failed: user unknown. The address could not be found.')
        return self.state['requests'][request['ref']]

    def test_after_a_bounce_their_website_is_read_for_a_privacy_address(self):
        request = self.bounced()
        broker = self.state['brokers'][request['broker']]
        self.assertEqual(request['bounced_to'], broker['email'])
        page = ('<p>Questions? <a href="mailto:sales@broker1.example.com">sales@broker1.example.com</a>, '
                + broker['email'] + ', privacy@' + 'elsewhere.example.net, <a href="mailto:dsr@broker1.example.com">dsr@broker1.example.com</a>, '
                'info@broker1.example.com</p>')
        read = []
        found = formwatch.find_better_addresses(self.state, read=lambda url, whose: read.append(url) or page)
        self.assertEqual([f['address'] for f in found], ['dsr@broker1.example.com'], 'a privacy one, on their own domain, never the dead one')
        self.assertEqual(request['better_address'], 'dsr@broker1.example.com')
        self.assertEqual(formwatch.find_better_addresses(self.state, read=lambda url, whose: page), [], 'looked at once')
        # Write again to it: the letter goes there, and the offer is gone.
        tracker.write_again(self.state, request['ref'], request['better_address'])
        self.assertEqual([i['to'] for i in records.unsent(self.state)], ['dsr@broker1.example.com'])
        self.assertNotIn('better_address', request)
        self.assertEqual(dashboard.warned(self.state, request['ref'])['better'], '')

    def test_one_you_closed_before_anything_went_is_not_written_to_the_next_day(self):
        self.person()
        request, start = tracker.prepare(self.state, 1)[0], clock.now()
        tracker.not_listed(self.state, request['ref'])
        self.assertEqual((request['state'], request['sent_at']), ('no_record', 0))
        again = lambda: request['broker'] in [r['broker'] for r in tracker.prepare(copy.deepcopy(self.state), 500)]
        for days, written in ((1, False), (170, False), (182, True)):
            with mock.patch.object(clock, 'now', return_value=start + days * clock.DAY):
                self.assertEqual(again(), written, days)
        request['sent_at'] = start - 100 * clock.DAY  # where something went, the days count from then
        with mock.patch.object(clock, 'now', return_value=start + 90 * clock.DAY):
            self.assertTrue(again())

    def test_how_things_stand_with_one_that_cannot_be_reached(self):
        old, new = 'privacy@' + 'x.example.org', 'dsr@' + 'x.example.org'
        for want, row in (('look', {'state': 'bounced', 'to': old, 'dead': old, 'dead_all': {old: ''}}),
                          ('new', {'state': 'bounced', 'to': old, 'dead': old, 'dead_all': {old: ''}, 'better': new}),
                          ('new', {'state': 'bounced', 'to': new, 'dead': '', 'dead_all': {old: ''}}),  # you saved another address
                          ('look', {'state': 'bounced', 'to': '', 'dead': '', 'dead_all': {old: ''}}),
                          ('end', {'state': 'unreachable', 'to': old, 'dead_all': {}}), ('', {'state': 'sent', 'to': old}), ('', {'state': 'ignored', 'to': old})):
            self.assertEqual(dashboard.reach(row), want, row)

    def test_a_bounce_is_a_dead_address_unless_they_have_a_real_form(self):
        self.assertEqual(self.bounced()['state'], 'form', 'a form is known')

    def test_a_privacy_policy_is_not_a_form_to_fill_in_after_a_bounce(self):
        policy = 'https://docs.broker1.example.com/trust/privacy'
        request = self.bounced(policy)
        self.assertEqual((request['state'], request.get('via')), ('bounced', None))
        page = '<p>Write to <a href="mailto:dsr@broker1.example.com">us</a>.</p>'
        self.assertEqual(formcheck.find_forms_in_policies(self.state, read=lambda url, whose: page), [])
        formwatch.find_better_addresses(self.state, read=lambda url, whose: page)
        self.assertEqual(request['state'], 'bounced')
        storage.save(self.state)
        row = next(r for r in dashboard.snapshot()['requests'] if r['ref'] == request['ref'])
        self.assertEqual((row['status'], row['form_waiting']), ("Can't Be Reached (New Address Found)", False))
        self.assertEqual(next(b['kind'] for b in dashboard.snapshot()['all_brokers'] if b['ref'] == request['ref']), 'new_address')
        self.assertIn('dsr@broker1.example.com', row['note'])
        self.assertIn('again', row['can'])
        # One an older version put among the forms is put right, once its policy was read and named none.
        request.update(state='form', via='form')
        formcheck.find_forms_in_policies(self.state, read=lambda url, whose: page)
        self.assertEqual((request['state'], request.get('via')), ('bounced', None))
        # Where they sent you to a form themselves, it stays one.
        request.update(state='form', via='form')
        request['log'].append('2026-12-18  Reply: use_form.')
        formcheck.find_forms_in_policies(self.state, read=lambda url, whose: page)
        self.assertEqual(request['state'], 'form')

    def test_a_form_found_in_their_policy_after_a_bounce_is_one_to_fill_in(self):
        request = self.bounced('https://www.broker1.example.com/privacy-policy')
        self.assertEqual(request['state'], 'bounced')
        page = '<a href="https://www.broker1.example.com/opt-out-request">Submit a privacy request form</a>'
        found = formcheck.find_forms_in_policies(self.state, read=lambda url, whose: page)
        self.assertEqual([f['form'] for f in found], ['https://www.broker1.example.com/opt-out-request'])
        self.assertEqual((request['state'], request['via']), ('form', 'form'))
        self.assertIn(request['ref'], request['body'])

    ASKS_FOR_FORM = ('To verify the email addresses you listed, please submit a separate\nrequest for each address at\nhttps://privacyrequest.broker1.example.com/remove [1] '
                     'and complete the\nemail verification step for each one. If you have trouble receiving a verification code, please reply here.')

    def test_mail_that_sends_you_to_their_form_is_not_a_confirm_your_email(self):
        request = self.sent_request()
        self.assertEqual(replies.classify(self.ASKS_FOR_FORM), 'click_link', 'what misled it')
        self.assertEqual(replies.read_reply(self.state, request['ref'], self.ASKS_FOR_FORM)['kind'], 'use_form')
        self.assertEqual((request['state'], request['form_url']), ('form', 'https://privacyrequest.broker1.example.com/remove'))

    def test_a_real_confirm_link_still_is_one(self):
        for text in ('Please click the link to verify your email: https://www.broker1.example.com/verify?t=1',
                     self.ASKS_FOR_FORM + ' Or confirm it here: https://www.broker1.example.com/confirm?t=1',
                     self.ASKS_FOR_FORM.replace('broker1.example.com', 'elsewhere.example.net')):
            request = self.sent_request()
            self.assertEqual(replies.read_reply(self.state, request['ref'], text)['kind'], 'click_link', text)
        request = self.sent_request()
        request['log'].append('2026-12-18  Form submitted. They have until 2027-02-01.')
        self.assertEqual(replies.read_reply(self.state, request['ref'], self.ASKS_FOR_FORM)['kind'], 'click_link', 'the form went in: this is about it')

    PORTAL = ('To delete your personal information, please submit your request through our online portal: %s To learn more, please review '
              'our privacy policy: https://www.broker1.example.com/privacy-policy')

    def test_a_form_at_a_privacy_form_service_beats_their_policy(self):
        portal = 'https://broker1.bigidprivacy.cloud/consumer/#/AbC123/1'
        request = self.sent_request()
        replies.read_reply(self.state, request['ref'], self.PORTAL % portal)
        self.assertEqual((request['form_url'], request.get('named_form')), (portal, None), 'with the part after "#", which is the page itself')
        page = '<p>Submit a request in our <a href="' + portal + '">privacy portal</a> or read <a href="/privacy-policy#top">this</a>.</p>'
        self.assertEqual(formcheck.form_on_page(page, 'https://www.broker1.example.com/privacy-policy', self.state['brokers'][request['broker']]), portal)

    def test_a_form_on_an_unknown_site_is_shown_and_not_taken_for_theirs(self):
        request = self.sent_request()
        self.state['brokers'][request['broker']]['rights_url'] = 'https://www.broker1.example.com/privacy-policy'
        other = 'https://forms.elsewhere.example.net/r/12'
        found = replies.read_reply(self.state, request['ref'], self.PORTAL % other)
        self.assertIn(other, found['meaning'])
        self.assertEqual((request.get('form_url'), request['named_form']), (None, other))
        self.assertEqual((dashboard.warned(self.state, request['ref'])['named'], dashboard.warned(self.state, request['ref'])['warnings']), (other, []))
        self.assertTrue(dashboard.warned(self.state, request['ref'])['named_first'], 'all there is of their own is a policy')
        request['form_url'] = 'https://www.broker1.example.com/privacy-request'
        self.assertFalse(dashboard.warned(self.state, request['ref'])['named_first'], 'their own form stays the main one')
        request.pop('form_url')
        request.pop('named_form')
        self.assertIn('privacy policy, not a form', dashboard.warned(self.state, request['ref'])['warnings'][0])
        for link in ('https://optout.networkadvertising.org/', 'https://www.linkedin.com/company/x', 'https://forms.elsewhere.example.net/unsubscribe'):
            request = self.sent_request()
            replies.read_reply(self.state, request['ref'], self.PORTAL % link)
            self.assertNotIn('named_form', request, link)

    def test_a_link_with_only_its_words_in_the_mail_counts_by_those_words(self):
        request = self.sent_request()
        other = 'https://forms.elsewhere.example.net/r/12'
        replies.read_reply(self.state, request['ref'], 'We cannot take requests by email. Please complete our web form to delete your data.',
                           links=[('https://www.elsewhere.example.net/', 'Our website'), (other, 'Privacy Request Form')])
        self.assertEqual(request['named_form'], other)

    def test_a_reply_read_before_the_rules_got_better_is_read_again_once(self):
        request = self.sent_request()
        self.state['brokers'][request['broker']]['rights_url'] = 'https://www.broker1.example.com/privacy-policy'
        portal = 'https://broker1.bigidprivacy.cloud/consumer/#/AbC123/1'
        raw = ('From: privacy@broker1.example.com\nSubject: Re: ' + request['ref'] + '\nMessage-ID: <m2@broker1.example.com>\n\n' + self.PORTAL % portal).encode()
        keep.keep(self.state, request['ref'], raw, ident='<m2@broker1.example.com>', kind='use_form', how='domain')
        request.update(state='form', via='form')
        self.assertEqual([f['form'] for f in inbound.read_forms_again(self.state)], [portal])
        self.assertEqual(request['form_url'], portal)
        request.pop('form_url')
        self.assertEqual(inbound.read_forms_again(self.state), [])

    OPT_OUT = ('To stop seeing ads based on this data, please click the button below.\n\nYou get this mail because we received your address in an opt-out request made on '
               'https://www.broker1.example.com/opt-out. If you did not make this request, ignore this mail. If you did, please click the button below to complete the process.')
    OPT_OUT_LINK = 'https://api.broker1.example.com/run?at=7&id=abc'

    def test_a_mail_that_finishes_an_opt_out_waits_for_your_click(self):
        for before in ('form', 'sent'):
            request = self.sent_request()
            request.update(state=before, via='form')
            links = [('https://www.broker1.example.com/opt-out', 'https://www.broker1.example.com/opt-out'), (self.OPT_OUT_LINK, 'Click to opt out')]
            found = replies.read_reply(self.state, request['ref'], self.OPT_OUT, links=links)
            self.assertEqual((found['kind'], request['state'], request['verify_link']), ('click_link', 'verify_email', self.OPT_OUT_LINK))
            self.assertIn('not a deletion', found['meaning'])
            storage.save(self.state)
            self.assertEqual([c['opt_out'] for c in dashboard.snapshot()['confirms'] if c['ref'] == request['ref']], [True])
            tracker.email_confirmed(self.state, request['ref'])
            self.assertEqual((request['state'], 'verify_opt_out' in request), ('sent', False), 'an opt-out never closes the request')
            self.state['requests'].clear()

    def test_the_opt_out_link_is_not_shown_when_it_goes_elsewhere(self):
        request = self.sent_request()
        replies.read_reply(self.state, request['ref'], self.OPT_OUT, links=[('https://track.elsewhere.example.net/x', 'Click to opt out')])
        self.assertEqual((request['state'], request['verify_link']), ('verify_email', ''))

    def test_adverts_and_other_answers_are_not_an_opt_out_to_finish(self):
        for text in ('Big sale! Click the button below to complete your purchase. To opt out of these emails, use the link below.',
                     'We received your request. You can opt out of ads in your browser settings.',
                     'To opt out of our marketing emails, click the link below.',
                     'Click the link below to complete the process of joining. You can opt out at any time.'):
            self.assertNotEqual(replies.classify(text), 'click_link', text)
        self.assertEqual(replies.classify('We have deleted your personal information. ' + self.OPT_OUT), 'done')
        self.assertEqual(replies.classify('Please send a copy of your passport. ' + self.OPT_OUT), 'wants_id')

    def test_an_opt_out_mail_filed_as_received_is_read_again_once(self):
        request = self.sent_request()
        raw = ('From: privacy@broker1.example.com\nSubject: Opt out\nMessage-ID: <m3@broker1.example.com>\nContent-Type: text/html\n\n<p>'
               + self.OPT_OUT + '</p><a href="' + self.OPT_OUT_LINK + '">Click to opt out</a>').encode()
        keep.keep(self.state, request['ref'], raw, ident='<m3@broker1.example.com>', kind='received', how='domain')
        request.update(state='form', via='form')
        old = copy.deepcopy(self.state)
        self.assertEqual(inbound.read_opt_outs_again(self.state), ['Example Broker 1'])
        self.assertEqual((request['state'], request['verify_link'], request['before_verify'], request['replies'][-1]['kind']),
                         ('verify_email', self.OPT_OUT_LINK, 'form', 'click_link'))
        self.assertEqual(inbound.read_opt_outs_again(self.state), [])
        old['requests'][request['ref']]['log'].append('2026-01-01  You confirmed your email with them.')
        self.assertEqual(inbound.read_opt_outs_again(old), [], 'one you already finished stays finished')

    OPT_OUT_PAGE = 'https://www.broker1.example.com/do-not-sell-my-personal-information/'
    DELETE_FORM = 'https://privacyportal-eu-cdn.onetrust.com/dsarwebform/2464/3550.html'
    TWO_PAGES = ("If you're looking to opt out, please visit " + OPT_OUT_PAGE + ' . If you want to make a request to see or delete your data, please visit this page . '
                 'Read our privacy policy at https://www.broker1.example.com/privacy-policy/ .')
    TWO_LINKS = [(OPT_OUT_PAGE, OPT_OUT_PAGE), (DELETE_FORM, 'this page')]

    def test_the_form_to_delete_your_data_comes_before_an_opt_out_page(self):
        request = self.sent_request()
        replies.read_reply(self.state, request['ref'], self.TWO_PAGES, links=self.TWO_LINKS)
        self.assertEqual((request['state'], request['form_url']), ('form', self.DELETE_FORM))
        # With only their opt-out page to go by, that is still the form.
        broker = self.state['brokers'][request['broker']]
        self.assertEqual(formcheck.form_link("If you're looking to opt out, please visit " + self.OPT_OUT_PAGE, broker, {}), self.OPT_OUT_PAGE)
        # "here" twice: each is read with its own sentence, in either order.
        for text, links in (('To opt out, click here. To delete your data, click here.', ['a', 'b']), ('To delete your data, click here. To opt out, click here.', ['b', 'a'])):
            links = [('https://www.broker1.example.com/' + page, 'here') for page in links]
            self.assertEqual(formcheck.form_link(formcheck.with_links(text, links), broker, {}), 'https://www.broker1.example.com/b', text)

    def test_a_waiting_form_picked_wrong_is_put_right_once(self):
        def waiting(form):
            request = self.sent_request()
            body = self.TWO_PAGES.replace(self.OPT_OUT_PAGE, '<a href="' + self.OPT_OUT_PAGE + '">' + self.OPT_OUT_PAGE + '</a>').replace('this page', '<a href="' + self.DELETE_FORM + '">this page</a>')
            raw = ('From: privacy@broker1.example.com\nSubject: Re: ' + request['ref'] + '\nMessage-ID: <m9@broker1.example.com>\nContent-Type: text/html\n\n<p>' + body + '</p>').encode()
            keep.keep(self.state, request['ref'], raw, ident='<m9@broker1.example.com>', kind='use_form', how='domain')
            request.update(state='form', via='form', form_url=form, form_read_again=1)
            return request
        request = waiting(self.OPT_OUT_PAGE)
        self.assertEqual([f['form'] for f in inbound.read_forms_again(self.state)], [self.DELETE_FORM])
        self.assertEqual(request['form_url'], self.DELETE_FORM)
        self.assertEqual(inbound.read_forms_again(self.state), [])
        self.state['requests'].clear()
        other = waiting('https://www.broker1.example.com/privacy-request')  # found on their website, not in this mail
        self.assertEqual(inbound.read_forms_again(self.state), [])
        self.assertEqual(other['form_url'], 'https://www.broker1.example.com/privacy-request')

    def test_one_misread_before_moves_to_the_forms_at_the_next_check(self):
        request = self.sent_request()
        raw = ('From: privacy@broker1.example.com\nSubject: Re: ' + request['ref'] + '\nMessage-ID: <m1@broker1.example.com>\n\n' + self.ASKS_FOR_FORM).encode()
        keep.keep(self.state, request['ref'], raw, ident='<m1@broker1.example.com>', kind='click_link', how='domain')
        request.update(state='verify_email', verify_link='', before_verify='form', via='form')
        self.assertEqual(inbound.read_confirms_again(self.state), ['Example Broker 1'])
        self.assertEqual((request['state'], request['form_url'], 'before_verify' in request), ('form', 'https://privacyrequest.broker1.example.com/remove', False))
        self.assertEqual(request['replies'][-1]['kind'], 'use_form')
        self.assertEqual(inbound.read_confirms_again(self.state), [])

    def test_no_address_is_looked_for_once_the_form_went_in_or_you_changed_it(self):
        page = '<p>dsr@broker1.example.com</p>'
        request = self.bounced()
        self.state['brokers'][request['broker']]['email'] = 'dpo@' + 'broker1.example.com'  # you already fixed it
        self.assertEqual(formwatch.find_better_addresses(self.state, read=lambda url, whose: page), [])
        other = request
        self.state['brokers'][other['broker']]['email'] = other['bounced_to']
        tracker.mark_sent(self.state, [other['ref']])  # their form went in
        self.assertEqual(formwatch.find_better_addresses(self.state, read=lambda url, whose: page), [])

    def test_a_page_that_cannot_be_read_finds_nothing_and_changes_nothing(self):
        request = self.bounced()
        def fail(url, whose):
            raise urllib.error.URLError('timed out')
        self.assertEqual(formwatch.find_better_addresses(self.state, read=fail), [])
        self.assertNotIn('better_address', request)

    def test_a_form_page_is_read_once_for_what_would_stop_you(self):
        request = self.bounced()  # its form is now waiting
        request['form_url'] = 'https://www.broker1.example.com/privacy-request'
        page = ('<h1>Privacy request</h1><p>This form is only available to California residents.</p>'
                '<label>Upload a copy of your ID</label><label>Mobile advertising ID</label>')
        found = formwatch.warn_forms(self.state, read=lambda url, whose: page)
        self.assertEqual(found[0]['kinds'], ['residents_only', 'wants_id', 'wants_device'])
        self.assertEqual(len(dashboard.warned(self.state, request['ref'])['warnings']), 3)
        self.assertEqual(formwatch.warn_forms(self.state, read=lambda url, whose: page), [], 'read once')
        # A new link is read again; a page that is gone says so.
        request['form_url'] = 'https://www.broker1.example.com/gone'
        def gone(url, whose):
            raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
        self.assertEqual(formwatch.warn_forms(self.state, read=gone)[0]['kinds'], ['gone'])
        # An ordinary form says nothing; a privacy policy, which talks of everyone, is never read for warnings.
        request['form_url'] = 'https://www.broker1.example.com/opt-out'
        self.assertEqual(formwatch.warn_forms(self.state, read=lambda url, whose: '<p>Your name</p><p>Your email</p>'), [])
        request['form_url'] = 'https://www.broker1.example.com/privacy-policy/'
        self.assertEqual(formwatch.warn_forms(self.state, read=lambda url, whose: page), [])

    def test_a_form_page_without_an_address_leads_to_their_privacy_policy(self):
        request = self.bounced()
        dead, read = request['bounced_to'], []
        pages = {'https://www.broker1.example.com/privacy-request': '<p>Or write to ' + dead + '</p><a href="/terms-privacy-disclaimer/">Privacy Policy</a><a href="/privacy-policy/">Privacy Policy</a>',
                 'https://www.broker1.example.com/privacy-policy/': '<p>' + dead + ', dmca@broker1.example.com or Dsr@broker1.example.com</p>'}
        formwatch.find_better_addresses(self.state, read=lambda url, whose: read.append(url) or pages[url])
        self.assertEqual((read, request['better_address']), (list(pages), 'dsr@broker1.example.com'))

    BOUNCE = 'Mail delivery failed: user unknown. The address could not be found.'

    def test_two_dead_addresses_are_not_offered_in_turn(self):
        request = self.bounced()
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        first, second = broker['email'], 'dsr@broker1.example.com'
        page = lambda url, whose: first + ' ' + second
        formwatch.find_better_addresses(self.state, read=page)
        tracker.form_not_for_me(self.state, ref, second)
        self.assertEqual((request['state'], request['answers']), ('draft', ['not_resident']))
        tracker.mark_sent(self.state, [ref])
        replies.read_reply(self.state, ref, self.BOUNCE)
        self.assertEqual((request['state'], request['answers'], request['form_walls']), ('bounced', [], ['not_resident']), 'their form does not come back')
        self.assertEqual(formwatch.find_better_addresses(self.state, read=page), [])
        self.assertEqual(formwatch.out_of_reach(self.state), ['Example Broker 1'])
        self.assertEqual(request['state'], 'unreachable')
        self.assertEqual((sorted(records.dead_addresses(self.state, request)), records.better_address(self.state, request)), (sorted([first, second]), ''))
        storage.save(self.state)
        row = next(r for r in dashboard.snapshot()['requests'] if r['ref'] == ref)
        self.assertIn('no known way to reach them', row['note'])
        self.assertIn(first + ' (bounced ', row['note'])
        self.assertEqual((row['status'], row['reach']), ("Can't Be Reached (Dead End)", 'end'))
        self.assertEqual((sorted(row['dead_all']), 'again' in row['can']), (sorted([first, second]), True))
        # A third address: the letter says again why their form cannot be used, as nothing told them so.
        third = copy.deepcopy(self.state)
        tracker.write_again(third, ref, 'privacy2@broker1.example.com')
        self.assertIn(templates.NOT_RESIDENT, third['requests'][ref]['body'])
        # A dead one you type yourself is tried again, with a word about it.
        said = tracker.write_again(self.state, ref, first)
        self.assertIn('probably bounce again', said)
        self.assertEqual((request['state'], records.dead_address(self.state, request)), ('draft', ''))
        tracker.mark_sent(self.state, [ref])
        replies.read_reply(self.state, ref, self.BOUNCE)
        self.assertEqual(sorted(records.dead_addresses(self.state, request)), sorted([first, second]))

    def test_one_that_cannot_be_reached_is_looked_at_again_each_month(self):
        request = self.bounced()
        self.state['brokers'][request['broker']]['rights_url'] = 'https://www.broker1.example.com/privacy-policy'
        ref = request['ref']
        request.update(state='bounced', policy_read='2026-01-01')
        request.pop('via', None)
        self.assertEqual(formwatch.out_of_reach(self.state), [], 'their website was not read for another address yet')
        read = []
        nothing = lambda url, whose: read.append(url) or ''
        formwatch.find_better_addresses(self.state, read=nothing)
        self.assertEqual(formwatch.out_of_reach(self.state), ['Example Broker 1'])
        self.assertEqual((request['state'], request['due_at'], report.counted(self.state).get('unreachable')), ('unreachable', 0, 1))
        self.assertNotIn('reachable', dashboard.can_do(self.state, request, []), 'it would be marked again at once')
        self.assertEqual(tracker.chase(self.state)['reminders'], [])
        read.clear()
        self.assertEqual(formwatch.look_again(self.state), [])
        formwatch.find_better_addresses(self.state, read=nothing)
        self.assertEqual(read, [], 'not before a month is over')
        request['unreachable']['looked'] -= 31 * clock.DAY
        formwatch.look_again(self.state)
        self.assertNotIn('policy_read', request)
        later = copy.deepcopy(self.state)
        found = formwatch.find_better_addresses(self.state, read=lambda url, whose: 'Write to dsr@broker1.example.com')
        self.assertEqual(([f['address'] for f in found], request['state'], 'unreachable' in request), (['dsr@broker1.example.com'], 'bounced', False))
        self.assertEqual(formwatch.out_of_reach(self.state), [], 'there is something to try')
        # A form their policy links now brings it back to the forms.
        page = '<a href="https://www.broker1.example.com/privacy-request-form">Submit a privacy request</a>'
        formcheck.find_forms_in_policies(later, read=lambda url, whose: page)
        self.assertEqual((later['requests'][ref]['state'], later['requests'][ref]['form_url']), ('form', 'https://www.broker1.example.com/privacy-request-form'))

    def test_a_new_address_on_the_list_brings_one_back(self):
        request = self.bounced()
        request.update(state='bounced', address_looked='2026-01-01', form_walls=['form_broken'])
        self.assertEqual(formwatch.out_of_reach(self.state), ['Example Broker 1'])
        self.state['brokers'][request['broker']]['email'] = 'new@broker1.example.com'
        self.assertEqual([f['address'] for f in formwatch.look_again(self.state)], ['new@broker1.example.com'])
        self.assertEqual((request['state'], records.better_address(self.state, request)), ('bounced', 'new@broker1.example.com'))

    def test_you_can_mark_one_yourself_and_take_it_back(self):
        request = self.sent_request()
        ref, due = request['ref'], request['due_at']
        storage.save(self.state)
        self.assertIn('unreachable', dashboard.can_do(self.state, request, []))
        code, said = self.cli('unreachable', ref)
        self.assertEqual(code, 0, said)
        state = storage.load()
        self.assertEqual((state['requests'][ref]['state'], state['requests'][ref]['due_at']), ('unreachable', 0))
        self.assertEqual(formwatch.look_again(state), [], 'the address it had is not news')
        can = dashboard.can_do(state, state['requests'][ref], [])
        self.assertTrue('reachable' in can and 'again' in can and 'unreachable' not in can, can)
        code, said = self.cli('unreachable', ref, '--undo')
        state = storage.load()
        self.assertEqual((code, state['requests'][ref]['state'], state['requests'][ref]['due_at']), (0, 'sent', due), said)
        self.cli('unreachable', ref)
        state = storage.load()
        tracker.write_again(state, ref)
        self.assertEqual((state['requests'][ref]['state'], 'unreachable' in state['requests'][ref]), ('draft', False))
        self.assertEqual(dashboard.arguments('unreachable', {'ref': ref, 'undo': True}), ['unreachable', ref, '--undo'])

    def test_a_request_stuck_between_two_dead_addresses_is_freed(self):
        request = self.bounced()
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        first, second = broker['email'], 'dsr@broker1.example.com'
        del request['dead_addresses']  # as an older version left it
        tracker.roster.move(broker, second)
        request.update(state='form', via='form', answers=['not_resident'], bounced_to=second, better_address=first, policy_read='2026-01-01', replies=[{'kind': 'bounced'}],
                       log=['2026-01-01  Sent. They have until 2026-02-01.', '2026-01-01  Reply: bounced.', '2026-01-04  Their address changed from ' + first + ' to ' + second + '.',
                            '2026-01-05  Sent. They have until 2026-02-05.', '2026-01-05  Reply: bounced.'])
        self.assertEqual(records.dead_addresses(self.state, request), {first: '2026-01-01', second: '2026-01-05'})
        self.assertEqual(records.better_address(self.state, request), '')
        again = copy.deepcopy(self.state)
        tracker.form_not_for_me(again, ref, 'privacy2@broker1.example.com')
        self.assertEqual((again['requests'][ref]['state'], again['requests'][ref]['answers']), ('draft', ['not_resident']), 'not "you already told them"')
        formcheck.find_forms_in_policies(self.state, read=lambda url, whose: '')
        self.assertEqual((request['state'], 'via' in request, request['form_walls']), ('bounced', False, ['not_resident']))

    def test_a_dead_address_is_never_written_to_again(self):
        request = self.bounced()
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        dead, better = request['bounced_to'], 'dsr@broker1.example.com'
        self.assertEqual(dashboard.warned(self.state, ref)['dead'], dead)
        storage.save(self.state)
        before = storage.load()
        choices = (('noid',), ('notmine',), ('broken',), ('broken', '--blocked'), ('again',))
        for words in choices:
            code, said = self.cli(words[0], ref, *words[1:])
            self.assertNotEqual(code, 0, words)
            self.assertEqual(storage.load()['requests'], before['requests'], words)
        for words in choices:
            storage.save(copy.deepcopy(before))
            code, said = self.cli(words[0], ref, better, *words[1:])
            state = storage.load()
            self.assertEqual((code, state['requests'][ref]['state'], [i['to'] for i in records.unsent(state)], state['mail']), (0, 'draft', [better], []), (words, said))
            self.assertEqual(records.dead_address(state, state['requests'][ref]), '')
            history.undo(state, history.recent(state)[0]['id'])
            self.assertEqual((state['requests'][ref]['state'], state['brokers'][request['broker']]['email']), ('form', dead), words)
        with self.assertRaises(errors.Oops) as said:
            tracker.form_not_for_me(self.state, ref, 'not an address')
        self.assertIn('not an email address', str(said.exception))
        request['better_address'] = better
        with self.assertRaises(errors.Oops) as said:
            tracker.form_not_for_me(self.state, ref)
        self.assertIn(better, str(said.exception))
        self.assertEqual(broker['email'], dead)
        self.assertEqual(dashboard.arguments('notmine', {'ref': ref, 'address': better}), ['notmine', ref, better])
        self.assertEqual(dashboard.arguments('broken', {'ref': ref, 'address': better, 'blocked': True}), ['broken', ref, better, '--blocked'])

    def test_a_form_that_does_not_work_goes_on_by_email_and_says_so(self):
        request = self.bounced()
        ref = request['ref']
        storage.save(self.state)
        code, said = self.cli('broken', ref, 'dsr@broker1.example.com')
        self.assertEqual(code, 0, said)
        state = storage.load()
        request = state['requests'][ref]
        self.assertEqual((request['state'], request.get('via')), ('draft', None))
        self.assertIn(templates.FORM_BROKEN, request['body'])
        self.assertEqual(history.recent(state)[0]['what'], "said their form doesn't work")
        with self.assertRaises(errors.Oops):
            tracker.form_wall(state, ref, 'form_broken')

    def test_a_site_that_blocks_you_is_answered_when_they_sent_you_to_their_form(self):
        request = self.sent_request()
        replies.read_reply(self.state, request['ref'], 'Please submit your request through our web form at https://www.broker1.example.com/privacy-request')
        result = tracker.form_wall(self.state, request['ref'], 'site_blocked')
        self.assertEqual(result['answer']['kind'], 'site_blocked')
        self.assertEqual(result['answer']['body'].count('blocks me'), 1)
        self.assertEqual([m['label'] for m in self.state['mail']], ['answer-site_blocked'])

    def test_a_broker_that_refuses_to_delete_is_left_alone(self):
        request = self.sent_request('us_other')
        ref = request['ref']
        replies.read_reply(self.state, ref, 'Your form requires a government-issued photo ID.')
        self.assertTrue(self.state['mail'], 'an answer waits to go')
        due = request['due_at']
        storage.save(self.state)
        code, said = self.cli('refuses', ref)
        self.assertEqual(code, 0, said)
        state = storage.load()
        request = state['requests'][ref]
        self.assertEqual((request['state'], request['due_at'], state['mail'], records.unsent(state)), ('wont_delete', 0, [], []))
        row = next(r for r in dashboard.snapshot()['requests'] if r['ref'] == ref)
        self.assertEqual((row['status'], row['due'], row['overdue'], row['form_waiting']), ('Refused to Delete', '', False, False))
        self.assertEqual(row['can'], ['notlisted', 'retry', 'toform', 'again', 'theirs'])
        self.assertEqual(history.recent(state)[0]['what'], 'marked it as refusing to delete you')
        # Long after, nothing is written: no reminder, no new letter, no form. It is listed for a complaint.
        request['sent_at'] -= 400 * clock.DAY
        chased = tracker.chase(state)
        self.assertEqual((chased['reminders'], [(c['ref'], c['why']) for c in chased['complaints']]), ([], [(ref, 'refuses to delete you')]))
        storage.save(state)
        shown = dashboard.snapshot()['complaints']  # the dashboard lists it, with your letter, and changes nothing
        self.assertEqual([(c['ref'], c['why'], bool(c['how']), c['letter']) for c in shown], [(ref, 'refuses to delete you', True, request['body'])])
        state['skip'] = [request['broker']]
        self.assertEqual(tracker.complaints(state), [], 'you ignore them')
        state['skip'] = []
        self.assertNotIn(request['broker'], [r['broker'] for forms in (False, True) for r in tracker.prepare(state, 500, forms=forms)])
        # Their automatic replies change nothing; word that it is deleted does, and no letter asks about the rest.
        for text in ('Please submit your request through our web form at https://www.broker1.example.com/privacy-request',
                     'We are unable to process your request.', 'Please confirm your email address: https://www.broker1.example.com/c', 'We received your request.'):
            self.assertIsNone(replies.read_reply(state, ref, text)['answer'])
            self.assertEqual((request['state'], request['due_at'], [m for m in state['mail'] if m['ref'] == ref]), ('wont_delete', 0, []), text)
        with self.assertRaises(errors.Oops):
            tracker.refuses(state, ref)
        put_back = copy.deepcopy(state)
        tracker.refuses(put_back, ref, undo=True)
        self.assertEqual((put_back['requests'][ref]['state'], put_back['requests'][ref]['due_at']), ('answered', due))
        with self.assertRaises(errors.Oops):
            tracker.refuses(put_back, ref, undo=True)
        again = copy.deepcopy(state)
        tracker.write_again(again, ref)
        self.assertEqual((again['requests'][ref]['state'], 'before_refusal' in again['requests'][ref]), ('draft', False))
        replies.read_reply(state, ref, 'We have deleted your personal information.')
        self.assertEqual((request['state'], [m for m in state['mail'] if m['ref'] == ref]), ('done', []))
        with self.assertRaises(errors.Oops):
            tracker.refuses(state, ref)

    def test_a_form_that_turns_you_away_leaves_the_queue_and_can_come_back(self):
        request = self.bounced()
        ref = request['ref']
        self.assertIn('refuses', dashboard.can_do(self.state, request, []))
        tracker.refuses(self.state, ref)
        self.assertFalse(records.form_waiting(request))
        self.assertEqual(report.counted(self.state).get('wont_delete'), 1)
        tracker.refuses(self.state, ref, undo=True)
        self.assertTrue(records.form_waiting(request))
        self.assertEqual(dashboard.arguments('refuses', {'ref': ref, 'undo': True}), ['refuses', ref, '--undo'])

    def test_not_listed_closes_the_request_and_can_be_undone(self):
        request = self.bounced()
        ref = request['ref']
        storage.save(self.state)
        self.assertEqual(self.cli('notlisted', ref)[0], 0)
        state = storage.load()
        self.assertEqual(state['requests'][ref]['state'], 'no_record')
        self.assertNotIn(ref, [i['ref'] for i in records.unsent(state)])
        history.undo(state, history.recent(state)[0]['id'])
        self.assertEqual(state['requests'][ref]['state'], 'form')

    def test_the_menu_choices_become_command_lines(self):
        self.assertEqual(dashboard.arguments('broken', {'ref': 'req-1a2b3c4d'}), ['broken', 'req-1a2b3c4d'])
        self.assertEqual(dashboard.arguments('broken', {'ref': 'req-1a2b3c4d', 'blocked': True}), ['broken', 'req-1a2b3c4d', '--blocked'])
        self.assertEqual(dashboard.arguments('notlisted', {'ref': 'req-1a2b3c4d'}), ['notlisted', 'req-1a2b3c4d'])
        for command in ('broken', 'notlisted'):
            with self.assertRaises(errors.Oops):
                dashboard.arguments(command, {})
