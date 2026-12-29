"""Reading a broker's web form before you fill it in, from local pages only."""

import http.client
import json
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

from anti_data_broker import addresses, errors, formcheck, formwatch, inbound, pages, person, replies

from .support import FdbCase


ONETRUST_FORM = '<html><script id="dsar-components-state" type="application/json">' + json.dumps({
    'G.json./assets/configs/environment.json?': {'body': {'production': True}},
    'G.json.http://datasubject-access:8080/datasubject/v2/webform/abc/publish?': {'body': {
        'requestTypes': [{'fieldName': 'RequestType1', 'isSelected': True}, {'fieldName': 'RequestType2', 'isSelected': True}],
        'formTranslations': {'en-us': {'RequestType1': 'Delete my information', 'RequestType2': 'Access my information', 'firstName': 'First Name', 'email': 'Email',
                                       'phoneNumber': 'Phone Number', 'address': 'Street Address', 'dateOfBirth': 'Date of Birth', 'nationalId': 'Social Security Number (last 4)',
                                       'country': 'Country', 'loyaltyId': 'Loyalty ID', 'formField9': 'Is there a minor in the household?', 'zip': 'Zip'}},
        'formFields': [
            {'fieldKey': 'requestTypes', 'inputType': 'Multiselect', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'firstName', 'inputType': 'Text Field', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'email', 'inputType': 'Email', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'phoneNumber', 'inputType': 'Phone', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'address', 'inputType': 'Text Field', 'isSelected': True, 'isRequired': False},
            {'fieldKey': 'country', 'inputType': 'Select', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'zip', 'inputType': 'Text Field', 'isSelected': False, 'isRequired': True},
            {'fieldKey': 'loyaltyId', 'inputType': 'Text Field', 'isSelected': True, 'isHidden': True, 'isRequired': True},
            {'fieldKey': 'moreDetailsHelpText', 'inputType': 'TextBlock', 'isSelected': True},
            # shown only for an access request: never on a deletion
            {'fieldKey': 'dateOfBirth', 'inputType': 'DateTime', 'isSelected': True, 'isRequired': True, 'hasVisibilityRule': True, 'visibilityRules': {'rules': [
                {'ruleConditions': [{'selectedField': 'requestTypes', 'ruleSubConditions': [{'comparisonOperator': 'EQUALS', 'valueToCompareWith': 'RequestType2'}]}], 'actions': [{'action': 'SHOW_QUESTION'}]}]}},
            # shown for a deletion: asked
            {'fieldKey': 'nationalId', 'inputType': 'Text Field', 'isSelected': True, 'isRequired': True, 'hasVisibilityRule': True, 'visibilityRules': {'rules': [
                {'ruleConditions': [{'selectedField': 'requestTypes', 'ruleSubConditions': [{'comparisonOperator': 'EQUALS', 'valueToCompareWith': 'RequestType1'}]}], 'actions': [{'action': 'SHOW_QUESTION'}]}]}},
            # a rule on some other answer: only sometimes
            {'fieldKey': 'formField9', 'inputType': 'Text Field', 'isSelected': True, 'isRequired': True, 'hasVisibilityRule': True},
        ],
        'formSettingInputs': [{'fieldName': 'AttachmentSubmission', 'value': True}],
        'idVerification': {'EmailVerification': True, 'EnablePhoneNumberVerification': True, 'IdVerificationEnabled': False}}}}).replace('"', '&q;') + '</script></html>'


GOOGLE_FORM = '<script>var FB_PUBLIC_LOAD_DATA_ = ' + json.dumps([None, ['about', [
    [1, 'Where do you live?', None, 2, [[11, [['US'], ['Outside the US']], 1]]],
    [2, 'Email Address', None, 0, [[12, None, 1]]],
    [3, 'US residents', None, 8, None],
    [4, 'Street Address', None, 0, [[14, None, 1]]],
    [5, 'Telephone', None, 0, [[15, None, 0]]],
]]]) + ';</script>'


PLAIN_FORM = '''<form action="/x" method="post"><input type="hidden" name="token" value="1">
<label for="n">Full name <span class="gfield_required">*</span></label><input id="n" name="name">
<label for="e">Email</label><input id="e" name="email" required>
<label for="b">Birthdate</label><input id="b" name="dob" aria-required="true">
<label>Phone <input name="phone"></label>
<label for="p">Proof of authorization (agents) *</label><input id="p" type="file" name="proof">
<input type="submit" value="Send"></form>'''

# A label that sits before its box, field names hidden in base64, a hidden list of required fields,
# decoy boxes for robots, and the site's own search form above it all.
FORMMAIL_FORM = '''<nav><label class="toggle"><a href="/lists">Mailing Lists</a></label></nav><form action="search.php"><input type="text" name="search"></form>
<form method="post" action="backend/send.php">
<div><input class="form_field_main" type="text" name="ERA"><input class="form_field_main" type="text" name="FIP"></div>
<label>First Name: <req>*</req></label><input type="text" name="Rmlyc3ROYW1l">
<label>Birth Year: <req>*</req></label><input type="text" name="QmlydGhZZWFy">
<label>Address: <req>*</req></label><input type="text" name="QWRkcmVzczE=">
<label>Zip Code: </label><input type="text" name="Wmlw">
<label>Email Address:</label><input type="text" name="RW1haWw=">
<label>Phone Number:</label><input type="text" name="UGhvbmVOdW1iZXI=">
<input type="hidden" name="required" value="FirstName,Address1,Zip,Email"></form>'''


class FormCheckTests(FdbCase):
    def form_broker(self):
        self.person()
        return next(iter(self.state['brokers'].values()))  # Example Broker 1: broker1.example.com

    def test_a_onetrust_form_says_what_a_deletion_request_must_give_and_what_it_need_not(self):
        found = formcheck.check_form('https://privacyportal.onetrust.com/webform/a/b', self.form_broker(), read=lambda url, broker: ONETRUST_FORM)
        self.assertEqual(found['made_with'], 'OneTrust')
        labels = [f['label'] for f in found['fields']]
        self.assertNotIn('Date of Birth', labels, 'shown only for access requests')
        self.assertNotIn('Zip', labels, 'not on the form')
        self.assertNotIn('Loyalty ID', labels, 'hidden')
        self.assertEqual(found['needs'], ['identity document', 'phone number'])
        self.assertEqual(found['optional'], ['file upload', 'street address'])
        self.assertTrue(found['email_check'] and found['phone_check'])
        self.assertIn('It insists on: identity document, phone number.', found['meaning'])
        self.assertIn('run "noid"', found['meaning'])
        self.assertEqual(next(f['required'] for f in found['fields'] if f['label'].startswith('Is there a minor')), 'sometimes')

    def test_a_google_form_counts_later_sections_as_sometimes(self):
        found = formcheck.check_form('https://docs.google.com/forms/d/e/x/viewform', self.form_broker(), read=lambda url, broker: GOOGLE_FORM)
        self.assertEqual(found['made_with'], 'Google Forms')
        self.assertEqual((found['needs'], found['may_need'], found['optional']), ([], ['street address'], ['phone number']))
        self.assertIn('It needs nothing your letter did not already give them.', found['meaning'])
        for label, asks in [('State', 'region'), ('In which state do you reside?', 'region'), ('Please state what information you would like deleted', ''), ('Please state the Personal Information you would like corrected', ''),
                             ('Country/Region of residence', 'country'), ('Region or country', 'country'), ('State/Province/Region', 'region'), ('Country', 'country')]:
            self.assertEqual(formcheck.asks_for(label), asks, label)

    def test_a_plain_form_reads_labels_and_required_marks_and_an_agent_upload_is_not_asked_of_you(self):
        found = formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: PLAIN_FORM)
        fields = {f['label']: f['required'] for f in found['fields']}
        self.assertEqual(fields, {'Full name': 'yes', 'Email': 'yes', 'Birthdate': 'yes', 'Phone': 'no', 'Proof of authorization (agents)': 'sometimes'})
        self.assertEqual((found['needs'], found['may_need'], found['optional']), (['date of birth'], ['file upload'], ['phone number']))

    def test_a_label_before_its_box_and_a_hidden_list_of_required_fields_are_read(self):
        found = formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: FORMMAIL_FORM)
        fields = {f['label']: f['required'] for f in found['fields']}
        self.assertEqual(fields, {'First Name:': 'yes', 'Birth Year:': 'yes', 'Address:': 'yes', 'Zip Code:': 'yes', 'Email Address:': 'yes', 'Phone Number:': 'no'})
        self.assertEqual((found['needs'], found['optional']), (['date of birth', 'postal code', 'street address'], ['phone number']))
        # A box with no label that must be filled is a question, not a trap; a research company's form is not a site search.
        for page in ('<form method="post"><label for="e">Email *</label><input id="e" name="email" required><p>Date of birth</p><input name="dob" required></form>',
                     '<form action="/research/opt-out" method="post"><label for="e">Email *</label><input id="e" name="email" required>'
                     '<label for="d">Date of birth *</label><input id="d" name="dob" required></form>'):
            self.assertEqual(formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: page)['needs'], ['date of birth'], page)

    def test_a_box_whose_class_says_required_is_required(self):
        page = ('<form action="/remove.php" method="post"><label>Full name: <input name="name" class="form-control required"></label>'
                '<label>Phone: <input name="phone" class="form-control required number"></label><label>Fax: <input name="fax" class="form-control not-required"></label></form>')
        found = formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: page)
        self.assertEqual({f['label']: f['required'] for f in found['fields']}, {'Full name:': 'yes', 'Phone:': 'yes', 'Fax:': 'no'})

    def test_a_page_built_by_scripts_is_called_unknown_not_guessed(self):
        found = formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: '<div id="root"></div><script src="app.js"></script>')
        self.assertEqual((found['made_with'], found['fields']), ('unknown', []))
        self.assertIn('Open it and look', found['meaning'])
        for search in ('<form action="/search"><input name="q" aria-label="Search"></form>', '<form><label for="s">What can we help you find?</label><input id="s" name="s"><select name="where"></select></form>'):
            self.assertEqual(formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: search)['made_with'], 'unknown', search)

    def test_only_their_own_site_or_a_form_service_is_ever_read(self):
        broker = self.form_broker()
        for url, ok in [('https://broker1.example.com/privacy', True), ('https://www.broker1.example.com/x', True), ('https://privacyportal.onetrust.com/webform/a/b', True),
                        ('https://acme-privacy.my.onetrust.com/webform/a/b', True), ('https://docs.google.com/forms/d/e/x/viewform', False), ('https://docs.google.com/document/d/x', False),
                        ('http://broker1.example.com/privacy', False), ('https://tracker.example.net/click?u=1', False), ('https://evil-onetrust.com/x', False)]:
            self.assertEqual(formcheck.form_host_allowed(url, broker), ok, url)
        with mock.patch.object(urllib.request.OpenerDirector, 'open') as opened:
            with self.assertRaises(errors.Oops):
                formcheck.read_page('https://tracker.example.net/click', broker)
            opened.assert_not_called()
            opened.return_value.__enter__.return_value.read.return_value = b'<form></form>'
            formcheck.read_page('https://broker1.example.com/privacy', broker)
            sent = opened.call_args[0][0]
            self.assertNotIn('Cookie', sent.headers)
            self.assertIn('anti_data_broker', sent.headers['User-agent'])

    def test_every_hop_of_a_redirect_is_checked_before_it_is_asked_for(self):
        hop, asked = formcheck.StayOnTheirSite(self.form_broker()), urllib.request.Request('https://broker1.example.com/privacy')
        self.assertEqual(hop.redirect_request(asked, None, 302, 'Found', {}, 'https://privacyportal.onetrust.com/webform/a/b').full_url, 'https://privacyportal.onetrust.com/webform/a/b')
        for elsewhere in ('http://broker1.example.com/privacy', 'https://tracker.example.net/x', 'ftp://broker1.example.com/f'):
            with self.assertRaises(errors.Oops, msg=elsewhere):
                hop.redirect_request(asked, None, 302, 'Found', {}, elsewhere)

    def test_a_google_form_is_theirs_only_when_their_record_names_it_or_their_own_site_sends_you_there(self):
        """Anyone can make a Google Form, so a link to one proves nothing about whose it is. It counts as the broker's
        only when it is the very form their record names, or their own site redirects to it. A reply that names
        another is still read and the request still goes to their form: their own page, with the link set aside and
        named, so the person can look at it themselves."""
        theirs, stranger = ('https://docs.google.com/forms/d/e/1FAIpQLSeTheirOwnForm0123456789/viewform', 'https://docs.google.com/forms/d/e/1FAIpQLSeSomeoneElses0123456789/viewform')
        broker = self.form_broker()
        broker['rights_url'], broker['website'] = theirs, theirs  # as one registry has it: no site but the form
        for url, ok in [(theirs, True), (theirs.replace('/viewform', '/viewform?usp=sf_link'), True), (stranger, False), ('https://docs.google.com/document/d/x', False),
                        ('https://www.google.com/', False), ('https://docs.google.com/forms/u/0/', False)]:
            self.assertEqual(formcheck.form_host_allowed(url, broker), ok, url)
        broker['rights_url'], broker['website'] = '', 'https://broker1.example.com'
        hop = formcheck.StayOnTheirSite(broker)
        self.assertEqual(hop.redirect_request(urllib.request.Request('https://broker1.example.com/privacy'), None, 302, 'Found', {}, stranger).full_url, stranger,
                         'their own site sending you there vouches for it')
        for start in ('https://privacyportal.onetrust.com/webform/a/b', theirs):
            with self.assertRaises(errors.Oops, msg=start):
                hop.redirect_request(urllib.request.Request(start), None, 302, 'Found', {}, stranger)

        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        result = replies.read_reply(self.state, request['ref'], 'This mailbox is not monitored. Please fill in our deletion form: ' + stranger)
        self.assertEqual((result['kind'], request['state']), ('use_form', 'form'), 'the reply is still read and the request still goes to their form')
        self.assertNotIn('form_url', request)
        self.assertEqual(formcheck.request_form(self.state, request), addresses.form_url(broker), 'their own page, not the stranger\'s form')
        self.assertIn(stranger, result['meaning'], 'the link set aside is named')
        with mock.patch.object(urllib.request.OpenerDirector, 'open') as opened:
            opened.return_value.__enter__.return_value.read.return_value = GOOGLE_FORM.encode()
            found = formcheck.form_check(self.state, request['ref'], stranger)
        self.assertEqual(opened.call_args[0][0].full_url, stranger, 'a form the person gives themselves is read for them')
        self.assertIn('anyone can make one', found['meaning'])
        self.assertNotIn('form_url', request, 'and reading it does not make it theirs')
        broker['rights_url'] = theirs
        replies.read_reply(self.state, request['ref'], 'Please fill in our deletion form: ' + theirs)
        self.assertEqual(request.get('form_url'), theirs, 'the form their record names is kept')

    def test_a_label_around_its_box_names_that_box_and_an_odd_page_is_unknown_not_a_crash(self):
        broker = self.form_broker()
        page = '<form><label>Date of birth <input name="f3" required></label><label>Your name <input name="f1" required></label></form>'
        self.assertEqual([(f['label'], f['required']) for f in formcheck.html_form_fields(page)['fields']], [('Date of birth', 'yes'), ('Your name', 'yes')])
        state = '<script id="dsar-components-state" type="application/json">'
        for odd in (state + '{"a/webform/b": {"body": {"requestTypes": [{"isSelected": true}]}}}</script>', state + '{"a/webform/b": {"body": {"formTranslations": null}}}</script>',
                    state + '{nope</script>', '<script>var FB_PUBLIC_LOAD_DATA_ = [null];</script>'):
            self.assertEqual(formcheck.check_form('https://broker1.example.com/privacy', broker, read=lambda url, b: odd)['made_with'], 'unknown', odd)
        for label, asks in [('Year of birth', 'date of birth'), ('Postal address', 'street address'), ('Postal code', 'postal code')]:
            self.assertEqual(formcheck.asks_for(label), asks, label)

    def test_a_form_link_never_turns_the_settled_answer_into_a_form_for_a_broker_with_no_form_page(self):
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        broker.pop('website', None), broker.pop('rights_url', None)
        result = replies.read_reply(self.state, request['ref'], 'Please submit your deletion request through our privacy portal: https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual((result['kind'], request['state'], result['answer']['kind']), ('use_form', 'answered', 'use_form'))

    def test_a_link_carrying_your_per_broker_address_is_never_kept(self):
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', alias_domain='optout.example.net')
        alias = person.for_broker(self.state['profile'], broker)['email']
        replies.read_reply(self.state, request['ref'], 'Please submit your deletion request through our privacy portal: https://broker1.example.com/request?email=' + urllib.parse.quote(alias))
        self.assertEqual(request['state'], 'form')
        self.assertNotIn('request?email=', request.get('form_url', ''), 'opening it would tell them their mail was read')

    def test_an_address_without_https_is_their_form_and_an_example_purchase_link_is_not(self):
        broker = {'name': 'Broker 1', 'email': 'privacy@' + 'broker1.example.com', 'website': 'https://broker1.example.com'}
        reply = ('The fastest way to make your request is to use our self-service tool located at www.broker1.example.com/optout. The address of a listing looks like: '
                 'https://www.broker1.example.com/purchase?q=Doe%20Sample')
        self.assertEqual(formcheck.form_link(reply, broker, {'email': 'avery@' + 'example.com'}), 'https://www.broker1.example.com/optout')
        self.assertEqual(formcheck.form_link(reply.split('listing')[1], broker, {}), '')

    def test_a_page_that_deletes_an_account_is_no_form_for_you(self):
        broker, site = {'name': 'Broker 1', 'email': 'privacy@' + 'broker1.example.com', 'website': 'https://broker1.example.com'}, 'https://www.broker1.example.com'
        for close in ('/delete-my-account', '/dashboard/account/delete', '/account-deletion', '/account/close/'):
            reply = 'To opt out of data sales please visit ' + site + '/do-not-sell . To delete your data, including your accounts, visit ' + site + close
            self.assertEqual(formcheck.form_link(reply, broker, {}), site + '/do-not-sell', close)
            self.assertEqual(formcheck.form_link('To request deletion of your data visit ' + site + close, broker, {}), '', close)
            self.assertEqual(formcheck.form_link('Submit a request through our form at https://other.example.net' + close, broker, {}, elsewhere=True), '', close)
        three = 'To opt out, you may do so at this link ' + site + '/opt-out Right to delete: submit a request at ' + site + '/dashboard/account/delete Right to Know: please visit our page at ' + site + '/request-my-info'
        self.assertEqual(formcheck.form_link(three, broker, {}), site + '/opt-out')
        self.assertEqual(formcheck.form_link('Please submit your request at ' + site + '/request-my-info', broker, {}), site + '/request-my-info', 'the only one they give')
        for fine in ('/delete-my-data', '/privacy/delete-my-personal-information', '/accountability/delete-request'):
            self.assertEqual(formcheck.form_link('To delete your data visit ' + site + fine, broker, {}), site + fine, fine)

    def test_the_form_a_reply_names_is_kept_but_never_a_link_made_for_you(self):
        broker, profile = self.form_broker(), self.state['profile']
        reply = ('To opt out of sales click here https://privacyportal.onetrust.com/webform/t/optout.\n'
                 'For a data deletion request, please click here <https://privacyportal.onetrust.com/webform/t/delete>.\n'
                 'Track: https://abc.r.us-east-1.awstrack.me/I0/x and yours: https://broker1.example.com/r?e=avery%40example.com')
        self.assertEqual(formcheck.form_link(reply, broker, profile), 'https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual(formcheck.form_link('Confirm: https://broker1.example.com/confirm/avery@example.com', broker, profile), '')
        self.assertEqual(formcheck.form_link('See https://broker1.example.com/req-1a2b3c4d/form', broker, profile, 'req-1a2b3c4d'), '')

    def test_a_link_shortened_for_display_is_never_kept_but_the_whole_one_under_it_is(self):
        broker, profile = self.form_broker(), self.state['profile']
        whole = 'https://privacyportal.onetrust.com/webform/1111aaaa-2222/3333bbbb-4444-5555-cccc-666666dddddd'
        for cut in (whole[:60] + '…', whole[:60] + '�', whole[:60] + '...'):
            self.assertEqual(formcheck.form_link('Please submit your request using our web form: ' + cut, broker, profile), '', cut)
            self.assertEqual(formcheck.form_link('Please submit your request using our web form: ' + cut + '\n' + whole, broker, profile), whole)
        request = self.sent_request()
        replies.read_reply(self.state, request['ref'], 'Please submit your deletion request using our web form: ' + whole[:60] + '…', links=[(whole, 'web form')])
        self.assertEqual((request['state'], request.get('form_url')), ('form', whole))

    def test_their_home_page_is_never_taken_for_their_form(self):
        broker, profile = self.form_broker(), self.state['profile']
        for home in ('https://broker1.example.com/', 'https://www.broker1.example.com', 'https://broker1.example.com/index.html'):
            self.assertEqual(formcheck.form_link('Please submit your request using the form on our website ' + home, broker, profile), '', home)
        portal = 'https://preferences.broker1.example.com/'  # a separate site of theirs can be the form itself
        self.assertEqual(formcheck.form_link('Please submit your request at ' + portal, broker, profile), portal)

    POLICY_PAGE = (
        '<html><body><h1>Privacy Policy</h1><a href="/privacy">Privacy Policy</a> <a href="/cookies">Cookie settings</a>'
        '<p>Read our <a href="https://www.broker1.example.com/terms">terms</a>.</p>'
        '<h2>Your rights</h2><p>To exercise your rights, including deletion, '
        '<a href="https://privacyportal.onetrust.com/webform/abc/def">submit a request</a> or email us.</p>'
        '<a href="https://tracker.example.net/privacy-request">Privacy request</a>'
        '<a href="/files/policy.pdf">Download this policy</a></body></html>')

    def test_the_request_form_is_found_inside_a_privacy_policy(self):
        broker = {'name': 'Broker One', 'website': 'https://www.broker1.example.com'}
        url = 'https://www.broker1.example.com/privacy'
        self.assertTrue(formcheck.looks_like_policy(url))
        self.assertTrue(formcheck.looks_like_policy('https://legal.broker1.example.com/privacy-policy/'))
        self.assertFalse(formcheck.looks_like_policy('https://privacy.broker1.example.com/privacy/#/verify-email'), 'a portal that runs in the page')
        self.assertFalse(formcheck.looks_like_policy('https://www.broker1.example.com/privacy/delete-my-data'))
        # The link that hands you a form, not the page itself, its cookies, a stranger's site, or a download.
        self.assertEqual(formcheck.form_on_page(self.POLICY_PAGE, url, broker), 'https://privacyportal.onetrust.com/webform/abc/def')
        self.assertEqual(formcheck.form_on_page('<a href="/terms">Terms</a><a href="/about">About us</a>', url, broker), '', 'nothing that looks like a form')

    def test_a_form_request_with_only_a_policy_link_gets_the_form_inside_it_once(self):
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        request.update(state='form', via='form', form_url='https://' + formcheck.registered_domain(addresses.email_domain(broker['email'])) + '/privacy-policy/')
        pages_read = []
        read = lambda url, whose: pages_read.append(url) or self.POLICY_PAGE.replace('broker1.example.com', 'unused.example')
        found = formcheck.find_forms_in_policies(self.state, read=read)
        self.assertEqual([f['form'] for f in found], ['https://privacyportal.onetrust.com/webform/abc/def'])
        self.assertEqual(formcheck.request_form(self.state, request), 'https://privacyportal.onetrust.com/webform/abc/def')
        self.assertIn('privacy policy', request['log'][-1])
        self.assertEqual(formcheck.find_forms_in_policies(self.state, read=read), [])
        self.assertEqual(len(pages_read), 1, 'a policy page is read once')
        # A page that cannot be read changes nothing, and is not tried again and again.
        other = self.state['requests'][request['ref']]
        other.update(form_url='https://' + formcheck.registered_domain(addresses.email_domain(broker['email'])) + '/privacy')
        other.pop('policy_read')
        def fail(url, whose):
            raise urllib.error.URLError('timed out')
        self.assertEqual(formcheck.find_forms_in_policies(self.state, read=fail), [])
        self.assertTrue(other['form_url'].endswith('/privacy') and other['policy_read'])

    def test_a_form_request_with_only_their_home_page_gets_the_form_in_their_privacy_policy(self):
        # Their email bounced and their record names no privacy page: the forms page had their home page, whose first
        # form is a quote request. The privacy policy it links to holds the real one.
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        broker.update(website='https://www.broker1.example.com', rights_url='')
        request.update(state='form', via='form')
        request.pop('form_url', None)
        home = ('<html><body><a href="/request-demo/">Get a quote</a><form action="/quote"><input name="email"></form>'
                '<footer><a href="/privacy-policy/">Privacy Policy</a></footer></body></html>')
        policy = self.POLICY_PAGE.replace('https://privacyportal.onetrust.com/webform/abc/def', '/do-not-sell-my-info/')
        pages = {'https://www.broker1.example.com': home, 'https://www.broker1.example.com/privacy-policy/': policy}
        read = lambda url, whose: pages.get(url, '<html></html>')
        found = formcheck.find_forms_in_policies(self.state, read=read)
        self.assertEqual([f['form'] for f in found], ['https://www.broker1.example.com/do-not-sell-my-info/'])
        self.assertIn('home page', request['log'][-1])
        # A policy that links no form is still better than the home page.
        request.pop('form_url'), request.pop('policy_read')
        pages['https://www.broker1.example.com/privacy-policy/'] = '<html><body>Email privacy@broker1.example.com</body></html>'
        self.assertEqual([f['form'] for f in formcheck.find_forms_in_policies(self.state, read=read)], ['https://www.broker1.example.com/privacy-policy/'])

    def test_a_home_page_that_is_the_request_form_itself_is_kept(self):
        request = self.sent_request()
        broker, home = self.state['brokers'][request['broker']], 'https://www.broker1.example.com'
        broker.update(website=home, rights_url='')
        # As older rules left it: the home page was passed over for the policy it links to.
        request.update(state='form', via='form', policy_read='2026-01-01', form_url=home + '/privacy.html')
        request['log'].append('2026-01-01  Their form link was their home page; their privacy policy is ' + home + '/privacy.html, and it links no form.')
        page = ('<html><body><h1>State Rights Request</h1><form method="post"><input type="text" name="first"><input type="email" name="email_address">'
                '<input type="checkbox" value="Please delete my personal information"></form><a href="/privacy.html">Privacy Policy</a></body></html>')
        inbound.read_forms_again(self.state)
        found = formcheck.find_forms_in_policies(self.state, read=lambda url, whose: page)
        self.assertEqual([f['form'] for f in found], [home])
        self.assertEqual((formcheck.known_form(self.state, request), formwatch.not_a_form(self.state, request)), (home, ''))
        self.assertEqual((inbound.read_forms_again(self.state), formcheck.find_forms_in_policies(self.state, read=lambda url, whose: page)), ([], []))
        # A newsletter box, a form with no email address and one inside a comment are no request form.
        for other in ('<form><input name="email">Sign up for news</form><p>We delete your personal information.</p>',
                      '<form><input name="q"> Delete my personal information</form>', '<!--' + page + '-->'):
            self.assertFalse(formcheck.form_here(other), other)

    CHOICE_PAGE = (
        '<html><body><nav><a href="/dsr">English</a><a href="/ger/dsr">Deutsch</a><a href="/forms/contact-us">Contact</a></nav>'
        '<h1>Data Subject Rights</h1><p>Please fill out the appropriate form(s) linked below depending on your relationship with us.</p>'
        '<h3>Notice of Right to Opt Out</h3><p>Opt out by clicking <a href="/dsr-tagging">here</a> for Tagging Data and '
        '<a href="/dsr-combined">here</a> for Panel and Other Data and following the instructions.</p>'
        '<p>Read our <a href="/consumer-health-data-privacy-notice">Consumer Health Data Privacy Notice</a>.</p>'
        '<h3>Tagging Data</h3><p>Measurement data from web tags. <a href="/dsr-tagging">Click here</a> to make a request for this data.</p>'
        '<h3>Panel and Other Data</h3><p>If you joined a panel or answered a survey, <a href="/dsr-combined">click here</a> to make a request.</p>'
        '<h3>Job Applicant Data</h3><p>If you applied for a job, <a href="/dsr-applicants">click here</a>.</p></body></html>')

    def test_a_page_of_several_forms_is_followed_to_the_one_for_you(self):
        # Comscore's: their form link is a page offering one form for their tracking data (it wants a device ID), one for
        # everything else, and one for job applicants. The one for a member of the public is kept.
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        broker.update(website='https://www.broker1.example.com')
        request.update(state='form', via='form', form_url='https://www.broker1.example.com/dsr')
        pages = {'https://www.broker1.example.com/dsr': self.CHOICE_PAGE}
        found = formcheck.find_forms_in_policies(self.state, read=lambda url, whose: pages[url])
        self.assertEqual([f['form'] for f in found], ['https://www.broker1.example.com/dsr-combined'])
        self.assertIn('several forms', request['log'][-1])
        # Reached through their privacy policy, the same.
        request.update(form_url='https://www.broker1.example.com/privacy-policy/')
        request.pop('policy_read')
        pages['https://www.broker1.example.com/privacy-policy/'] = '<p>To exercise your rights, <a href="/dsr">submit a request</a>.</p>'
        found = formcheck.find_forms_in_policies(self.state, read=lambda url, whose: pages[url])
        self.assertEqual([f['form'] for f in found], ['https://www.broker1.example.com/dsr-combined'])
        # A tracking-data or job-applicant form is never taken for yours, even on a policy page.
        url = 'https://www.broker1.example.com/privacy'
        self.assertEqual(formcheck.form_on_page('<p><a href="/dsr-applicants">Job applicant request form</a></p>', url, broker), '')

    def test_a_form_page_that_only_says_fill_in_the_form_below_is_left_alone(self):
        broker = {'name': 'Broker One', 'website': 'https://www.broker1.example.com'}
        url = 'https://www.broker1.example.com/privacy-request'
        page = ('<p>Fill out the form below to make a request.</p><form><input name="email"></form>'
                '<a href="/rights">Your rights</a><a href="/opt-out">Opt out</a>')
        self.assertEqual(formcheck.form_among_forms(page, url, broker), '')
        # A choice with no single clear winner keeps the page as it is too.
        both = ('<p>Choose the appropriate form.</p><h3>Panel</h3><a href="/dsr-a">here</a><h3>Survey</h3><a href="/dsr-b">here</a>')
        self.assertEqual(formcheck.form_among_forms(both, url, broker), '')

    def test_a_use_our_form_reply_keeps_its_link_and_checkform_reads_it(self):
        request = self.sent_request()
        result = replies.read_reply(self.state, request['ref'], 'This mailbox is not monitored. Please submit your deletion request through our privacy portal: https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual(result['form'], 'https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual(formcheck.request_form(self.state, request), 'https://privacyportal.onetrust.com/webform/t/delete')
        with mock.patch.object(formcheck, 'read_page', return_value=ONETRUST_FORM) as read:
            found = formcheck.form_check(self.state, request['ref'])
        self.assertEqual(read.call_args[0][0], 'https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual(found['needs'], ['identity document', 'phone number'])
        self.assertEqual(request['form_check']['needs'], ['identity document', 'phone number'])
        page = Path(pages.write_forms_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('href="https://privacyportal.onetrust.com/webform/t/delete"', page)
        self.assertIn('What it asks:', page)
        with self.assertRaises(errors.Oops):
            formcheck.form_check(self.state, 'req-00000000')
        with mock.patch.object(formcheck, 'read_page', side_effect=urllib.error.URLError('timed out')):
            with self.assertRaises(errors.Oops):
                formcheck.form_check(self.state, request['ref'])
        with mock.patch.object(formcheck, 'read_page', side_effect=http.client.IncompleteRead(b'part')):
            with self.assertRaises(errors.Oops):
                formcheck.form_check(self.state, request['ref'])
        lower = formcheck.html_form_fields('<form><label for="d">Date of birth (required)</label><input id="d" name="dob"></form>')
        self.assertEqual(lower['fields'][0]['label'], 'Date of birth')
        self.assertEqual(lower['fields'][0]['required'], 'yes')


class AddressTests(unittest.TestCase):
    def test_a_long_dash_or_an_accented_letter_goes_out_as_a_browser_sends_it(self):
        self.assertEqual(formcheck.as_sent('https://a.example/privacy\u2013form?q=\u00e9&x=%20#y'), 'https://a.example/privacy%E2%80%93form?q=%C3%A9&x=%20#y')
        self.assertEqual(formcheck.as_sent('https://a.example/plain'), 'https://a.example/plain')
        with self.assertRaises(errors.Oops):  # in plain letters it could name another site
            formcheck.as_sent('https://ex\u00e4mple.example/form')

    def test_a_mark_that_turns_letters_around_is_left_out_of_a_name(self):
        self.assertEqual(addresses.printable('Acme \u202egro.live\u2066 Inc'), 'Acme gro.live Inc')
