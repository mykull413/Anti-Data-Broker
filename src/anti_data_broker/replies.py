"""Reading what a broker wrote back: what the excuse means, and what to answer."""

import json
import re
import urllib.parse

from . import addresses, clock, errors, formcheck, inbound, laws, mailboxes, outbound, pages, person, records, registry, roster, rounds, storage, templates, tracker


# They say you are opted out or suppressed, which closes a request like a deletion does. Read after every demand and
# refusal. A "do not sell" opt-out alone is not here: it leaves the deletion open (SALE_ONLY).
SUPPRESSION = (r'\b(?:(?:has|have) (?:now |since |already )?been (?:successfully )?(?:suppressed|opted[- ]out)'
               r'|(?:was|were|is now|are now) (?:suppressed|opted[- ]out)'
               r"|we(?: have|['’]ve)? (?:now |already )?(?:suppressed|opted you out)"
               r'|opt[- ]?out request (?:has been|was) (?:processed|completed)'
               r'|successfully opted[- ]out|(?:^|(?<=[.!;] ))(?:your )?opt[- ]?out (?:is |was )?(?:successful|completed?|success)(?=[.!;]|$)'
               # On their suppression list, said as done: "it has been added to our suppression list", "we've added this email
               # address to our suppression list", "is suppressed in our datasets". "Will be added" and "if you are added" have
               # not happened.
               r'|(?:has|have) (?:now |already )?been added to (?:our|the|its|their) (?:internal |global |permanent )?(?:suppression|opt[- ]?out) lists?'
               r'|(?:has|have) (?:now |already )?been placed on (?:our|the|its|their) (?:internal |global |permanent )?(?:suppression|opt[- ]?out) lists?'
               r"|(?:we(?: have|['’]ve)?|and(?: have)?) (?:now |also )?added (?:you|your|this|the|them|their)\b[^.!?;]{0,60}? to (?:our|the|its) (?:internal |global |permanent )?(?:suppression|opt[- ]?out) lists?"
               r'|(?:is|are) suppressed (?:in|from) (?:our|its|their|all)\b)\b')

EXTRA_DETAILS = r'(?:additional|more|further) (?:information|details|identifiers)\b'
# More ways a broker asks for details, beside the rule below that reads "we need" and "please provide": a demand it
# misses is left for you to read, and "without additional information we are unable to locate your records" was read
# as nothing held, which closes the request.
MORE = r'(?:additional|more|further) (?:information|details|identifiers)'
GIVE = r'(?:provid(?:e|ing)|send(?:ing)?|suppl(?:y|ying)|submit(?:ting)?|giv(?:e|ing)|shar(?:e|ing)|forward(?:ing)?|furnish(?:ing)?|reply|respond|let us (?:have|know)|tell us|specify)'
# The words between who asks and what is asked for. "We need more time, and more information will follow" asks for nothing.
THEN = r'(?:(?!\b(?:time|days|weeks|hours)\b)[^.!?;,]){0,60}?'
ASKS_FOR_MORE = (
    # "Please supply further details", "could you let us have more details".
    r'\b(?:please|kindly|(?:could|can|would|will) you)\b[^.!?;]{0,40}?\b' + GIVE + r'\b[^.!?;]{0,60}?\b' + MORE + r'\b'
    # "You will need to provide more details", "once you send additional information".
    r'|\byou (?:(?:can|could|may|must|should|will|would|have to|need to|will need to|are (?:asked|required) to) )*' + GIVE + r'\b[^.!?;]{0,60}?\b' + MORE + r'\b'
    # Who asks comes first: "we still need some", "we must ask you for", "our team requires". "You may request more
    # information" asks the other way, so "request" and "ask" count only after "we".
    r'|\b(?:we|i)(?: (?:will|would|may|might|must|do|did|still|also|now|first|just|kindly|respectfully|are|were|have|had))*'
    r' (?:need(?:ed)?|requir(?:e|ed|ing)|request(?:ed|ing)?|ask(?:ed|ing)?)\b' + THEN + r'\b' + MORE + r'\b'
    r'|\b(?:needs|requires)\b' + THEN + r'\b' + MORE + r'\b'
    # In the passive: "further identifiers, such as a device ID, are required", "more information needed:".
    r'|\b' + MORE + r'\b[^.!?;]{0,60}?\b(?:(?:is|are|was|were|will be|would be|may be|remains?) (?:still |also |now )?(?:required|needed|necessary|requested)\b'
    r'|(?:required|needed|requested)(?= *(?:[.!?;:]|$)))'
    # "The additional information we requested", "more details from you", "without further information we cannot".
    r'|\b' + MORE + r' (?:(?:that )?we (?:have |had )?(?:requested|asked for|need|require)|from you)\b'
    r'|\bwithout (?:any |the |this |that |such )?' + MORE + r'\b'
    # "See the attached form for further details and reply with your date of birth" points to a page and then asks.
    r'|\b' + MORE + r'\b[^.!?;]{0,40}?\b(?:and|then) (?:please )?(?:reply|respond|send|provide|return)\b'
    # "Our request for additional information", but not yours.
    r'|(?<!\byour )\brequest for ' + MORE + r'\b')

# An acknowledgement can include instructions for filing the request elsewhere (#199, #224).
# Keep the action and its purpose together. A status page or an optional portal leaves a receipt alone.
FORM_REDIRECT = (
    r'\b(?<!not )only accepts? (?:privacy )?requests? submitted (?:via|through|using) (?:our|the|its) privacy (?:request )?form\b'
    r'|\b(?:this|the) (?:e-?mail address|mailbox|inbox) is not one of (?:our|the) (?:approved|designated) '
    r'(?:methods|channels) for (?:submitting )?(?:privacy|deletion|removal) requests\b'
    r'|\b(?:your (?:privacy )?request|(?:privacy|deletion|removal) requests?|requests? for (?:deletion|erasure|removal)) '
    r'(?:must|can only) (?:be (?:submitted|filed)|originate) (?:separately )?(?:through|via|using) (?:our|the) '
    r'(?:(?:self[- ]service |privacy )?(?:portal|request form)|self[- ]service options? on (?:our|the) website)\b'
    r'|\be-?mail is not (?:one of (?:our|the)|an?) (?:approved|accepted|designated) (?:methods?|channels?) for (?:submitting )?(?:privacy |deletion |removal )?requests\b'
    r'|\b(?:fastest|quickest|easiest) way to have your (?:privacy )?request processed is (?:through|via) '
    r'(?:our|the) (?:self[- ]service |privacy )?portal\b'
    r'|(?:^|(?<=[.!?] ))to be removed from our commercial dataset,? please visit\b'
    r'|^(?:please )?visit our privacy choices portal[.!]?$'
)
# Issue 199: "[Company] has now erased this data from its systems" says the deletion with the company as its subject, which
# read as unclear, and then as "use our form" when an opt-out page for device data followed. Only data, and only said as
# done: "you have removed", "may have deleted", "will have erased" and "has removed your request" say no deletion happened.
ERASED_BY_NAME = (r'(?<!\byou )(?<!\bmay )(?<!\bmight )(?<!\bcould )(?<!\bshould )(?<!\bwould )(?<!\bwill )(?<!\bmust )'
                  r'\b(?:has|have) (?:now |since |already )?(?:deleted|removed|erased) (?:all (?:of )?)?(?:this|that|these|those|the|your|such)'
                  r'(?: personal)? (?:data|information|records?|details)\b')
# Having data at all, not keeping or using it: see the rule for issue 199 below.
OWNS = r'(?:owns?|controls?|(?:has|have) access to|possess(?:es)?)'

# The local part of a mailbox meant for privacy requests, when a reply lists one per team.
PRIVACY_INBOX = r'(?:privacy|dpo|gdpr|ccpa|dsar|dsr|data[._-]?(?:protection|privacy|requests?)|opt-?out|removals?)[\w.+-]*@'
# What a company does with data it has: "no personal data ... is stored, processed or used".
KEPT = r'(?:stored|held|processed|used|kept|retained|maintained)'
# "We have marked this request as completed", "we have taken action per your request": a ticket is closed, and no deletion is
# named. So it counts only where nothing else in the reply asks, refuses or sends you elsewhere (see classify).
A_REQUEST = r'(?:this |your |the )?(?:(?:privacy|deletion|removal|erasure|data) )?request'
MARKED_COMPLETE = (r'\b(?:(?:we have|we\'ve) (?:now |since |already )?(?:marked ' + A_REQUEST + r' (?:as )?(?:complete|completed|processed)'
                   r'|taken (?:the |appropriate |necessary |required |requested )?action (?:as )?per ' + A_REQUEST + r')'
                   r'|(?:this|your|the) (?:(?:privacy|deletion|removal|erasure|data) )?request (?:has been|was) (?:now |since |already )?marked (?:as )?(?:complete|completed|processed)'
                   # "Delete Request: We have searched our records and resolved this request."
                   r'|we have searched our records and resolved ' + A_REQUEST + r')'
                   r'(?: (?:with|using|based on) the (?:information|details) (?:you )?provided)?(?= *(?:[.!?;]|$))')
# "Your request to opt out of the sale of your information has been processed. No further action is needed": an opt-out alone
# leaves the deletion open, but here they say they are finished. Not where a deletion is mentioned: that may still be to come.
# "Your Opt-Out Request was resolved."
OPT_OUT_FINISHED = (r'^(?!.*\b(?:delet|eras)).*\byour opt[- ]?out request (?:was|has been) (?:resolved|completed|fulfilled)(?= *(?:[.!;]|$))|'
                    r'^(?!.*\b(?:delet|eras))(?=.*\brequest to opt[- ]?out\b[^.!?;]{0,120}?\bhas been (?:processed|completed)(?= *[.!;]))'
                    r'.*\bno (?:further|additional|other) action is (?:needed|required|necessary)(?: (?:for|on|regarding) (?:this|your) request| (?:from|by) you| on your (?:part|end))?(?= *(?:[.!;]|$))')
# "I cannot locate a matching record" and "we have not been able to locate or verify any personally identifiable information
# associated with you in our records". Each ends its sentence. A search that lacks something ("without your address we cannot
# locate a record") found nothing out, and a reply that also asks a question, asks you to send something or goes on looking is left to the
# other rules.
LACKING = r'(?![^.!?;]{0,300}\b(?:without|unless|until|because|since|as|if|so|therefore|only|based|yet|still)\b)'
ASKS_NOTHING = r'^(?!.*\?)(?!.*\bwill (?:\w+ )?(?:review|search|check|look|continue|investigate)\b)(?!.*\b(?:please|kindly|you (?:must|need to|will need to|have to)) (?:\w+ )?(?:provide|send|supply|share|give|reply|respond|confirm|verify|submit|complete|resubmit)\b)'
NOTHING_LOCATED = (
    ASKS_NOTHING + r'(?:.*?[.!?;] )??' + LACKING + r'[^.!?;]{0,160}?'
    r'(?:\b(?:we|i) (?:cannot|can ?not|can[\'’]?t) (?:locate|find) (?:a|any) (?:matching )?(?:personal )?(?:records?|data|information|match)'
    r'|\b(?:we|i|but|and) do not have (?:these|those|your) (?:personal )?(?:details|data|information|records?) (?:in|on|within) our (?:systems?|records|databases?|files)'
    r'|\b(?:we|i) have not been able to (?:locate|find|identify)(?: or (?:locate|find|identify|verify))? any personal(?:ly identifiable)? (?:information|data) (?:associated with|relating to|about|on) you)'
    r'(?: (?:in|on|within) (?:our|its|their) (?:systems?|records|databases?|files))?(?= *(?:[.!;]|$))')
# "We do not hold any personal data associated with this individual", said of you as of a third person. Who holds nothing has
# to be them, and the sentence ends there.
NOTHING_ON_THIS_PERSON = (
    r'(?<!\bwhen )(?<!\bonce )(?<!\buntil )(?<!\bif )\b(?:we|our (?:systems?|records|databases?|files)) (?:do|does) not (?:currently )?(?:have|hold|store|possess) any (?:personal )?(?:data|information|records?) '
    r'(?:matching|associated with|relating to|concerning|about) (?:this|the) (?:individual|person|consumer|data subject)(?: (?:in|on|within) (?:our|its|their) (?:systems?|records|databases?|files))?(?= *(?:[.!;]|$))')
# What a broker's reply usually means. Checked in this order; the first match wins.
# A German reply that nothing about you was found: "konnten wir keinen aktiven, auf die u. g. Person eindeutig zuordenbaren
# Datensatz in unseren aktuell verarbeiteten Beständen feststellen". No other rule here reads German, so nothing else would
# catch a demand beside it: the whole reply is passed over, and stays unclear, when it asks for details or a form, is still
# looking, takes something back ("jedoch"), or when its search waits on something ("da Sie keine Anschrift angegeben haben").
# The sentence is spelled out word by word: "keine falschen Daten", "keine weiteren Daten", "keine Verstöße ... Ihrer Daten
# festgestellt", "außer Ihrem Namen haben wir keine Daten" and one list only all say that something is held.
# A point after one letter ("u. g.", "z. B.") does not end the sentence. "keine" is looked for first, so that a reply in
# another language costs one look.
GERMAN = r'(?:[^.!?;]|(?<=\b[a-zäöü])\.)'
GERMAN_YOU = r'(?:(?:zu|über|von) (?:ihrer person|ihnen|sie) )'
GERMAN_WHERE = r'(?:(?:in|unter) unse?re[mn] (?:aktuell )?(?:verarbeiteten )?(?:systeme?n?|beständen|datenbeständen|datenbestand|datenbank(?:en)?) )'
NOTHING_IN_GERMAN = (
    r'^(?=.*\bkeine)'
    r'(?!.*\b(?:bitten?|benötigen|brauchen|erforderlich|(?:können|könnten|senden|schicken|teilen|nennen|geben|füllen|reichen|übermitteln|bestätigen|klicken|nutzen) sie)\b'
    + GERMAN + r'{0,160}?(?:anschrift|adresse|geburtsdatum|ausweis|formular|identität|nachweis|angaben|informationen|nummer|link)\w*)'
    r'(?!.*\b(?:da|weil|ohne|wenn|falls|sofern|solange|bevor)\b' + GERMAN + r'{0,160}?\b(?:(?:konnten|können|haben) wir|wir (?:konnten|können|haben))\b)'
    r'(?!.*\b(?:noch nicht|wir prüfen|prüfen wir|jedoch|allerdings|aber|bitte (?:teilen|senden|schicken|nennen|geben|übermitteln|bestätigen|antworten|füllen|nutzen|klicken))\b)'
    r'(?:.*?(?:[.!?;:]|\b(?:herr|frau|damen und herren|guten tag|hallo)\b[^.!?;:,]{0,60},) )??'
    r'(?=' + GERMAN + r'{0,300}?\b(?:person|ihnen|über sie)\b)'
    r'(?:(?:auf (?:grundlage|basis)|anhand) der (?:von ihnen )?(?:vorliegenden|angegebenen|genannten|übermittelten) [a-zäöüß-]{1,40},? )?' + GERMAN_YOU + r'?'
    r'(?:konnten wir|wir konnten|haben wir|wir haben|(?:es )?(?:sind|wurden)) (?:' + GERMAN_YOU + '|' + GERMAN_WHERE + r'){0,2}keine[nr]? '
    r'(?:(?:aktiven?|personenbezogenen?|persönlichen?|passenden?|entsprechenden?|übereinstimmenden?),? |auf (?:die|ihre) (?:[uo]\. ?g\. |(?:oben |unten )?genannte )?person (?:eindeutig )?(?:zuordenbaren|bezogenen) ){0,3}'
    r'(?:datens(?:atz|ätze)|daten|eintr(?:ag|äge)|informationen) (?:' + GERMAN_YOU + '|' + GERMAN_WHERE + r'){0,2}'
    r'(?:feststellen|finden|ermitteln|festgestellt|gefunden|ermittelt|gespeichert)(?= *(?:[.!;]|$))')
REPLY_RULES = [
    ('bounced', r'\b(?:undeliverable|delivery (?:status notification|has failed|failed|incomplete)|could ?n[o\']t be delivered|undelivered mail returned|failed permanently|host or domain name not found|address (?:not found|couldn\'?t be found)|mailbox (?:unavailable|not found|is full)|user unknown|no such (?:user|recipient|address)|recipient address rejected|mailer-daemon)\b'),
    # A deletion they state. "Processed" and "completed" say less and are read further down, after the demands.
    ('done', r'\b(?:has|have) (?:now |since |already )?been (?:deleted|removed|erased)\b|\b(?:we have|we\'ve) (?:now |since |already )?(?:deleted|removed|erased)\b|\bwe (?:deleted|removed|erased)\b|\b(?:was|were) (?:deleted|removed|erased)\b|\bsuccessfully (?:deleted|removed)\b|\byour (?:personal )?(?:information|data|records?) (?:has|have) been (?:successfully )?expunged\b|' + ERASED_BY_NAME),
    ('use_form', r'\bto submit (?:a |your )?(?:data )?(?:deletion|privacy|removal) request,? (?:please )?click (?:on )?the following link\b'),
    # Clicking a link counts only when it is to verify or confirm something: "click the link on an ad to opt out" or
    # "use the link below to tell us more" is not a confirmation.
    ('click_link', r'\b(?:click|follow|open|use) (?:on )?(?:the|this|our) (?:following )?(?:link|button)\b[^.!?]{0,80}\b(?:verif|confirm|validat|activat|continue|proceed)|\b(?:verif|confirm|validat|activat)[a-z]*\b[^.!?]{0,80}\b(?:click|follow|open|use) (?:on )?(?:the|this|our) (?:following )?(?:link|button)\b|\bverification (?:link|code)\b|\b(?:one[- ]time|validation) (?:pass)?(?:code|pin|password)\b|\b(?:verify|confirm) your e-?mail\b|\b(?:verify|confirm)\b[^.!?]{0,60}\b(?:link|button)\b'),
    ('wants_id', r'\b(?:government[- ]issued|photo id|driver\'?s licen[cs]e|passport|identity document|proof of identity|copy of (?:your )?id|notari[sz]ed)\b'),
    ('wants_details', r'\b(?:(?:would you mind|could you|please|kindly)(?: please)? (?:provid(?:e|ing)(?: us with)?|send(?:ing)?(?: us)?|confirm(?:ing)?) (?:the |your )?|we (?:will )?(?:need|require) your )[^.!?;]{0,70}\b(?:post ?code|postal address)\b'),
    # The direction matters: "we need" and "you provide" ask for details. "You need" and "we provide" offer them.
    ('wants_details', r'(?:\b(?:we|i)(?: will|[\'’]ll)? (?:need|require|request)|\bwe are (?:requesting|asking for)'
                      r'|(?:^|(?<=[.!?;:,] )|\b(?:please|kindly|you(?: must| need to| have to)?) )(?:provide|send|give|share|submit|reply with|respond with))'
                      r' (?:us (?:with )?)?(?:a few |some |any |the following )?' + EXTRA_DETAILS
                      + r'|\b' + EXTRA_DETAILS + r' (?:is|are) (?:needed|required|necessary)\b'
                      + r'|\b(?:previous|prior|earlier) request for ' + EXTRA_DETAILS + r'[^.!?;]{0,60}\b(?:not|never) answered\b'
                      + r'|' + ASKS_FOR_MORE),
    # "Your request has not been processed due to lack of accurate postal information" waits for the details; it read as a
    # refusal, so the answer argued instead of giving them.
    ('wants_details', r'\b(?:insufficient|not (?:have )?(?:sufficient|enough)|(?:do|does) not have (?:sufficient|enough)) information\b'
                      r'|\b(?:due to|because of|owing to) (?:a |the )?lack of (?:accurate |sufficient |complete |valid |correct )?(?:postal |address |contact |identifying |personal )?(?:information|details)\b'
                      r'|\b(?:please (?:provide|reply with|send)|and reply with your)\b[^.!?]{0,80}\b(?:date of birth|address|phone|full name)\b'
                      # "To complete your request, please reply to this email with your date of birth." Only as what the request
                      # itself needs: "to appeal, please reply with your name and case number" comes with an answer.
                      r'|(?:^|[.!?;:] )(?:(?:in order )?(?:for us )?to (?:complete|process|continue|proceed|verify|fulfil+|honou?r|locate|identify|find|finish)\b[^.!?;:]{0,100}?,? )?please reply to this e-?mail with\b'
                      r'(?![^.!?;]{0,140}?\b(?:reasons?|appeal|case number|if)\b)[^.!?;]{0,140}?\byour (?:full )?(?:(?:first and last )?name|street address|postal address|home address|date of birth|phone number)\b'
                      r'|\bwe(?: will|[\'’]ll)? (?:need|require) (?:your|the|you to provide)\b[^.!?]{0,40}?\b(?:date of birth|address|phone|full name)\b'
                      r'|\bwe(?: will|[\'’]ll)? (?:need|require) an? (?:(?:full|complete|current|valid|physical) ){0,2}(?:(?:mailing|postal|street|home|e-?mail) address|phone number|date of birth)\b'
                      r'|\bthe (?:(?:one|single|only) )?(?:(?:further|additional|more|other) )?detail (?:that )?we (?:(?:will|still|also|just) )?(?:need|require) (?:is|would be)\b[^.!?]{0,60}\b(?:address|postcode|postal code|date of birth|phone|full name|e-?mail)\b'
                      # The page of your own listing: "we need the link to your profile page".
                      r'|\bwe(?: will|[\'’]ll)? (?:need|require) (?:the|a|your) (?:link|url) (?:to|of|for) (?:your|the) (?:[\w-]+ ){0,2}?(?:profile|listing)\b'
                      r'|\bplease (?:reply|respond)(?: to this e-?mail)? with the following\b[^.!?;]{0,80}?\b(?:profile |listing )(?:url|link)\b'
                      r'|\b(?:need|have) to (?:gather|collect|obtain) (?:a few |some )?(?:extra|additional|more|further) details\b|\bplease (?:respond|reply) with the (?:following )?(?:information|details)\b'
                      # Issue 199: "please provide the information below that applies to your relationship with [company]".
                      r'|\bplease (?:provide|send|give)(?: us)? the (?:following (?:information|details)|(?:information|details) below)\b'),
    # A deadline followed by the confirmation URL, even without the word "link" (#199, #251).
    # A URL elsewhere in the sentence may just point to a privacy policy.
    ('click_link', r'\bplease (?:confirm|verify)(?: your request)? within (?:the next )?\d{1,3} (?:minutes?|hours?|days?) *: *<?https?://'),
    # A scoped search or one still in progress cannot settle the whole request.
    ('no_record', r'\b(?:we )?do not hold (?:you|your personal data) on our database(?= *(?:[.!?;]|$))'
                  r'|\b(?:do|does) not (?:have|hold) any (?:matching (?:records?|data|information)|personal (?:records?|data|information) (?:about|on|for|relating to) you)(?= *(?:[.!?;]|$))'
                  r'|\b(?:am|was|been) unable to (?:locate|find) any (?:matching )?(?:personal )?(?:records?|data|information)\b(?: to erase| (?:matching|relating to) (?:your details|the details provided))?(?= *(?:[.!?;]|$))'
                  # "No data stored in cookies" and "no data stored yet" go on, and are not read here.
                  r'|\bthere is no (?:personal )?(?:data|information) (?:stored|held)(?: (?:about|on|for|relating to) you)?(?= *(?:[.!;]|$))'
                  r'|\bno evidence of (?:pii|personal data) (?:data )?processing based on the information supplied\b'),
    # "Based on the information you provided, we were unable to accurately locate a matching record in our databases."
    ('no_record', r'\bwe (?:were|are|have been) unable to (?:accurately|positively|successfully) (?:locate|find) (?:a|any) matching (?:personal )?(?:records?|data|information)'
                  r'(?: (?:in|on|within) (?:our|its|their) (?:systems?|records|databases?|files))?(?= *(?:[.!?;]|$))'),
    # "We do not have any personal data in our systems which matches the personal data provided": where they looked comes first.
    ('no_record', r'\b(?:do|does) not (?:currently )?(?:have|hold|store) any (?:personal )?(?:data|information|records?) (?:in|on|within) (?:our|its|their) (?:systems?|records|databases?|files) '
                  r'(?:which|that) (?:match(?:es)?|relates? to|corresponds? (?:to|with)|(?:is|are) (?:associated with|linked to|about))\b(?![^.!?]*\byet\b)'),
    ('no_record', NOTHING_IN_GERMAN),
    ('no_record', NOTHING_LOCATED),
    ('no_record', NOTHING_ON_THIS_PERSON),
    ('wants_details', r'\b(?:send|give|provide) us (?:with )?(?:the|your) (?:complete|full) (?:street|mailing|postal|home) address\b'),
    # "To complete this request, please reply with the complete U.S. mailing address you would like us to act on."
    ('wants_details', r'\bplease (?:reply|respond) with (?:the|your) (?:(?:complete|full|current) )?(?:u\.?s\.? )?(?:street|mailing|postal|home) address\b'),
    # A privacy service's result line, and a company with nothing to take out: each said as finished.
    ('no_record', r'\boutcome:? no matching (?:data|records?|information) (?:was |were )?found\b|\bwe have nothing to (?:remove|delete|erase) from our (?:systems?|records|databases?|files)\b(?![^.!?;]*\b(?:yet|so far)\b)'),
    ('done', r'\b(?:this|your request) (?:was|has been) actioned(?: on \d[\d/.-]*)?(?= *(?:[.!?;]|$))'),
    # Nothing held is about you, not about your request: "no record of the consumer request you sent", "no information
    # about your request yet" and "did not identify any records yet" leave the request open.
    # The search is theirs: "your email did not identify any personal data we could match" is a refusal.
    ('no_record', r'\b(?:found no|did not (?:locate|find)|(?:were|are|was|is|am) unable to (?:locate|find)|could not (?:find|locate)|no records? (?:matching|found|were found|was found))\b[^.!?]{0,120}\b(?:records?|information|data|match)|\b(?:have|has|hold|holds) no (?:personal )?(?:records?|data|information)\b|\b(?:provided|returned|produced) no (?:results|matches)\b|\bnot (?:found|located) (?:in|on|within) our (?:systems?|records|databases?|files|platforms?|(?:web)?sites?|services?)\b|\bnothing (?:matched|was found)\b|\b(?:(?:do|does) not|don[\'’]?t|doesn[\'’]?t) (?:have|hold) (?:any )?(?:of your )?(?:records?|data|(?:personal )?information)\b[^.!?]{0,60}\b(?:about|on|for|matching|associated)\b(?!\s+(?:your|the|this|that) (?:request|enquiry|inquiry|ticket)\b)(?![^.!?]*\byet\b)'
                  # "... any personal data relating to you (in its database)", or "matching the identifiers you provided (email
                  # address)", and the sentence ends: not "for longer than needed", "other than ..." or "in our marketing database".
                  r'|\b(?:do|does) not (?:currently )?(?:have|hold|store|possess) any (?:personal )?(?:data|information|records?) (?:matching|associated with|relating to|concerning|about) (?:you|the (?:identifiers|details|information|name|e-?mail address(?:es)?) you (?:provided|gave|sent|supplied))'
                  r'(?: (?:in|on|within) (?:our|its|their) (?:systems?|records|databases?|files)| under (?:these|those|the (?:provided|given)) (?:identifiers|details))?(?: \([^().!?]{1,40}\))?(?= *(?:[.!?;]|$))'
                  # "We do not hold any of your data", and "the information mentioned in your message cannot be found in our database".
                  # What cannot be found is what you gave them, and the sentence ends there: "information about your request cannot be
                  # found" is about the letter, and "... in our database, so we cannot verify you" goes on to say something else.
                  r'|\bwe do not (?:have|hold|store) any of your (?:personal )?(?:data|information|records?)(?: (?:in|on|within) our (?:systems?|records|databases?|files))?(?= *(?:[.!;]|$))'
                  r'|\b(?:your e-?mail address(?:es)?|the (?:information|data|details|identifiers?) (?:that )?'
                  r'(?:you (?:have )?(?:provided|gave|given|sent|supplied|mentioned)|(?:mentioned|provided|given|contained|included|listed) in your (?:message|e-?mail|letter|request)))'
                  r' (?:can ?not|can[\'’]?t|could not|couldn[\'’]?t) be (?:found|located) (?:in|on|within) our (?:systems?|records|databases?|files)(?= *(?:[.!;]|$))'
                  r'|\b(?:do|does) not (?:have|hold|store) any (?:personal )?data(?: records?)? in this (?:regard|respect)\b(?![^.!?]*\byet\b)'
                  r'|\b(?:do|does) not (?:have|hold) (?:a|any) record of (?:the |this )?(?:consumer|individual|person|data subject)\b(?![\'’]|\s+requests?\b)'
                  r'|\b(?:we|i|our [\w-]+) did not identify any (?:personal )?(?:data|information|records?)\b(?!\s+yet\b)'
                  r'|\b(?:do|does|did) not contain (?:any )?(?:personal )?(?:data|information|records?) (?:attached to|matching|associated with|linked to|connected to)\b'
                  # Only your address, name or data "does not exist": a reference number or a mailbox that does not exist says nothing
                  # about what they hold. "We don't see any account" is left out: a listing needs no account, and "no account, so we
                  # cannot verify you" is a refusal. "If you don't see any records about you" asks you to look; it says nothing is held.
                  r'|\b(?:e-?mail(?: address)?|address|name|data|information|details|records?|profile)\b[^.!?]{0,60}?\b(?:does|do) not exist in our (?:systems?|records|databases?|files)\b'
                  r'|(?<!\bif you )(?<!\bif we )\b(?:do not|don[\'’]?t|did not|didn[\'’]?t) (?:see|find|locate) any (?:records?|data|information|profiles?)\b'),
    # Issue 199: "No data found based on the identifiers you provided", with the noun first. Only a finished search that
    # names what was searched for: "no data was found yet" is set aside above, and bare "no data" may be about the letter.
    ('no_record', r'\bno (?:personal )?(?:data|information|records?) (?:was |were )?(?:found|located|identified)(?: (?:in|on|within) (?:our|its|their) (?:systems?|records|databases?|files))? (?:based on|for|matching|associated with) (?:the |your )?(?:identifiers|details|information|name|e-?mail address(?:es)?|data) (?:you )?(?:provided|gave|supplied|sent)\b'),
    # "No personal data associated with the details you provided is currently stored, processed, or used by the Company":
    # the noun first again, and the search named by what you gave them. "is not yet stored" is set aside above. Only where
    # the sentence ends there or goes on to a new clause: "is stored longer than necessary", "is stored outside the EU" and
    # "is held by third parties" say something is held.
    ('no_record', r'\bno (?:personal )?(?:data|information|records?) (?:associated with|relating to|related to|matching|linked to) (?:the |your )?(?:identifiers|details|information|name|e-?mail address(?:es)?|data)'
                  r'(?: (?:that )?(?:you (?:have )?)?(?:provided|gave|supplied|sent))? (?:is|are|was|were) (?:currently |presently )?' + KEPT + r'(?:(?:, (?:(?:or|and) )?| (?:or|and) )' + KEPT + r')*'
                  r'(?: by (?:us|(?:the|our) (?:company|organi[sz]ation)(?: (?!(?:for|after|before|beyond|but|except|in|longer|only|other|outside|than|unless|with|without)\b)[\w&\'’-]+){0,5}))?'
                  r'(?: (?:in|on|within) (?:our|its|their) (?:systems?|records|databases?|files))?(?= *(?:[.!?;]|$)|,? and (?:no|we|your|there)\b)'),
    # Issue 199: "[Company] does not maintain any report related to you or that includes your personal information", and
    # "we do not have a name-based consumer record that can be located, deleted, or placed on a permanent suppression list
    # using the personal identifiers provided in your request". A report or record about you, to the end of the sentence, or
    # one that cannot be found with what you gave them: "we do not maintain any records of your request" is about the
    # letter, "any report related to you for longer than 30 days" still keeps one, and a search "yet" or "so far" goes on.
    ('no_record', r'\b(?:do|does) not (?:currently )?(?:maintain|keep|have|hold) any (?:consumer )?(?:reports?|records?|files?|profiles?) (?:related to|relating to|about|on|concerning) you'
                  r'(?: or (?:that )?(?:includes?|contains?) (?:any of )?your (?:personal )?(?:data|information))?(?= *(?:[.!?;]|$))'
                  r'|\b(?:do|does) not (?![^.!?;]{0,300}?\b(?:yet|so far|still)\b)(?:have|hold|maintain) (?:a|any) (?:[\w-]+ ){0,2}?records? that (?:can|could) be (?:located|found|identified|matched)\b'
                  r'[^.!?;]{0,120}?\b(?:using|with|from|based on) (?:the|your) (?:personal )?(?:identifiers|details|information) (?:you )?(?:provided|gave|supplied|sent)\b'),
    # "Your information is not in our system", "there is no data stored in [company] with the email address provided" and
    # "the details you provided do not correspond to any records in our system" read as receipts, so the tool chased a
    # broker that had answered. Each names where they looked or what they looked with, and the sentence ends there: "not in
    # our system yet", "if your information is not in our system, ..." and "do not match any records in our system, so we
    # cannot verify you" say something else.
    ('no_record', r'(?<!\bif )\byour (?:personal )?(?:information|data|details|records?) (?:is|are) not (?:held |stored )?(?:in|on|within) our (?:systems?|records|databases?|files)(?= *(?:[.!?;]|$))'
                  r'|\bno (?:personal )?(?:data|information|records?) (?:is |are )?(?:stored|held|kept) (?:in|on|within|by) [^.!?;]{1,60}? (?:with|for|under|matching|associated with) (?:the|your) '
                  r'(?:e-?mail address(?:es)?|identifiers|details|information|name)(?: (?:you )?(?:provided|gave|supplied|sent))?(?= *(?:[.!?;]|$))'
                  r'|\b(?:do|does|did) not (?:correspond|match) (?:to |with )?any (?:of our )?(?:records?|data|entries|profiles?) (?:in|on|within) our (?:systems?|records|databases?|files)(?= *(?:[.!?;]|$))'),
    # Issue 199: "Your request has been honored" says it is done. Read here, after the demands and what says nothing is held,
    # and only where the sentence ends: "honored to the extent we hold data", "honored in part" and "honored, and it will be
    # deleted within 30 days" say less.
    ('done', r'\b(?:(?:this|your|the) (?:(?:privacy|deletion|removal|erasure|data) )?request (?:was|has (?:now )?been) (?:fully |successfully )?honou?red'
             r'|we(?: have|[\'’]ve) (?:now )?(?:fully |successfully )?honou?red (?:this|your|the) (?:(?:privacy|deletion|removal|erasure|data) )?request)'
             r'(?= *(?:[.!?;]|$))'),
    # "Your request has been processed" is done too, but it names no deletion, and a reply that goes on to ask for an ID, a
    # click or more details is not finished: "processed. We require a copy of your ID" closed the request before the demand
    # was read. Read here for the same reason as "honored", so a demand or a reply that nothing is held comes first.
    # "We processed and completed the deletion request" and "we have complied with your request and removed your information".
    ('done', r'\bwe (?:processed and completed|(?:successfully |fully )?completed) (?:the|your|this) (?:deletion|erasure|removal) request\b(?! (?:form|if|to the extent|once|within)\b)'
             r'|\b(?:has|have) complied with your (?:[\w-]+ )?request(?:,? and| by) (?:deleted|removed|erased|deleting|removing|erasing) (?:all (?:of )?)?your (?:personal )?(?:data|information|records?|listings?|profile)\b(?! from (?:our|the) (?:[\w-]+ )?(?:mailing|marketing|e-?mail) lists?)'),
    ('done', r'\b(?:has|have) (?:now |since |already )?been (?:processed|completed)\b|\b(?:we have|we\'ve) (?:now |since |already )?(?:completed|processed)\b|\bsuccessfully processed\b|\brequest (?:is|has been) complete'),
    # Issue 173: "you have reached the incorrect email address ... removal requests should be directed to privacy.compliance@...".
    # Only requests "should be directed to" it: "questions should be directed to support@" closes many receipts and moves nothing.
    # Issue 245: a mailbox kept for legal process answers that removal requests "are not processed through this inbox" and
    # lists the addresses they go to, with no word for sending them there. Only requests not handled by this very mailbox,
    # and only toward a privacy mailbox: "not processed through this inbox. Please use our form. Questions: support@..." is a
    # form redirect, and a receipt with a help desk or legal@ in its footer moves nothing.
    ('moved', r'\b(?:instead|no longer (?:monitored|used|in use|active)|not monitored|new (?:e-?mail )?address|(?:send|direct|forward|submit|resubmit) (?:your|this|the|all|any|such)\b[^.!?]{0,60}\bto'
              r'|(?:reached|contacted|written to|emailed|sent (?:this|your request) to) (?:an? |the )?(?:incorrect|wrong) (?:e-?mail )?(?:address|inbox|mailbox)'
              r'|requests?\b[^.!?]{0,40}?\b(?:should|must) be (?:directed|sent|forwarded|submitted|addressed|emailed) to)\b[^!?]{0,260}?[\w.+-]+@[\w-]+\.\w'
              r'|\brequests(?: for [^.!?]{1,60}?)? are not (?:processed|handled|accepted|actioned) (?:through|via|at|in|from) (?:this|the|our) (?:e-?mail )?(?:inbox|mailbox|address|account)\b'
              r'[^!?]{0,260}?(?<![\w.+-])' + PRIVACY_INBOX + r'[\w-]+\.\w'),
    # Issue 199: "Effective [date], [company] no longer owns, controls, or has access to the prior databases ... unable to process
    # your request". It has nothing left to delete, so it holds nothing on you, and the "unable to process" after it refuses
    # nothing. Only owning, controlling or having access to its databases: "we will no longer own" has not happened, and "no
    # longer holds your data after 30 days" or "no longer uses the records for marketing" may still keep them. After the move
    # above, so a reply that names a new address for the requests still shows it to you.
    ('no_record', r'(?<!\bwill )(?<![\'’]ll )\bno longer ' + OWNS + r'(?:,? (?:or |and )?' + OWNS + r')*,? (?:the|its|our|any|these|those) '
                  r'(?:(?:prior|former|previous|legacy|old|consumer|marketing|mailing) ){0,2}(?:databases?|data ?bases|data ?sets?|data assets|(?:mailing|marketing|consumer|data) lists)\b'),
    # Issue 239: "[Company] has ceased operating as a data broker and no longer possesses personal information collected or
    # maintained in connection with its former data broker activities." It stopped trading data and kept nothing from it, so
    # it holds nothing on you. Stopping is not deleting: "ceased ... Your information will be deleted within 30 days" and
    # "ceased ..., but we still hold records" keep data, "we will cease" has not happened, and "ceased selling" is an opt-out.
    # Here, after the demands and the move, so a click, an ID or a new address beside it still comes first. Both halves in
    # one sentence, each within a short reach, so a long reply is read once.
    ('no_record', r'(?<!\bnot )(?<![\'’]t )\b(?:ceased|stopped|discontinued)\b[^.!?;]{0,60}?\bdata brok(?:er|ers|ing|erage)\b[^.!?;]{0,120}?'
                  r'(?<!\bwill )(?<![\'’]ll )\bno longer (?:possess(?:es)?|holds?|ha(?:s|ve)|maintains?|retains?|keeps?|owns?) (?:any )?'
                  r'(?:personal (?:data|information)|(?:consumer |individual )?(?:data|records|information) (?:about|on|relating to|from|associated with|collected))\b'),
    # "Complete the Data Subject Rights Request Form here" opens a sentence or a step and tells you to; "we will complete the
    # removal from our portal" is a receipt, so words between "complete the" and "form" count only at the start.
    ('use_form', r'\b(?:web ?form|online form|online opt[- ]?out(?: process| tool| request)?|(?:use|click|follow|visit) (?:the|this|our) link (?:below |above )?to (?:opt|remove|request|submit)|our form|(?<!not )(?:only )?accepts? (?:privacy |consumer )?requests? (?:submitted |made )?(?:via|through|using|on|at) (?:our|the|its) (?:[\w-]+ ){0,4}?(?:form|portal)|privacy (?:portal|center|request page)|opt[- ]?out (?:form|page|portal)|submit (?:your|the|a) request (?:through|via|using|at|on)|complete (?:the|our) (?:form|portal)|(?:^|(?<=[.!?:;)] ))complete (?:the|our) (?:[\w-]+ ){1,5}?(?:form|portal)|(?:do|does) not (?:accept|process)[^.!?]{0,60}(?:by|via|through|over) e-?mail|(?:sent|submitted|received) (?:by|via|through) e-?mail (?:are|is) not (?:processed|accepted)|not intended for privacy[- ]related requests|not an? (?:approved|accepted|valid|designated) (?:method|channel|way|address) (?:for|of|to) submit(?:ting)?|not monitored)\b|\b(?:this|the|our) (?:e-?mail address|address|inbox|mailbox)\b[^.!?]{0,40}\b(?:does not|cannot|will not) (?:accept|process|take)\b|\b(?:please|you (?:must|need to|will need to|have to))\b[^.!?]{0,80}\b(?:use|complete|submit|fill (?:in|out))\b[^.!?]{0,60}\b(?<!contact )(?:form|portal|privacy (?:choices|cent(?:er|re)))\b|\b(?:to|can|may) (?:opt[- ]?out|submit (?:a|your) request|exercise your (?:privacy )?rights)\b[^.!?]{0,80}\b(?:visit|go to|use|using)\b|\bplease visit\b[^.!?]{0,80}\b(?:opt[- ]?out|privacy|request)'),
    ('use_form', FORM_REDIRECT),
    ('use_form', r'\bprivacy requests?,? please (?:log|submit|file|make|enter) (?:it|them|one) (?:at|on|here|through|via)\b'
                 r'|(?:^|(?<=[.!?:;)] ))(?:[\w-]+ request,? )?(?:please )?fill (?:out|in) [^.!?;]{0,40}?\b(?:deletion|privacy|removal) request\b'),
    # "What you gave does not match the records we have on file, so we could not process your request" is a refusal, not a receipt.
    ('refused', r'\b(?:does|do|did) not match (?:the|our|any) (?:records?|information|data)\b[^.!?;]{0,60}\bwe (?:could|were) (?:not|unable to) (?:process|complete|fulfil)[a-z]* your\b'),
    ('refused', r'\b(?:unable to (?:process|verify|honou?r|complete|fulfil)|cannot (?:process|verify|honou?r|complete|fulfil)|can\'?t (?:process|verify)|(?:is|has been|are) (?:denied|declined|rejected)|we (?:deny|decline)|we (?:reject|refuse) (?:your|the|this|that|such|any|all)(?: [\w\'-]+){0,3}? (?:requests?|submissions?|inquir(?:y|ies)|enquir(?:y|ies)|applications?|demands?)\b|we(?: are|[\'’]re) (?:denying|declining|rejecting|refusing)(?: (?:your|the|this|that|such|any|all))?(?: [\w\'-]+){0,3}? (?:requests?|submissions?|inquir(?:y|ies)|enquir(?:y|ies)|applications?|demands?)\b|not (?:subject to|covered by|applicable)|does not apply|exempt|(?:only|solely) (?:to|for) residents|will not be (?:taking action|acting) on|(?:have|has|had|was|were) (?:now )?(?:been )?(?:closed|cancell?ed)\b[^.!?;]{0,40}?\bwithout (?:taking|having taken) (?:any )?action)\b|\b(?:have|has) not (?:been )?(?:deleted|removed|erased|processed)\b|\bcannot be (?:deleted|removed|erased|processed|completed|honou?red)\b'
                # A refusal said outright read as a receipt or as unclear: "your request has been refused", "we have declined
                # your request", "Example declines your request", "our formal refusal of your deletion request". Only the broker
                # refusing the request: "we have not declined", "a list of processing refusals so your objection is respected",
                # "our refusal to sell" and "your reply declines" (words a reply may quote back) refuse nothing.
                r'|\b(?:requests?|submissions?|applications?)\b[^.!?;]{0,40}?\b(?:is|are|was|were|has been|have been|had been) (?:hereby )?(?:refused|denied|declined|rejected)\b'
                r'|\bwe(?: (?:have|had|must|hereby|therefore|respectfully|regretfully|unfortunately))+ (?:refused?|declined?|reject(?:ed)?|denied) (?:your|the|this|that|such|any|all)'
                r'(?: [\w\'-]+){0,3}? (?:requests?|submissions?|inquir(?:y|ies)|enquir(?:y|ies)|applications?|demands?)\b'
                r'|\b(?!(?:you|reply|response|answer|letter|e-?mail|message)\b)[a-z][\w&.-]* declines (?:to (?:process|act on|honou?r|comply with|fulfil+|action|delete|remove|erase)\b'
                r'|(?:your|the|this|that|such|any|all)(?: [\w\'-]+){0,3}? (?:requests?|submissions?|inquir(?:y|ies)|enquir(?:y|ies)|applications?|demands?)\b)'
                r'|\bour (?:formal |final )?refusal\b(?! to (?:sell|share|rent|trade|disclose))'
                r'|\brefusal of (?:your|the|this) (?:[\w-]+ ){0,2}?(?:requests?|submissions?|applications?)\b'),
    # "We've queried our systems and did not discover any personal information in our control", also when they then put you on
    # their list of people to leave out.
    ('no_record', r'\bwe(?: have|[\'’]ve)? (?:searched|queried|checked|reviewed)\b[^.!?;]{0,120}?\band (?:we )?(?:did not|didn[\'’]?t|could not|have not) (?:discover(?:ed)?|find|found|locate[d]?|identif(?:y|ied)) '
                  r'any (?:of your )?(?:personal (?:information|data)|records?)(?: (?:about|on|relating to) you)?(?: (?:in|under|within) our (?:control|possession|systems?|records|databases?))?(?= *(?:[.!?;]|$))'),
    ('suppressed', SUPPRESSION),
    # The person has a step left, unlike "we will verify your identity using the form you sent".
    ('use_form', r'\b(?:please|you (?:can|must|need to|have to)) (?:verify|confirm) your identity '
                 r'(?:by (?:filling (?:out|in)|completing|submitting)|at|through|via|using) (?:a |the |our |this )?(?:privacy |verification )?(?:form|portal)\b'),
    ('received', r'^(?:just )?confirming that we got your (?:privacy |deletion )?request\b'
                 r'|\byour (?:privacy |deletion )?requests? will be reviewed and processed separately\b'),
    ('received', r'\b(?:received|receipt of|acknowledge|thank you for (?:contacting|your)|ticket|case (?:number|id)|(?:will|\'ll) (?:respond|review|process|get back|delete|remove|erase)|will be (?:deleted|removed|erased|suppressed|processed|completed)|(?:aim|try|strive) to (?:respond|reply|get back)|request has been (?:successfully )?(?:submitted|logged|created))\b'
                 r'|\b(?:not (?:been )?(?:completed|processed|finished) yet|(?:stays?|remains?) open|on file|in progress|pending|under review|being (?:processed|reviewed)|will (?:email|contact|notify|update|reach out to) you|will be in touch)\b'),
    # Issue 199: a help desk's agent wrote "Thank you for submitting! We will begin this process and let you know as soon as
    # it has been completed", which read as unclear: no receipt word above is in it. A receipt is read only when nothing
    # above matched, so a demand, a refusal or a deletion beside these words still decides the reply. "We will begin the
    # process once you verify your identity" waits for the person, not for them, so it is no receipt.
    ('received', r'(?:^|[.!?;])(?![^.!?;]*\b(?:once|after|when|until|unless|if|upon|as soon as) (?:you|your|we (?:have )?(?:receive|hear|get|verif|confirm)))'
                 r'[^.!?;]*\bwe (?:will|\'ll) (?:begin|start) (?:this|the|your) (?:\w+ )?(?:process|request)\b'),
    # Checked last, so each reads only a reply nothing above could: a receipt, a demand or a refusal beside it still wins.
    # Issue 136: a list of the request types they processed that names the deletion. A list naming only "do not sell" is
    # set aside for "done" (SALE_ONLY), so it does not reach this.
    ('done', r'\brequest types? (?:that )?(?:we|you) (?:have )?(?:processed|completed|fulfilled)\b[^!?;]{0,200}?\b(?:delete|deletion|erase|erasure)\b'),
    ('done', r'\b(?:delet\w*|eras\w*|remov\w*|opt[- ]?out) request\b[^!?;]{0,200}?\b(?:we have|we\'ve) (?:now |already )?(?:taken action|acted) (?:per|on|upon) (?:your|this|the) request\b'),
    # Issue 137: "we have not found any records" and "we were not able to locate any information" say nothing is held, as
    # "we did not find" does; so does "we did not identify any personal data" (issue 138), read here and not as a taught
    # phrase, which is checked first and would close a reply that refuses or asks for details beside it. What was looked for must follow the verb ("we have not found your request" is about the
    # letter), and a sentence that says the search goes on ("yet", "so far", "the search continues") closes nothing. The
    # look ahead stops after 200 characters, so a long reply with no full stops costs no more than it did.
    ('no_record', r'\b(?:(?:have|has) not (?:found|located|identified|been able to (?:find|locate|identify))|(?:were|was|are|is) not able to (?:find|locate|identify)|(?:did|could) not identify)'
                  r' (?:any |a |your )?(?:personal |matching )?(?:records?|information|data|details|match(?:es)?|profiles?|listings?|entries)\b'
                  r'(?![^.!?;]{0,200}\b(?:yet|so far|still|continu\w*|ongoing|further|more time|remain\w*|at this (?:stage|time|point))\b)'),
    ('received', r'\b(?:begun|started) (?:processing|work on|working on) your request\b'),
]

# Your phone company was asked for the opt-out and to keep your account, so an opt-out answers it in full.
TEL_OPTED_OUT = 'They report a successful opt-out. That is what your phone company was asked for: your account and service stay, so the request is settled.'
# Turned away for the state you live in: "your state has no privacy law, so we do not process your request". One sentence has to say both that they do not act and that it is about
# where YOU live: a notice to everyone ("we accept requests from residents of California only") is their usual automatic
# reply, and "we cannot process your request until you tell us your state" only asks something.
NOT_ACTED = (r"\b(?:(?:do|does|are|is|can|could|will|shall)(?: ?not|n['’]t)|unable to|not able to|no longer|declin\w+ to|not (?:required|obligated|obliged) to)(?: \w+){0,2}? "
             r"(?:accept|process|honou?r|fulfil|act|complet|grant|action|comply)\w*|\bwe (?:must |have to )?(?:respectfully |regretfully )?(?:reject|decline|deny) (?:your|this|the) (?:[\w-]+ )?request\b")
YOUR_STATE = (r"\b(?:states?|jurisdictions?|places|locations?) (?:such as|like) yours\b|\byour (?:home )?(?:state|jurisdiction)\b|\bthe (?:state|jurisdiction) (?:in which |where |that )?you (?:currently )?(?:live|reside)\b"
              r"|\byou (?:currently )?(?:live|reside|are located|are (?:currently )?a resident)\b|\byou are not a[n]? (?:\w+ ){0,2}resident\b|\b(?:as|for) an? (?:\w+ ){1,2}resident\b")
THE_REASON = r"\blaws?\b|\b(?:non-|un)?regulated state\b|\blegislation\b|\bstatutes?\b|\bregulations?\b|\brights?\b|\bonly\b|\brequests? from\b"
NOT_SETTLED = r"\b(?:if|until|unless|once|whether|please|without (?:knowing|your)|in order to)\b"


# The same in two sentences: "The person in your request lives in a state that does not have a privacy law. Because of this, we
# are not able to process the request." The first has to say it of you, not of anyone who lives in such a state.
NO_LAW_THERE = r"\b(?:lives?|resides?|(?:is|are) (?:located|a resident)) (?:in|of) an? (?:u\.?s\.? )?(?:state|jurisdiction) (?:(?:that|which) )?(?:(?:does|do) not have|doesn['’]t have|has no|without|with no|lacks|lacking)\b"
SO_THEN = r"^\W*(?:because of (?:this|that)|as a result|for (?:this|that) reason|therefore|consequently|accordingly|thus|so)\b"


# "Residents of certain states have the right to deletion. You are a resident of Kansas, which is not one of those states."
NOT_ONE_OF_THEM = (r"\byou (?:currently )?(?:are (?:currently )?a resident of|(?:live|reside|are located) in) (?:the state of )?[a-z][a-z .]{2,30}?,? (?:which|and (?:it|that)) (?:is not|isn['’]t) "
                   r"(?:currently )?(?:one of|among|on the list of) (?:those|these|the|such) (?:[\w-]+ ){0,2}?(?:states|jurisdictions)\b")
RIGHT_TO_DELETE = r"\b(?:rights?|laws?)\b[^.!?;]{0,200}?\b(?:delet|eras)\w*|\b(?:delet|eras)\w*[^.!?;]{0,200}?\b(?:rights?|laws?)\b"


def turned_away(text):
    """Whether they refuse because of the state you live in."""
    sentences = re.split(r'(?<=[.!?;])\s+', ' '.join(str(text).lower().split()))
    if any(re.search(NOT_ONE_OF_THEM, said) and not re.search(NOT_SETTLED, said) for said in sentences) and any(re.search(RIGHT_TO_DELETE, said) for said in sentences):
        return True
    if any(re.search(NO_LAW_THERE, first) and re.search(THE_REASON, first) and not re.search(NOT_SETTLED, first) and not re.search(r'\b(?:anyone|people|individuals|consumers|those) (?:who|that)\b', first)
           and re.search(SO_THEN, then) and re.search(NOT_ACTED, then) and not re.search(NOT_SETTLED, then) for first, then in zip(sentences, sentences[1:])):
        return True
    return any(re.search(NOT_ACTED, said) and re.search(YOUR_STATE, said) and re.search(THE_REASON, said) and not re.search(NOT_SETTLED, said)
               for said in sentences)


# "We have processed your opt-out request", in a mail that refuses the deletion. Not "where the law requires it, we have".
OPTED_OUT = (r"\bwe(?: have|['’]ve)? (?:also |already |now )?(?:processed|honou?red|completed|fulfilled|actioned) your (?:request to )?opt(?:[- ]?out| out)\b|\byour (?:request to )?opt[- ]?out(?: request)? (?:has been|was|is) (?:now )?(?:processed|honou?red|completed|fulfilled|resolved|complete)\b"
             r"|\b(?:we(?: have|['’]ve)? (?:now |already )?opted you out|you (?:have been|are|were) (?:now )?opted[- ]out)\b")


def opted_out(text):
    """Whether they say, without an if, that your opt-out is done."""
    return any(re.search(OPTED_OUT, said) and not re.search(r'\b(?:if|where|unless|once|when|whether|not)\b', said) for said in re.split(r'(?<=[.!?;])\s+', ' '.join(str(text).lower().split())))


# More ways to say that an opt-out is done, in a mail that may be about nothing else.
OPT_OUT_DONE = (SUPPRESSION + '|' + OPTED_OUT + r"|\brequest to opt[- ]?out\b[^.!?;]{0,120}? (?:has been|was|is) (?:now )?(?:successfully )?(?:processed|completed|honou?red|resolved)\b"
                r"|\b(?:processed|completed|honou?red|resolved) your (?:[\w-]+ ){0,4}?(?:opt[- ]?out|do[- ]not[- ](?:sell|share))\b|\b(?:is|are) (?:now )?on our (?:[\w-]+ )?(?:suppression|opt[- ]?out) list\b")
# Any word of a deletion, whoever says it, leaves the mail to the other rules. So does "we have taken care of it", said of the whole request.
OF_DELETING = r"\b(?:taken care of|delet|eras|remov|purg|destr[ou]|wip(?:ed?|ing)\b|scrub|tak(?:en?|ing) (?:it |them )?down|no longer (?:have|hold|store|keep)|(?:do(?:es)? not|do(?:es)?n['’]t) (?:have|hold|store|keep|maintain))"
WILL_DELETE = r"\bwe(?: will|['’]ll| shall| are going to) (?:(?!not\b)[\w-]+ ){0,3}?(?:delete|erase|remove) (?:it|them|all|any|the|your)\b"


def only_opted_out(text):
    """Whether a mail that reads as done says only that you are opted out, or on their do-not-sell list, and nothing of a deletion."""
    flat = re.sub(r'\bdeletion (?:and|&|/) ?opt[- ]?out request', ' ', ' '.join(str(text).lower().split()))  # the subject of your own letter
    return bool(re.search(OPT_OUT_DONE, flat)) and not re.search(OF_DELETING, flat)


def promises_deletion(text):
    """Whether they say, without an if, that they will delete you."""
    return any(re.search(WILL_DELETE, said) and not re.search(r'\b(?:if|where|unless|once|when|whether|extent)\b', said) for said in re.split(r'(?<=[.!?;])\s+', ' '.join(str(text).lower().split())))


def opt_out_alone(request, text):
    """Whether a mail read as done only opted you out, where that is not what the request asked. As in the original project,
    an opt-out does settle their form where a law stands behind it; one filled in for each address goes on as it was."""
    return not request.get('rounds') and not (laws.has_law(request) and inbound.by_form(request)) and only_opted_out(text)


def deletion_to_come(state, request):
    """Whether an earlier mail of theirs promised the deletion: some handle the opt-out and the deletion one after the other."""
    return any(promises_deletion(without_our_words(inbound.saved_mail(state, request, saved)[1], our_letters(state, request)))
               for saved in request.get('replies') or () if saved.get('kind') == 'received')


MEANING = {
    'suppressed': 'They say they opted you out, and nothing about deleting you: they may still hold your data.',
    'each_email': 'They want a separate request for each of your email addresses.',
    'new_message': 'They left a message about your request in their own portal, and the email does not say what it is. Open it from the dashboard ("Messages to Read"), then press what it said.',
    'turned_away': 'They refuse to delete you because of the state you live in. The request is marked "Refused to Delete": nothing more is sent to them. To try them again, press Manage.',
    'done': 'They say it is done. A broker saying so is a claim, not proof, but it is the answer you wanted.',
    'no_record': 'They say they hold nothing on you. Fine. One down.',
    'click_link': 'They want you to click a link to confirm. This tool never clicks links for you. Look at where the link goes: if it is on the broker\'s own website, click it yourself. If it goes anywhere else, ignore it. Decide soon: these links expire, some within the hour, and a request nobody confirms is usually cancelled.',
    'wants_id': 'They want your ID. A company that sells personal data wants more personal data. No.',
    'use_form': 'They want you to use a form or portal. Check what it asks for before you share anything else.',
    'wants_ad_id': 'They can only look you up by the advertising ID of your phone, not by name or email address. That is something new about you, so nothing was sent. It is under "Messages to Read" in the dashboard: answer them yourself, or say no.',
    'wants_work': 'They can only look you up by where you work: a company name or a work email address. That is something new about you, so nothing was sent. It is under "Messages to Read" in the dashboard: answer them yourself, or say no.',
    'log_in': 'They only delete it when you ask from inside your account with them. It is under "Messages to Read" in the dashboard: log in on their website, ask there, then press what they said.',
    'wants_details': 'They want more details about you before they will delete the details they have about you.',
    'refused': 'They refused. Answer once; if they refuse again, send the final notice.',
    'received': 'An automatic "we got it". Means nothing yet. The clock keeps running.',
    'bounced': 'Your letter bounced: that address is dead and nothing reached them. Look on their own website for a privacy address or a form.',
    'moved': 'They want the request sent to a different address. I only believe an address on the broker\'s own domain; check any other one on their website before you use it.',
    'unclear': 'I cannot tell what this means. Read it yourself; if they ask for a link click or an ID, do not.',
}


# Words that mention something without saying it happened or is wanted. Each runs to the next comma or the end of the
# sentence, and is removed before the rules named for it are checked.
# "You do not need to fill in the opt-out form" is not a demand to use the form (checked for every rule).
NOT_NEEDED = r'\b(?:(?:do|does|did) not|don\'?t|doesn\'?t|no) need to\b[^.!?;]*'
# "We have not asked for any additional information" and "we do not require government identification" deny a demand;
# read as the demand, they got an answer about an ID or details nobody asked for. Set aside to the next comma or "but",
# so "we do not require ID, but please send your date of birth" is still a demand for details.
NOT_ASKED = (r'\b(?:(?:do|does|did|have|has|had) not|don[\'’]?t|doesn[\'’]?t|didn[\'’]?t|haven[\'’]?t|hasn[\'’]?t|never)'
             r' (?:ask(?:ed)?|request(?:ed)?|require[ds]?|need(?:ed)?|demand(?:ed)?)\b(?:(?!\bbut\b| - |[–—])[^.!?;,:])*'
             # "Your message states that we required an identity document" quotes our letter back to deny it
             r'|\b(?:states?|claims?|says|said|suggests?) that (?:we|[\w.\'’ -]{1,40}) (?:required|asked|demanded|requested)\b(?:(?! - |[–—])[^.!?;,:])*')
# "You are not required to provide additional information", "no further information is required from you" and "we are not
# asking you to provide any" deny it too. "... other than a copy of your passport" and "... unless" end the denial.
NOT_ASKED += (r'|\b(?:(?:is|are|am) not (?:asking (?:you )?(?:for|to)|(?:requesting|requiring|seeking) (?:any |from you )?)|you are not (?:required|obliged|obligated) to (?:provide|send|submit|give|supply)'
              r'|(?:(?:need|require) )?no (?:additional|further|more|other) (?:information|details|identification|verification|documents?)(?: (?:or|and) [\w-]+)? (?:(?:is|are) (?:required|needed|necessary|requested)|from you)'
              r'|providing (?:additional|further|more) (?:information|details) is not (?:required|needed|necessary))\b'
              r'(?:(?!\b(?:but|other than|except|apart from|besides|beyond|unless|until)\b| - |[–—])[^.!?;,:])*')
# A colon or a dash ends the denial as a comma does: "we do not require a notarized letter - please send a copy of your ID"
# still asks for the ID.
# "We will write once all actions have been completed" is not done; "after review, it has been deleted" still is.
NOT_YET = r'\b(?:once|when|after|until|as soon as|if)\b[^,.!?;]*'
# "We will be in touch if we need any additional information" is not a request for more details,
# and nor is "if you require further details ... please visit our privacy policy": that offers details and points to a page.
# "If you have any additional information to add, feel free to reply" invites more; it does not demand it.
# "If additional information is needed, we will contact you" says it in the passive (issue 97).
# Look ahead to the policy link. Only set aside the offer itself, so a request for details before the link still counts.
IF_WE_NEED = r'\bif (?:[^,.!?;]{0,60}?\bor )?(?:we|they|our team) (?:reasonably )?(?:need|require)s?\b[^,.!?;]*|\bif (?:any )?(?:additional|more|further|other) (?:information|details|identifiers) (?:or [\w-]+(?: [\w-]+)? )?(?:is|are) (?:needed|required|necessary)\b[^,.!?;]*|\bif you have (?:any )?(?:additional|more|further|other) (?:information|details|context)\b[^.!?;]{0,300}?\b(?:feel free|you (?:may|can)|(?:are|be) welcome)\b[^.!?;]*|\b(?:if you (?:need|require|want|would like|wish to (?:have|receive|obtain|know))|for) (?:any )?(?:additional|more|further) (?:information|details)\b(?=[^.!?;]{0,500}?\b(?:see|visit|refer|consult|click|go to|please (?:review|view|read))\b)'
# ("Please review our policy" points to a page; "please provide your address so we can review your request" does not.)
# ... and the same pointer the other way round: "please see our privacy policy for more information". Only where it ends
# the sentence: "please see the attached form for further details and reply with your date of birth" still asks.
IF_WE_NEED += (r'|\b(?:see|visit|refer to|consult|review|view|read) (?:our|the)\b[^.!?;]{0,80}?\bfor (?:any )?(?:additional|more|further) '
               r'(?:information|details)\b(?: (?:about|on|regarding|concerning)\b[^,.!?;:]*)?(?= *(?:[.!?;]|$))')
# "We honor requests ... received from residents of these states" is no receipt, and says nothing of your request.
ONLY_RESIDENTS = r'(?:^|(?<=[.!?;] ))[^.!?;]{0,200}?\brequests?\b[^.!?;]{0,120}?\b(?:received |submitted |made )?(?:from|by|for) (?:[\w-]+ )?residents of (?:these|those|the (?:following|above|listed)|certain) states\b[^.!?;]*'
# "We have processed your request and were unable to find any data" is not a deletion: nothing was held.
NOTHING_FOUND = r'\b(?:processed|completed?)\b(?:(?!delet|remov|eras|suppress)[^!?]){0,80}?\b(?:(?:unable to|did not|could not|cannot) (?:find|locate)|found no|confirmed that we do not (?:hold|have) any)\b'
# "It has not been processed yet" and "we need an additional 45 days" are not refusals: a sentence that says the
# request is still open is set aside, and so is "if we are unable to verify it, we will write".
# Issue 199: in "the state does not, yet, have privacy regulations" the "yet" is about a law, not the request, so a
# "yet" with a law close behind it does not count; "not deleted, yet, because it is in the queue" still says it is open.
STILL_OPEN_WORDS = r'\b(?:yet(?![^.!?;]{0,40}\b(?:laws?|regulations?|legislation|statutes?)\b)|pending|in progress|under review|being (?:processed|reviewed)|additional (?:time|\d+ (?:calendar |business )?days))\b'
STILL_OPEN = r'[^.!?;]*' + STILL_OPEN_WORDS + r'[^.!?;]*'
# "Your request has been processed and your record will be removed within 30 days" is a promise, not a deletion:
# nothing is gone yet, so the request stays open and is chased like any other.
PROMISED = r'\b(?:processed|completed?|actioned)\b(?:(?!delet|remov|eras|suppress)[^!?]){0,120}?\b(?:if (?:present|found|it exists)|will be (?:deleted|removed|erased|suppressed)|(?:will|[\'’]ll|shall) (?:delete|remove|erase|suppress)|within \d+ (?:business |calendar |working )?days)\b'
# "Your request has been processed to the extent we hold data about you" and "... completed, if we have any records" say
# only what would have happened. Set aside from the claim to the condition, in the same sentence; "processed to the extent
# required by law" holds nothing back and stays done.
ONLY_IF_HELD = (r'\b(?:processed|completed?)\b[^.!?;]{0,80}?\b(?:if|to the extent(?: that)?) (?:any|there (?:is|are|was|were)|(?:we|they|it|our [\w-]+) '
                r'(?:holds?|held|have|has|had|maintain\w*|stores?|stored|possess\w*|keeps?|kept|retain\w*))\b')
# Issue 111: a deletion they cannot vouch for, that only may have happened, or that depends on whether they held anything
# says nothing happened. "We cannot confirm that your data has been deleted", "it may have been removed" and "if we hold
# any records, they have been deleted" are set aside to the end of their sentence; "we can confirm it has been deleted" stays.
NOT_SAID = (r'\b(?:cannot|can ?not|can[\'’]?t|could ?n[o\'’]?t|unable to|not able to)\b (?:confirm|verify|guarantee|say|tell|state|determine)\b[^.!?;]*'
            r'|\b(?:may|might|could|should) (?:already |now )?have been\b[^.!?;]*'
            r'|\bif (?:any|there (?:is|are|was|were)|you (?:were|are|appear\w*) (?:in|on|listed)|(?:we|they|it|our (?:company|systems?|records|databases?)) (?:holds?|held|have|has|had|maintain\w*|stores?|stored|possess\w*|keeps?|kept|retain\w*|finds?|found|locate[sd]?))\b[^.!?;]*'
            # An auto-responder that "does not constitute confirmation that your request has been processed" says it has
            # not been (issue 138).
            r'|\b(?:does|do|did|is|are) not (?:constitute|represent|amount to|serve as|mean|indicate|imply|confirm)\b[^.!?;]*'
            r'|\b(?:is|are) not (?:a|an|your) (?:confirmation|notice|notification)\b[^.!?;]*')
# Issue 136: the letter asks for deletion and for an end to the sale of your data. "Your Do Not Sell request has been
# processed" confirms only the second, so a sentence that names a sale opt-out and no deletion is set aside for "done".
# A list of processed request types is one sentence: "1." numbers an item and ends nothing.
SALE_ONLY = r'\b(?:do[- ]not[- ](?:sell|share)|opt(?:ed)?[- ]?out of (?:the )?(?:sale|sharing))\b'
DELETION_WORDS = r'\b(?:delet|eras|remov)'
# "You have been removed from our mailing list" stops their mail and says nothing of the data they hold and sell. "Removed
# from our databases and mailing lists" goes past the list, and stays done.
OFF_A_LIST = (r'\b(?:deleted|removed|erased)\b(?:(?!\b(?:from|deleted|removed|erased)\b)[^.!?;,]){0,80}? from '
              r'(?:(?:our|the|its|their|this|that|any|all|of|company|internal|e-?mail|sms|text|phone|postal|direct|weekly|monthly) ){0,5}?'
              r'(?:(?:mail(?:ing)?|marketing|e-?mail|contact|distribution|subscri(?:ber|ption)|newsletter|call(?:ing)?|phone|sms|text)(?: e-?mail| mailing)? lists?'
              r'|newsletters?|marketing (?:e-?mails?|communications?|messages?|materials?|mailings?))\b'
              r'(?!(?:,| and| or| as well as)[^.!?;]{0,60}?\b(?:systems?|data ?bases?|records|files|servers|crm)\b)')
# "Removed you from our mailing list and deleted your data" says both, whichever comes first.
DELETED_TOO = (r'\b(?:and|then|also) (?:we )?(?:have )?(?:also |then |permanently ){0,2}(?:deleted|erased) (?:all )?(?:of )?your (?:personal )?(?:data|information|details|records?|account|profile)\b'
               r'|\byour (?:personal )?(?:data|information|details|records?|account|profile) (?:(?:has|have) (?:also |now )?been|was|were) (?:also |permanently ){0,2}(?:deleted|erased)\b'
               r'|\band your (?:personal )?(?:data|information|details|records?|account|profile) (?:permanently )?(?:deleted|erased)\b')
# "You can confirm that your information has been removed after 5 days" says when to look, not that it is gone.
CHECK_LATER = r'\byou (?:can|may|will be able to) (?:confirm|verify|check|see) (?:that|whether|if) [^.!?;]{0,120}?\b(?:has|have) been (?:deleted|removed|erased) (?:after|in|within) \d+ (?:business |calendar |working )?(?:hours|days|weeks)\b'
LIST_SENTENCE = r'(?<!\d)[.!?;]'
# "No data was deleted", "it has not been removed": said anywhere in the reply, the deletion did not happen, whatever else it
# says was "processed". Checked over the whole reply, unlike what is set aside, which takes words out of one sentence.
DENIED = (r'\b(?:have|has|had|was|were|is|are) not (?:yet )?(?:been )?(?:deleted|removed|erased|suppressed)\b'
          r'|\b(?:no|none of (?:your|the|our)) (?:personal )?(?:data|information|records?|details)\b[^.!?;]{0,30}?\b(?:was|were|has been|have been|is being|will be) (?:deleted|removed|erased|suppressed)\b'
          r'|\bnothing (?:was|has been|will be) (?:deleted|removed|erased|suppressed)\b')
# "We cannot confirm whether we hold information under another email": a search they say may have missed you closes nothing.
HEDGED = r'\b(?:cannot|can ?not|can[\'’]?t|could ?n[o\'’]?t|unable to|not able to)\b (?:confirm|say|tell|determine|rule out|guarantee)\b (?:whether|if)\b'
# An empty result from one system is provisional if a search continues anywhere in the reply.
SEARCH_CONTINUES = (r'\b(?:we(?: are|[\'’]re)|our team is) (?:still )?(?:checking|searching|investigating|reviewing)\b'
                    # An offer such as "send us more details and we will check further" is conditional.
                    r'|(?:^|(?<=[.!?;] ))we(?: will|[\'’]ll| continue to) (?:also |then |continue to )?(?:check|search|investigate|review)\b'
                    # "If you believe this decision is in error, you may appeal ... We will review your concerns and respond in
                    # writing" offers to hear an appeal (issue 199); it is not a search that goes on.
                    r'(?! (?:your|the|any|this|that) (?:concerns?|appeals?|objections?|complaints?|disputes?)\b)'
                    r'|\b(?:search|investigation|review) (?:continues|is (?:still )?(?:ongoing|in progress|underway))\b'
                    r'|\b(?:request|case) (?:remains|is still) open\b')
# "If you received an SMS on an Italian number, reply with that number. We will check which campaign it belongs to": a check
# that waits for something you may send is an offer, not a search going on. It counts as an offer only when the sentence
# just before asks you to send something to check (a number, an ID, details) and the check opens the next sentence. "If you
# have questions, reply to this email. We will review the remaining systems" asks for nothing to check, so that search is
# still going on, and so is "the details cannot be found. We will check our archives".
# The thing to send must be what is sent: "send us your phone number", "reply to this email with that number". "Reply using
# the link below" and "reply for more information" ask for nothing to check.
# Keep the condition itself when setting the offer aside: it can say the case is still open. A direct demand,
# or a check of other records that does not refer back to what the person might send, still counts.
OFFER_TO_CHECK = (r'((?:^|(?<=[.!?;] ))if you\b[^.!?;]{0,200}?\b(?:send|reply|respond|share|provide|forward|give)'
                  r'(?: (?:us|it|them|back)){0,2}(?: to (?:this|our|the) (?:e-?mail|address|message|team|mailbox))?(?: with)? '
                  r'(?:your|the|that|this|those|these|its|their|any|a|an)(?: [\w\'’-]+){0,3}? '
                  r'(?:(?:phone |mobile |telephone )?numbers?|identifiers?|ids?|handles?|details|information|screenshots?|urls?|links?|copy|(?:e-?mail|postal|street|home|mailing) address(?:es)?)\b'
                  r'[^.!?;]{0,200}[.!?;] *)we(?: will|[\'’]ll) (?:also |then )?(?:check|search|investigate|review) '
                  r'(?:(?:it|this|that|them|these|those)(?= *[.!?;]|$)|which campaign it belongs to\b'
                  r'|our systems(?: and process your request for any matching records)?(?= *[.!;]|$))')
# "We have no record of receiving your request" is about the letter, not the person; "if no records are found, there is
# nothing to delete" says what would happen. Neither says they hold nothing on you.
NO_RECORD_OF_US = r'\bno (?:records?|trace) of (?:(?:your|the|a|an|any|this|our) )?(?:receiv|request|e-?mail|letter|message|correspondence|previous|prior|earlier)\w*\b[^.!?;]*|\bif\b[^,.!?;]*'
# "We did not find your request in our records" is about the letter too (issue 137). "Your email" is the letter
# only when it is looked for in an inbox; "we could not find your email address" is about the person.
NO_RECORD_OF_US += (r'|\b(?:did|do|have|has|could) not (?:find|found|locate|located) (?:your|the|this|that|our|a|an|any) '
                    r'(?:request|e-?mail(?=s? (?:in|to|into) (?:our|the|this|that) (?:inbox|mailbox))|letter|message|correspondence|ticket|submission)\w*\b[^.!?;,]*')
NO_RECORD_OF_US += r'|\bunable to (?:find|locate) (?:your|the|this|that|our|a|an|any) (?:request|e-?mail(?! address)|letter|message|correspondence|ticket|submission)\b[^.!?;,]*'
# "Your data has been deleted. For any future request, please use our online form" says how to ask next time; the
# deletion is the answer (PR 105).
NEXT_TIME = r'\b(?:for|in|with) (?:any |all )?(?:future|further|other|new|subsequent|additional) (?:requests?|enquir\w*|inquir\w*|questions?|privacy matters)\b[^.!?;]*'
# "We will send you an email confirming that your record has been opted out" tells what a later email will say (issue 97).
# Set aside from the promise to the end of its sentence; "we can confirm it has been deleted" and "it has been deleted,
# and you will receive a confirmation" still say it happened.
WILL_TELL = r'\b(?:will|[\'’]ll|shall) (?:send|e-?mail|notify|write|confirm|let you know|receive)\b[^.!?;]*'
# An out-of-office note says "unable to respond" or "cannot process email" about the sender's week, not about the request.
AUTOMATIC = r'(?:(?:re|fwd?|aw|tr) ?: ?)*(?:auto(?:matic)?[- ]?(?:reply|response)|out of (?:the )?office) ?:'
# Separate thanks and optional offers from a new request for a postal identifier.
IF_WE_NEED += (r'|\bthank(?:s| you) for (?:[\w-]+ ){0,4}?(?:additional|more|further) (?:information|details)\b'
               r'|\bif you (?:would like us to investigate (?:this matter )?further|believe (?:that )?we hold other information),? please (?:could|can) you provide (?:some )?(?:additional|further) information\b'
               r'|\bif you have not already done so, please provide [^.!?;]{1,90} as this may help us\b')
# "Further information on your rights is available at ..." opens a sentence and points to a page, and "our previous request
# for additional information was intended to help" explains an old demand. Neither asks for anything now.
IF_WE_NEED += (r'|(?:^|(?<=[.!?;:] ))(?:additional|more|further) (?:information|details) (?:on|about|regarding|concerning)\b[^.!?;]{0,200}?\b(?:(?:is|are) available|(?:can|may) be (?:found|obtained))\b'
               r'|\bour (?:previous|earlier|prior|initial) request for (?:additional|more|further) (?:information|details) was (?:only )?(?:intended|meant)\b')
NEXT_TIME += r'|\bif you have (?:more than one|another|additional) e-?mail address\b[^.!?;]{0,200}?\b(?:web ?form|online form)\b'
# "For more information, contact us" and "visit our site for more information about your rights" point somewhere; only
# after a word that asks ("we must ask you for more information", "our request for more details") is it a demand. And
# "if you have any questions or require additional information, contact us" offers it to you.
ASKED_FOR = ''.join(r'(?<!\b' + word + ' )' for word in ('ask', 'asks', 'asked', 'asking', 'ask you', 'asks you', 'asked you', 'asking you',
                                                          'request', 'requests', 'requested', 'requesting', 'wait', 'waiting', 'need'))
IF_WE_NEED += (r'|(?:^|(?<=[.!?;:] ))for (?:any |some )?' + MORE + r'\b'
               r'|\b(?=for )' + ASKED_FOR + r'for (?:any |some )?' + MORE + r'\b(?:(?= *(?:[.!?;,]|$))| (?:about|on|regarding|concerning|as to)\b[^,.!?;:]*)'
               # The wish must be yours and for the information itself: "if you want us to delete it we need additional
               # information" still asks.
               r'|\b(?:if|should) you (?:have (?:any )?(?:further |additional |other |more )?(?:questions|concerns|queries|comments),? (?:or|and) )?'
               r'(?:need|require|want|would like|wish(?: to (?:have|receive|obtain|know))?) (?:any |some )?' + MORE + r'\b')
# A demand that waits on a condition of yours asks for nothing now (ASKS_FOR_MORE reads the demand alone). "Should you
# nevertheless have reason to believe that we hold personal data relating to you, we would ask you to provide further
# details" follows "we do not hold any personal data relating to you"; "if you believe this determination was made in
# error, please respond with detailed information" invites an appeal; "if you have made a request to disclose
# information, we require additional information" is about a request you did not make; "in some cases, we may require
# additional information" says it might happen. Each is set aside to the end of its sentence; the first only where what it
# asks for is more information in general: "if you believe we hold other information, please provide your postal address"
# names the one detail they search on, and that is a demand. "If you want us to delete
# it, we need additional information" still asks: wanting the deletion is the request itself.
# To the end of the sentence, or to a new clause that may ask on its own: "..., and we need your phone number".
NEW_CLAUSE = r',? (?:and|but|however) (?:we|you|please|our|kindly)\b'
TO_THE_END = r'(?:(?!' + NEW_CLAUSE + r')[^.!?;])*'
# The look ahead goes to the first giving word and then to what is asked: what follows a later giving word follows the
# first one too, so it finds the same replies. Each part stops within a few hundred letters, so a sentence is read once
# for each "if you believe" in it, not once for every giving word as well: "if you believe send" said a thousand times
# with no full stop took two minutes.
TO_GIVE = r'(?:(?!' + NEW_CLAUSE + r'|\b' + GIVE + r'\b)[^.!?;]){0,300}\b' + GIVE + r'\b'
IF_WE_NEED += (r'|\b(?:if|should) you (?:nevertheless |still |do )?(?:have (?:any |good )?reason to (?:believe|think|suspect)|believe|think|suspect|feel)\b'
               + r'(?=' + TO_GIVE + r'(?:(?!' + NEW_CLAUSE + r')[^.!?;]){0,300}?\b(?:further|additional|more|other|detailed|supporting) (?:details|information|evidence)\b)' + TO_THE_END
               + r'|\bif you (?:have |had )?(?:made|submitted|sent|are making) (?:a |an )?requests? (?:to (?:disclose|know|access|receive|obtain)|for (?:access|disclosure|a copy))\b' + TO_THE_END
               + r'|\b(?:in (?:some|certain|rare|limited) (?:cases|circumstances|instances)|where (?:necessary|needed|appropriate|required)|if (?:necessary|needed)|when (?:necessary|needed)|occasionally|sometimes),? '
               r'(?:[\w-]+ ){0,5}?(?:may|might|could) (?:also )?(?:need|require|request|ask(?: you)? for)\b' + TO_THE_END)
# "We may request additional information to verify your request" asks for nothing yet.
IF_WE_NEED += r'|\bwe may (?:also |still )?(?:need|require|request|ask(?: you)? for) ' + MORE + r'\b' + TO_THE_END
# A receipt that repeats your form, a question and your answer in it: "Providing more information helps us find you.: Provide additional information".
IF_WE_NEED += r'|\bproviding (?:more|additional|further) information (?:helps|allows|enables) us\b[^.!?;:]*[.!?]? ?: ?provide (?:more|additional|further) information\b'
# An optional marketing unsubscribe link is separate from the privacy request. Leave any actual confirmation intact.
UNSUBSCRIBE_OPTION = (r'\bif you (?:only )?(?:wish|want) to unsubscribe from (?:our )?marketing e-?mails?,? '
                      r'you (?:may|can) (?:also )?use (?:this|the) (?:following )?link\b')
# PR #267: "No records matching your request exist in our database. If you wish to provide a work email, respond to this
# email or use the link below" offers a second search; the first one is answered. Only an offer to give another address is
# set aside: a link to verify, confirm, complete or continue the request still has to be opened, whatever else the reply says.
STILL_TO_DO = r'(?:verif(?:y|ied|ication)|confirm(?:ed|ation)?|validat(?:e|ion)|authenticat(?:e|ion)|complet(?:e|ed|ion)|continue|proceed|finish|finali[sz]e|process)'
OTHER_EMAIL_OPTION = (r'\bif you (?:wish|want|would like|prefer) to (?:provide|give|send|submit|share|add)(?: us)?(?: with)? '
                      r'(?:a|an|another|any other|other|additional|alternat(?:e|ive)) (?:[\w-]+ ){0,2}?e-?mail(?: address(?:es)?)?\b'
                      r'(?:(?!\b' + STILL_TO_DO + r'\b)[^.!?;]){0,100}?\b(?:click|follow|open|use) (?:on )?(?:the|this) (?:following )?(?:link|button)\b'
                      r'(?![^.!?;]{0,200}\b' + STILL_TO_DO + r'\b)')
# "We cannot confirm that no personal data is stored" and "send your date of birth so we can verify that no data is held"
# leave the search open. "We hereby confirm that no personal data is stored" still answers it.
NO_RECORD_OF_US += (r'|\b(?:cannot|can ?not|can[\'’]?t|could ?n[o\'’]?t|unable to|not able to|so (?:that )?we can|before we can|in order to)\b (?:[\w-]+ ){0,2}?'
                    r'(?:confirm|verify|guarantee|say|state|determine|establish|ensure) that no (?:personal )?(?:data|information|records?)\b[^.!?;]*')
# "Your personal data is not subject to any processing activities" says nothing is done with the data. "Not subject to" is
# a refusal when it is about the company or the request ("we are not subject to disclosure obligations", "your request is
# not subject to further processing"), or when a law or a reason follows, so only this statement about your data is set aside.
DATA_NOT_USED = (r'\byour (?:personal )?(?:data|information|details) (?:is|are) (?:currently |therefore )?not subject to (?:(?:any|further|such|our|automated) ){0,3}'
                 r'(?:processing|direct marketing|marketing|disclosure|sale|sharing|profiling|transfers?)\b'
                 r'(?![^.!?;]{0,120}\b(?:requests?|requirements?|obligations?|restrictions?|laws?|acts?|statutes?|regulations?|rights?|opt[- ]?outs?|gdpr|ccpa|cpra|because|since|under|pursuant)\b)')
# "For additional information about our privacy practices and your privacy rights, please visit our privacy notice" tells you
# where to read more, not where to ask. "... about how to submit a request, please see our privacy policy" and "please visit
# our privacy policy to opt out" do send you there, and still count.
POLICY_POINTER = (r'\bfor (?:any )?(?:additional|more|further) (?:information|details)(?: (?:about|on|regarding|concerning)\b'
                  r'(?:(?!\b(?:submit\w*|opt(?:ing)?[- ]?out|exercis\w*|requests?|requesting|delet\w*|eras\w*|remov\w*|choices)\b)[^.!?;:]){0,200}?)?,? '
                  r'please (?:visit|see|review|read|refer to|consult) our privacy (?:notice|policy|statement)\b'
                  r'(?!(?: ?[:(<]* ?https?://\S+)?,? (?:to|and|or|where|which|for)\b)')
# "If there are any additional questions, please visit our Privacy Center" points to the page for questions. "... about how to
# submit a request" and "visit our Privacy Center to submit a request" do send you there to ask, and count.
QUESTION_POINTER = (
    r'\b(?:if|for|should) (?:you have |there are |you (?:still )?have )?(?:any )?(?:additional |further |more )?(?:questions|queries|concerns)\b'
    r'(?:(?!\b(?:submit\w*|opt(?:ing)?[- ]?out|exercis\w*|requests?|requesting|delet\w*|eras\w*|remov\w*|choices|complet\w*|form\b|fill\b)\b)[^.!?;:]){0,120}?'
    r',? (?:please |kindly )?(?:visit|see|review|read|refer to|consult) (?:our|the) privacy (?:cent(?:er|re)|policy|notice|statement|choices|portal)\b'
    r'(?![^.!?;]{0,120}?\b(?:submit\w*|opt(?:ing)?[- ]?out|exercis\w*|requests?|requesting|delet\w*|eras\w*|remov\w*|choices|complet\w*|form\b|fill\b)\b)')
# "If you wish to provide additional contact information for removal, please submit via the following form" offers a second
# request; the first one is answered.
MORE_DETAILS_OPTION = (r'\bif you (?:wish|want|would like|prefer) to (?:provide|give|send|submit|share|add)(?: us)?(?: with)? (?:additional|more|further|other) '
                       r'(?:contact |personal )?(?:information|details|addresses)(?: for (?:removal|deletion|suppression))?,? please (?:submit|use|send|do so)\b[^.!?;]{0,60}?\bform\b'
                       r'(?![^.!?;]{0,200}\b' + STILL_TO_DO + r'\b)')
# What a reply tells someone acting for another person ("if you are an authorized agent, send a power of attorney"):
# you write for yourself, so it asks nothing of you. The whole sentence is set aside.
FOR_AGENTS = r"(?:^|(?<=[.!?;]))[^.!?;]*\b(?:authori[sz]ed (?:agent|representative|by the consumer)|agent (?:acting|submitting)|on (?:the |a |another )?(?:consumer|person|individual|someone)['’]?s? behalf|act(?:ing)? on behalf of (?:the |a |another )?(?:consumer|person|individual|someone)|power of attorney|signed authori[sz]ation)\b[^.!?;]*"
# "Nothing on individuals outside the US" is about other people. "Nothing about you, and we do not transfer data outside the
# EU" still answers.
OUTSIDE_REGION = (r'\b(?:do|does) not (?:have|hold|maintain|store|possess|process)\b(?:(?!\b(?:you|your)\b)[^.!?;,]){0,80}?'
                  r'\b(?:individuals?|people|persons?|residents?|consumers?|citizens?|anyone|anybody|those|customers?|data subjects?)(?: (?:who|that|are|is|live|living|reside|residing|located|based)){0,3}'
                  r' outside(?: of)? (?:the )?(?:u\.?s\.?|united states|eu|eea|uk|united kingdom|canada|california|australia)\b[^.!?;]*')
NO_RECORD_OF_US += r'|' + OUTSIDE_REGION
# "Without identifiable information we are unable to locate your record" says what they lack; no search came up empty.
NO_RECORD_OF_US += r'|(?:^|(?<=[.!?;:] ))without (?:any |the |this |that |such |your )?(?:[\w-]+ ){0,3}?(?:information|details|identifiers|data)\b[^.!?;]*'
# A form's answers quoted back ("verification code 1234567 verified on ...") ask for no code: it was given already.
# Where someone else's agent sends a request is no new address for yours. "Whether as the individual or as an authorized
# agent, requests must go through our portal" speaks to you as well, and stays.
AGENTS_SEND_TO = r'\b(?:authori[sz]ed agent (?:requests?|submissions?)|(?:if you are|(?<!\bor )(?<!\bwhether )as) an authori[sz]ed agent)\b(?:[^.!?;]|\.(?=\w)){0,500}'
CODE_GIVEN = r'\bverification code\W{1,4}\d{4,10} verified\b'
# "Use this one-time code to sign in" is about an account, not your request.
SIGN_IN_CODE = (r'\b(?:sign|log)(?:ging|ing)?[- ]?in\b[^.!?]{0,60}\bone[- ]time (?:pass)?(?:code|pin|password)\b'
                r'|\bone[- ]time (?:pass)?(?:code|pin|password)\b[^.!?]{0,60}\b(?:sign|log)(?:ging|ing)?[- ]?in\b')
# "You can also submit your request with our form" offers another way; the one you used already reached them.
# So does "we strongly recommend also using one of the following self-service tools".
ALSO_BY_FORM = r'\b(?:you (?:can|may|could) also (?:submit|make|send|file)|we (?:strongly |highly )?recommend also (?:using|visiting|submitting))\b(?:[^.!?;]|\.(?=\w))*'
# "That does not mean we hold no information under another ID" and "if you have never lived in the United States, we hold
# nothing on you" do not say they hold nothing on you.
NOT_ON_YOU = (r"\b(?:does|do) not (?:mean|imply|indicate|confirm)\b[^.!?;]*"
              r"|\bif you(?:[\'’]ve| have| had)? never\b[^.!?;]*|\bif you (?:are not|do not live|don[\'’]t live|do not reside|live outside|reside outside)\b[^.!?;]*")
# "This is not a refusal of your request": they say so themselves.
NO_REFUSAL = r"\b(?:is|was) not (?:a|an|meant as a|intended as a) (?:refusal|denial|rejection)\b(?: (?:of|to) (?:your|the|this) (?:[\w-]+ ){0,2}?requests?\b)?|\bnot because (?:your|the|this) request (?:is|was|has been)\b[^.!?;,]*"
# "We never receive your name, email address or government-issued ID" lists what they do not have, and asks for none of it.
NEVER_GETS = r"\bnever (?:receives?|sees?|collects?|gets?|obtains?|has|have|holds?)\b[^.!?;]*"
# "If you believe we may hold your data under another email address, please reply with the details" is an offer to look again.
LOOK_AGAIN = (r"\bif you (?:believe|think|suspect|feel) (?:that )?(?:we|they|our [\w-]+)(?: (?:do|does|may|might|could|still|also)){0,2} (?:hold|have|process|store|keep|possess)\b"
              r"(?![^.!?;]*\b" + STILL_TO_DO + r"\b)[^.!?;]*?\bplease (?:reply|respond|write back) with (?:the|those|these|any) details\b[^.!?;]*")
# "You may submit a new request with any additional information at any time" is about a next request; this one is answered.
ASK_AGAIN_ANY_TIME = r"\byou (?:may|can|could|are welcome to) (?:also |always )?submit (?:a new|another|a further) request with (?:any )?(?:new|additional|more|further|other)\b[^.!?;]*\bat any time\b[^.!?;]*"
SET_ASIDE = {'moved': AGENTS_SEND_TO, 'done': NOT_SAID + '|' + NOT_YET + '|' + NOTHING_FOUND + '|' + PROMISED + '|' + ONLY_IF_HELD + '|' + WILL_TELL + '|' + CHECK_LATER, 'wants_id': FOR_AGENTS + '|' + NEVER_GETS, 'wants_details': IF_WE_NEED + '|' + FOR_AGENTS + '|' + LOOK_AGAIN + '|' + ASK_AGAIN_ANY_TIME, 'refused': NOT_YET + '|' + STILL_OPEN,
             'no_record': NOT_ON_YOU + '|' + NO_RECORD_OF_US, 'use_form': ALSO_BY_FORM + '|' + NEXT_TIME + '|' + POLICY_POINTER + '|' + QUESTION_POINTER + '|' + MORE_DETAILS_OPTION + '|' + AGENTS_SEND_TO, 'click_link': CODE_GIVEN + '|' + SIGN_IN_CODE + '|' + UNSUBSCRIBE_OPTION + '|' + OTHER_EMAIL_OPTION}
SET_ASIDE['received'], SET_ASIDE['done'] = ONLY_RESIDENTS, SET_ASIDE['done'] + '|' + ONLY_RESIDENTS
SET_ASIDE['suppressed'] = SET_ASIDE['done'] + r'|\bwhether\b[^.!?;]*'
# "No records match. To complete your request, click the link below": something is left for you to do, so it closes nothing.
CLICK_TO_FINISH = (r'\bto (?:complete|finish|continue|process) your request\b[^.!?;]{0,80}?\b(?:click|follow|open|use) (?:on )?(?:the|this) (?:following )?(?:link|button)\b'
                   r'|\b(?:click|follow|open|use) (?:on )?the (?:link|button) we (?:send|e-?mail)\b')
# What rules a reading out wherever it is said in the reply. Both close a request, and a wrong close costs far more than a
# reply left for you to read, so either one gives way to a denial or a hedge anywhere in it.
NOT_IF = {'done': DENIED + '|' + HEDGED, 'no_record': HEDGED + '|' + SEARCH_CONTINUES + '|' + CLICK_TO_FINISH,
          'suppressed': DENIED + '|' + HEDGED + r'|' + STILL_OPEN_WORDS
                        + r'|\b(?:unsuccessful|failed|not (?:yet )?(?:been )?(?:blocked|opted out|successful))\b'
                        + r'|' + SUPPRESSION + r'(?: of [^.!?;]{0,120}?)? *(?:\?|(?:only )?(?:if|once|when|after|unless)\b)'}
# "Please reply within 15 days. If you do not, we will be unable to complete the request" warns of a refusal that has not
# happened. NOT_YET stops at the comma, so the warning after it is set aside too, to the end of its sentence.
# Only a missing answer from you or to them: "if you do not reside in California, we cannot" is a refusal and stays.
# "Without your reply" warns only where it opens the sentence: "it was closed without a response and cannot be completed"
# says it has already happened, and that is a refusal.
# "Failure to provide a state of residence will result in our denying the request" warns the same way.
IF_NO_ANSWER = (r'\bfailure to (?:provide|reply|respond|verify|confirm|answer|complete|supply|send)\b|\bif you have not (?:yet )?(?:provided|replied|responded|verified|confirmed|supplied|sent)\b|\bif (?:you|we) (?:do not|don\'?t|does not|doesn\'?t|did not|didn\'?t)(?:,| (?:reply|respond|verify|confirm|answer|complete|provide|hear|receive)\w*\b)'
                r'|\bif we (?:receive|hear) no\b|(?:^|(?<=[.!?;:])) *without (?:a|your) (?:reply|response)\b')
IF_NO_ANSWER = '(?:' + IF_NO_ANSWER + r')[^.!?;]{0,200}'
# "No part of the request is declined", "nothing in this request was refused" and "none of your requests were rejected"
# deny a refusal; "state the specific reason any part of the request is declined" asks about one (words a reply may quote
# back). Each is taken out to the end of its sentence before a refusal is looked for. The denial stops at a comma or a new
# clause: "none of it was kept, and your request has been declined" still refuses.
REFUSED_WORD = r'(?:is|are|was|were|has been|have been|had been|will be) (?:refused|denied|declined|rejected)\b'
NONE_REFUSED = (r'\b(?:no (?:part|portion|aspect|element)|nothing|none|not (?:one|any part))\b'
                r'(?:(?!\b(?:and|but|however|so|because|although)\b)[^.!?;,]){0,80}?\b' + REFUSED_WORD
                + r'|\b(?:state|explain|give|tell|provide|set out|specify|let (?:me|us) know)(?: (?:me|us))? (?:the |a |any )?(?:specific |exact )?reasons? (?:why |that )?'
                r'(?:it|this|that|any part of [^.!?;,]{0,60}?|(?:the|your|this|my) (?:[\w-]+ ){0,2}?requests?) ' + REFUSED_WORD)
NONE_REFUSED = '(?:' + NONE_REFUSED + r')[^.!?;]{0,200}'


def set_aside(kind, flat):
    """The reply without the words set aside for a rule. For "refused" it gives exactly what
    re.sub(SET_ASIDE['refused'], ' ', flat) gives, in time that grows with the length of the reply and not with its
    square: that pattern looks ahead to the end of the sentence from every letter, so a long reply with no full stops
    (a table, a footer, a pasted log) held up everything behind it. Here each sentence is asked once where its last
    still-open word is; before that word the pattern always matches where it stands, and after it only a "once ..."
    clause can. A warning about a missing answer (IF_NO_ANSWER), a refusal denied or asked about (NONE_REFUSED) and data
    that nothing is done with (DATA_NOT_USED) are taken out first; each starts at a fixed phrase and stops within its
    sentence, so they add no square time."""
    if kind in ('done', 'suppressed'):  # a sale opt-out alone leaves the deletion open (issue 136)
        flat = ''.join(piece for piece in re.split('(' + LIST_SENTENCE + ')', flat)
                       if not (re.search(SALE_ONLY, piece) and not re.search(DELETION_WORDS, piece)))
        kept = re.sub(OFF_A_LIST, ' ', flat)
        if kind == 'done' and kept != flat:
            if not re.search(DELETION_WORDS, kept):
                return ''  # "request completed" beside a mailing list removal is only that
            if not re.search(DELETED_TOO, kept):
                flat = kept
    if kind != 'refused':
        return re.sub(SET_ASIDE[kind], ' ', flat)
    flat = re.sub(DATA_NOT_USED, ' ', re.sub(NONE_REFUSED + '|' + NO_REFUSAL, ' ', re.sub(IF_NO_ANSWER, ' ', flat)))
    either, not_yet, out = re.compile(SET_ASIDE['refused']), re.compile(NOT_YET), []
    for piece in re.split(r'([.!?;])', flat):
        last, at = max((found.start() for found in re.finditer(STILL_OPEN_WORDS, piece)), default=-1), 0
        while True:
            found = (either if at <= last else not_yet).search(piece, at)
            if not found:
                break
            out += [piece[at:found.start()], ' ']
            at = found.end()
        out.append(piece[at:])
    return ''.join(out)


# The tool rewrites its own rules. A reply it cannot read costs you one line: a few words from it and what they meant.
# From then on it reads that reply by itself. learned.json holds the rules people sent in, so everyone's copy gets smarter.
# Replies that still want something from the person, or say the letter did not arrive: a taught rule never closes one.
HOLDS_OPEN = ('bounced', 'click_link', 'wants_id', 'wants_details', 'moved', 'use_form', 'refused', 'turned_away', 'new_message', 'each_email', 'wants_ad_id', 'wants_work', 'log_in')
# Words found in nearly every reply, receipts and refusals alike. A rule that closes a request needs at least one other word.
EVERYDAY_WORDS = set('''a an the and or but of to in on at for from by with as is are was were be been being has have had do does did will would can could
    shall should may might must this that these those it its we us our ours you your yours i me my they them their he she his her
    not no yes please thank thanks kindly regards dear hello hi team support privacy customer service department
    request requests requested email e-mail mail message letter inquiry enquiry ticket case reference response reply
    data information personal details record records account file your's received receive receipt contact contacted contacting
    about regarding concerning further additional any all some more other time now today soon here there so if when which
    who what process processed processing review reviewed handle handled'''.split())
LEARNED = json.loads((storage.DATA / 'learned.json').read_text(encoding='utf-8')) if (storage.DATA / 'learned.json').exists() else []


def teach(state, kind, phrase):
    phrase = ' '.join(str(phrase).lower().split())
    if kind not in MEANING or kind == 'unclear':
        raise errors.Oops('What it meant must be one of: ' + ', '.join(k for k in MEANING if k != 'unclear') + '.')
    if not 2 <= len(phrase.split()) <= 12:
        raise errors.Oops('Give 2 to 12 words from the reply; that was ' + str(len(phrase.split())) + '. A short piece that carries the meaning is enough.')
    if re.search(r'[\d@/]', phrase):
        raise errors.Oops('Leave out numbers, addresses and links: a rule is meant to be shared, so it carries nothing about anyone.')
    if kind in SETTLED and set(re.findall(r"[\w'’]+", phrase)) <= EVERYDAY_WORDS:
        # "your request" taught as done would close every request whose next reply says "we received your request".
        raise errors.Oops('"' + phrase + '" is in almost every reply, so as a rule that closes a request it would close requests that are still open. '
                          'Give the words that say it is ' + ('deleted' if kind == 'done' else 'not held') + ', such as "in the purge queue".')
    state['learned'] = [rule for rule in state.get('learned', []) if rule[1] != phrase] + [[kind, phrase]]
    return {'rules_you_taught': len(state['learned']), 'share': share(state)}


def share(state):  # what you taught it, with nothing about you in it; post it as an issue and every copy learns it
    return [kind + ': ' + phrase for kind, phrase in state.get('learned', [])]


# What is read of one reply from a mailbox or a paste. A broker's answer is a page or two; a rule that looks ahead through
# a sentence costs more the longer the reply, so one made very long on purpose could hold a run, and every run behind it.
READ_LIMIT = 100000


def short_answer(text, letter, company):
    """Two brief replies from issue 199. A question, condition or promise alongside them leaves the request open."""
    if not (letter or company):
        return
    # The inbox includes the subject. After without_our_words takes out our subject, its closing bracket remains.
    statement = re.sub(r'^(?:re: )?(?:(?:\[?req-[0-9a-f]{8}\]?|\]) )?(?:thank you for contacting us[.!] )?', '', text)
    if statement.endswith(('.', '!')):
        statement = statement[:-1]
    # "No one has processed ..." and a different company's reply cannot settle this request.
    sender, processed, rest = statement.partition(' has processed your data deletion request')
    if processed and not rest and company:
        name = inbound.core_name(company)
        if sender == company.lower().replace('’', "'") or (len(name) >= 5 and sender == name):
            return 'done'
    # Read the exact name we sent, even if the profile has changed since. A ticket, an account or somebody
    # else missing from their database says nothing about you. No name goes into a taught or shared rule.
    if letter and statement.startswith('we do not have '):
        listed = re.search(r'(?m)^  Full legal name: (.+)$', letter)
        if listed:
            full_name = listed[1].lower().replace('’', "'")
            if statement in (f'we do not have {article} {full_name} in our database' for article in ('a', 'an')):
                return 'no_record'


# "Click the button below to complete the process" finishes an opt-out you asked for, and never says "confirm". It counts
# only with words that you made the request, so an advert or an unsubscribe link does not.
YOU_ASKED = (r'\b(?:opt[- ]?out|do not sell) request (?:(?:that )?(?:you|was) )?(?:just |recently )?(?:made|submitted|sent|received)\b'
             r'|\b(?:your|you (?:made|submitted|sent) (?:a|an|this)) (?:opt[- ]?out|do not sell) request\b'
             r'|\bif you did(?: not|n[\'’]?t) (?:make|submit|send|request) (?:this|the)\b')
FINISH_IT = r'(?:complete|finish|finali[sz]e) (?:the|this|your) (?:opt[- ]?out|request|process)\b'
PRESS_IT = r'\b(?:click|press|tap|follow|use) (?:on )?(?:the|this) (?:\w+ ){0,2}?(?:link|button)\b'
OPT_OUT_CLICK = PRESS_IT + r'[^.!?]{0,60}\b' + FINISH_IT + r'|\b' + FINISH_IT + r'[^.!?]{0,60}?' + PRESS_IT


def finishes_opt_out(text):
    """Whether this mail asks you to click a link to finish an opt-out you requested."""
    flat = ' '.join(str(text).lower().split())
    return bool(re.search(r'\bopt(?:ing|ed)?[- ]?out\b', flat) and re.search(YOU_ASKED, flat) and re.search(OPT_OUT_CLICK, flat))


# Mail that only says a message about your request waits in their portal: what they say is not in the mail. You read it there.
# "Our team left you a comment".
LEFT_YOU = r"|\bleft (?:you )?an? (?:new )?(?:comment|message|note|reply)\b"
A_REQUEST = r"(?:privacy |data |deletion |consumer |rights )*(?:request|case|ticket|inquiry|enquiry)\b"
PORTAL_MESSAGE = (r"\b(?:comment|message|reply|response|note) (?:has been |was |is )?(?:added|posted|left|waiting|available) (?:to|on|for|in|about) (?:you (?:on|in|about) )?your " + A_REQUEST
                  + r"|\byour " + A_REQUEST + r" has (?:received )?an? (?:new |unread )?(?:comment|message|reply|response)\b"
                  + r"|\b(?:you have|there is) an? (?:new |unread )(?:comment|message|reply|response)\b[^.!?;]{0,60}\b(?:portal|" + A_REQUEST + r")" + LEFT_YOU
                  # "You have a new message from Example Co. To see more, return to the Privacy Rights Portal."
                  + r"|\byou have an? (?:new |unread )message from [^!?;]{1,60}?[.!] (?=[^!?;]{0,160}?\bprivacy (?:[\w-]+ )?portal\b)")
SEE_IT_THERE = r"\bportal\b|\b(?:view|open|access|see|read) (?:the |your |this |my )?(?:request|comment|message|reply|response|case|ticket)\b|\b(?:log|sign)[- ]?in\b"
# Mail to check who you are by email: a link to click, not a document to send.
IDENTITY_LINK = r"\be-?mail verification (?:request|link|message)\b[^.!?;]{0,40}\b(?:confirm|verify) your (?:identity|request)\b"

# Mail that asks you to confirm the request if it was yours: the link stands after it, with no "click" said.
CONFIRM_HERE = (r"\bif you (?:made|submitted|sent) (?:this|the|that) request,? (?:please )?(?:confirm|verify) (?:it|this|that|your request)\b"
                # "We received a request from this address. If you made it, confirm it here"
                r"|\brequest\b[^.!?;]{0,80}[.!?;] if you (?:made|submitted|sent) it,? (?:please )?(?:confirm|verify) (?:it|this|that|your request) (?:here|below|by|at|with|using)\b"
                # "If you made this request, click below to confirm it."
                r"|\bif you (?:made|submitted|sent) (?:this|the|that) request,? (?:please )?click (?:below|here|(?:on )?(?:the|this) (?:[\w-]+ )?(?:link|button)(?: below)?) to (?:confirm|verify) (?:it|this|that|your request)\b")
# "To complete the removal process, please click this URL": the last click of what you asked for on their page.
FINISH_CLICK = r"\bto (?:complete|finish) (?:the|this|your) (?:removal|deletion|opt[- ]?out) (?:process|request),? (?:please )?click (?:on )?(?:this|the) (?:url|link)\b"
# "Here are the final steps for completing your privacy request": their first page went in, and the real form is behind this link.
LAST_STEP = r"\b(?:final|last) steps? (?:for|to|in) complet(?:e|ing) your (?:[\w-]+ ){0,2}?(?:request|opt[- ]?out|removal)\b"
# "Action required: verify your opt-out request": they wait for you, whatever else the mail explains about their form.
ACTION_VERIFY = r"\baction (?:is )?required\b[^.!?;]{0,60}\b(?:verify|confirm) your (?:opt[- ]?out|removal|deletion|privacy) request\b"
# They say a request sent by email goes nowhere, so the form is the only way: true of your letter whether or not they name it.
NOT_BY_EMAIL = (r"\b(?:an )?e-?mail(?:s|ing)?(?: (?:sent )?to)?(?: this| our)?(?: address| inbox| mailbox)? (?:does|do|will) not (?:start|open|begin|count as|constitute) (?:a|your) (?:[\w-]+ )?request\b"
                r"|\bprivacy requests? (?:sent|received|submitted|made) (?:by|via|through|over) e-?mail (?:are|is|will|can)(?: ?not|n[\'’]t)\b"
                r"|\bnot (?:accept|process|handle) (?:any )?(?:privacy |deletion |consumer |data )?requests? (?:sent |received |submitted |made )?(?:by|via|through|over) e-?mail\b"
                r"|\bplease submit your (?:privacy |deletion )?request (?:through|via|using) (?:one|any|either) of\b"
                r"|\bto complete your privacy request\b|\bsteps (?:for|to) complet(?:e|ing) your privacy request\b")
# They ask for where you live, and for nothing else about you.
ASKS_ADDRESS = r"\b(?:complete|full|your) (?:street|mailing|postal|home|consumer) address\b"
ASKS_ELSE = r"\b(?:date of birth|birth ?date|phone|telephone|social security|ssn|e-?mail address(?:es)? (?:you|that)|full name)\b"
# The same for what you can send them yourself: asked for in the sentence, not a phone line or an address of their own.
ASKED_IN = r"\b(?:provide|send|give|need|require|request|confirm|verify|supply|include|reply with|respond with|share|submit)\b[^.!?;]{0,140}?"
# Or as a line of a list of what they want: "* current postal address * phone number:".
ASKED_LINE = r"[*•·–-] ?(?:(?:your|complete|full|current|u\.s\.) ){0,4}"
ASKS_FOR = {'street': '(?:' + ASKS_ADDRESS + '|' + ASKED_LINE + r'(?:street|mailing|postal|home|physical) address\b(?! ?:? ?\d)|' + ASKED_IN + r"\b(?:(?:street|mailing|postal|home|physical|residential) address|(?<!mail )(?<!\bour )(?<!this )(?<!the )(?<!ip )(?<!web )(?<!an )address(?:es)?)\b)",
            'phone': ASKED_LINE + r'(?:tele|mobile )?phone number\b(?! ?:? ?[\d(+])|' + ASKED_IN + r"(?<!\bour )(?<!this )\b(?:(?:tele|cell ?|mobile )?phone(?: numbers?)?|(?:mobile|cell|telephone) numbers?)\b"}
# They want a word sent back instead of a click.
REPLY_WORD = re.compile(r"\b(?:reply|respond) (?:to (?:this|the|our) (?:e-?mail|message) )?(?:with|by typing|saying) (?:just |only )?(?:the )?(?:word )?[\"'“”‘’]?(confirm(?:ed)?|verify|verified|yes)\b[\"'“”‘’.,]*(?= |$)", re.I)


def reply_word(text):
    """The word a broker wants sent back to confirm your request, and how long you have: ('CONFIRM', '45 days'), or ('', '')."""
    flat = ' '.join(str(text).split())
    found = REPLY_WORD.search(flat)
    if not found or not re.search(r'\brequests?\b', flat, re.I) or not re.search(r'\b(?:to|and) (?:verify|confirm|validate)\b|\b(?:must|need to|should) be (?:verified|confirmed)\b', flat, re.I):
        return '', ''
    lasts = re.search(r'\bwithin (\d{1,3} (?:hour|day)s?)\b', flat[max(found.start() - 200, 0):found.end() + 300], re.I)
    return found.group(1).upper(), lasts.group(1).lower() if lasts else ''


def portal_message(text):
    """Whether this mail only says that a message about your request waits in their portal."""
    flat = ' '.join(str(text).lower().split())
    return bool(re.search(PORTAL_MESSAGE, flat) and re.search(SEE_IT_THERE, flat))


# "Please submit a separate request for each email address": they looked at one address only, and take the rest one at a time.
EACH_EMAIL = (r'\b(?:separate|individual|different|another|new|additional|distinct|own|one) (?:[\w-]+ ){0,3}?(?:request|submission|form|ticket)s? (?:for|per) (?:each|every|any other|the other|your other) '
              r'(?:[\w-]+ ){0,3}?(?:e-?mail(?: address(?:es)?)?|address(?:es)?)\b|\be-?mail(?: address(?:es)?)? (?:[\w-]+ ){0,3}?(?:separately|(?:a|its|their) (?:separate|own|individual) (?:[\w-]+ ){0,2}?(?:request|submission|form)s?)\b'
              r'|\b(?:only )?one e-?mail(?: address)? (?:per|for each) (?:[\w-]+ )?(?:request|submission|form)\b')
NOT_EACH = r"\b(?:not|no need|needn't|don't|without|rather than|instead of|if you (?:have|use|used))\b"


def each_email(text):
    """Whether they want a request of its own for each email address."""
    flat = ' '.join(str(text).lower().split())
    return any(re.search(EACH_EMAIL, said) and 'mail' in said and not re.search(NOT_EACH, said) for said in re.split(r'(?<=[.!?:;]) ', flat))


# "Please submit your request with our web form. We need the email address you shop with" asks for the details in the form:
# answering by email gets the same mail back. A form as one way of several, or one to send back to them, is not that.
FORM_FIRST = (r'\b(?:please|kindly|you (?:must|need to|will need to|have to)|must be)\b[^.!?;]{0,80}?\b(?:use|utili[sz]e|complete|submit(?:ted)?|fill (?:in|out))\b'
              r'[^.!?;]{0,80}?\b(?<!contact )(?:web ?form|form|portal)\b')
NOT_FORM_FIRST = r'\b(?:attach\w*|enclosed|return|send (?:it|this|the form)|e-?mail (?:it|this|the form)|repl(?:y|ying)|also|alternatively|if you (?:prefer|would like|would rather|wish)|or)\b'


def form_first(flat):
    """Whether they send you to their form, whatever else the mail asks for."""
    said = re.split(r'(?<=[.!?;:]) ', set_aside('use_form', flat))
    return any(re.search(FORM_FIRST, s) and not re.search(NOT_FORM_FIRST, s) for s in said)


# "If you've sent a right to know request, send a copy of your licence" asks that of people who want to see their data. Your
# letter asks for deletion, so it is set aside, up to where they speak of deletion or of every request again.
KNOW_ONLY = (r"\b(?:if (?:you|your)\b[^.!?;:]{0,60}?|(?:for|with) (?:an? |any |all )?(?:[\w-]+ ){0,2}?)"
             r"(?:right[- ]to[- ]know|requests? to know|know requests?)\b")
NOT_KNOW_ONLY = (r'\b(?:deletion|erasure|removal|opt(?:ing|ed)?[- ]?out|(?:to|or|and|before|can|cannot|request\w*|right|been|be) (?:\w+ )?(?:delet|eras|remov)\w*'
                 r'|(?:any|every|each|all|either|both) (?:[\w-]+ ){0,3}?requests?\b(?! to know)|(?:any|every|each|all) (?:consumers?|people|persons?|individuals?)|regardless)\b')


def without_know_only(flat):
    """The reply without what it asks only of people who want to see their data."""
    if 'know' not in flat:
        return flat
    kept, aside = [], False
    for said in re.split(r'(?<=[.!?;]) ', flat):
        start = re.search(KNOW_ONLY, said)
        aside = bool(aside or start) and not re.search(NOT_KNOW_ONLY, said[start.start():] if start else said)
        if not aside:
            kept.append(said)
        elif start:
            kept.append(said[:start.start()])  # a heading or a greeting before it, with no full stop of its own
    return ' '.join(kept)


# What a mail says outright, though it opens like a receipt ("thank you for contacting us"). Each is a whole statement of
# theirs in one sentence, and none counts beside words that take it back (see plainly).
A_RECORD = r'(?:records?|(?:personal )?(?:information|data)|match(?:es)?|profiles?|listings?|entries)'
FOUND_NOTHING = (r"\bwe(?: (?:have |had )?(?:searched|checked|reviewed)\b[^.!?;]{0,120}?\b(?:and|but))?(?: (?:have|were|are|did|could)|[\'’](?:re|ve))?(?: not| been|n[\'’]?t| unable to| able to){0,3} (?:found|find|locate|located|identify|identified) (?:no|any) (?:[\w-]+ ){0,2}?" + A_RECORD
                 + r" (?:(?:that (?:is|are) )?(?:associated|connected|linked|relat(?:ed|ing)) (?:with|to)|matching|for|about|on|based on)\b"
                 r"|\bdid not (?:identify|find|locate) any (?:[\w-]+ ){0,2}?" + A_RECORD + r" (?:associated|connected|linked|relat(?:ed|ing)) (?:with|to)\b"
                 r"|\bno (?:(?:matching|such|personal|customer|consumer|relevant) ){0,2}(?:accounts?,? (?:or|and) )?(?:(?:matching|personal|customer|consumer) )?(?:data|records?|information) (?:was|were|has been|have been) (?:found|located|identified)\b"
                 r"|\b(?:we have (?:checked|confirmed|verified) that|we can confirm that) (?:[^.!?;]|\.(?=\w)){0,160}?\b(?:is|are) not (?:stored|held|present) in our (?:database|systems?|records)\b"
                 r"|\bwe do not (?:currently )?(?:possess|hold|have|maintain|store) any (?:personal )?(?:data|information|records?) (?:associated with|relating to|related to|linked to|about|on) you"
                 # the end of what they say: "... about you in our marketing database" and "... other than your profile" are not all of it
                 r"(?= *(?:[.!?;]|$|,? based on (?:the |your )?(?:information|details|identifiers)\b))")
# "We never receive information such as a name or email address, so it is never stored."
NEVER_STORED = r"\bnever (?:receives?|sees?|collects?|gets?|obtains?)\b[^.!?;]{0,120}?\b(?:names?|e-?mail address(?:es)?)\b[^.!?;]{0,200}?\b(?:never|not) (?:stored|kept|held|saved)\b"
A_DENIAL_OF_IT = r"\b(?:not|n[\'’]t|unable to|no|nothing)\b"
STILL_LOOKING = (r"\b(?:yet|so far|still|continu\w*|ongoing|preliminary|other (?:systems?|databases?)|(?:some|all) of (?:the|your)|before we (?:can|could)|(?:in order )?to (?:proceed|continue|complete your request))\b"
                 r"|\bwe (?:will|need|require)\b[^.!?;]{0,60}\b(?:search|check|look|verify|additional|more|further|your)\b")
# "Requests must go through our form", said as the rule and not as one way of several.
ONLY_BY_FORM = (r"\brequests? (?:must|can only|may only|need to|have to) be (?:submitted|made|sent|filed) (?:through|via|using|on|at) (?:our|the) (?:[\w-]+ ){0,4}?(?:web ?form|form|portal)\b"
                r"|\brequire (?:that )?(?:you|individuals|consumers|people|everyone)? ?(?:to )?(?:submit|make|send|file) (?:[\w-]+ ){0,3}?requests? (?:through|via|using|on|at) (?:our|the) (?:[\w-]+ ){0,4}?(?:web ?form|form|portal)\b"
                r"|\b(?:these|such|privacy|deletion) requests (?:cannot|can ?not|can[\'’]t|may not) be (?:made|submitted|sent|processed) (?:through|via|by|to|at|from) (?:e-?mail|this (?:e-?mail|address|inbox|mailbox)|[\w.+-]+@)"
                r"|\bif you (?:wish|want|would like|need) to (?:submit|make|send) an? (?:[\w-]+ ){0,2}?(?:privacy|deletion|removal|data) request,? (?:please )?(?:follow|use|see) (?:the )?(?:directions|instructions|steps|process) (?:in|on|at) our (?:privacy|web)")
# "We do not process data requests via email. Please navigate to https://... to submit your request": their page, not a new address.
NO_REQUESTS_HERE = (r"\b(?:do|does|can|will) ?not (?:accept|process|handle|take) (?:any )?(?:[\w-]+ ){0,2}?requests? (?:sent |received |submitted |made )?(?:by|via|through|over) e-?mail\b"
                    r"(?=.{0,200}?\b(?:navigate|go|visit|use|see|head)\b[^!?;]{0,40}?(?:https?://|www\.))")
# "We received your request. In order to fulfill it, please complete the following information here: ...", "your request was
# not submitted in the manner required by our policy", "the fastest way to make your request is to use our self-service tool":
# polite words around the same thing. A letter does nothing there until their page is filled in.
# "If you wish to exercise your rights, you can contact us via one of the below methods: ... click here": links only. With an
# address of theirs among the methods, a letter may still count.
ONE_OF_THEIR_LINKS = r"|\bif you (?:wish|want|would like) to exercise (?:any |your |the )?(?:[\w-]+ ){0,3}?rights?\b[^.!?;]{0,80}?,? (?:please |you (?:can|may|must) )?(?:contact us|submit (?:a|your) request) (?:via|through|using|by) (?:one|any) of the (?:(?:below|following) (?:methods|links|options)|(?:methods|links|options) below)\b(?=[^@]{0,300}?\bclick here\b)(?![^.!?;]{0,300}@)"
THEIR_PAGE_FIRST = (r"\bplease (?:complete|fill (?:in|out)|enter|provide|submit) (?:the |your )?(?:(?:following|required|requested|necessary) )?(?:information|details|fields) (?:here\b|(?:at|on|via|using|through) (?:this (?:link|page|form)\b|https?://|www\.))"
                    r"|\byour requests? (?:was|were|is|has|have) not (?:been )?(?:submitted|made|sent|received) (?:in|through|via|by|using) (?:the |a |an |one of (?:the|our) )?(?:manner|methods?|way|channels?|means) (?:required|described|specified|set (?:out|forth)|designated|approved|provided|outlined)\b"
                    r"|\b(?:fastest|quickest|easiest|simplest|best) way to (?:make|submit|send|file|complete) (?:your|a|this|the) (?:[\w-]+ ){0,2}?requests? is (?:to use|to visit|to complete|to fill (?:in|out)|by using|through|via|using|with) (?:our|the|this) (?:[\w-]+,? ){0,4}?(?:tool|form|page|portal|web ?site)\b" + ONE_OF_THEIR_LINKS)
# "No records found." as a whole sentence, about nothing else.
NOTHING_FOUND_BARE = r"(?:^|(?<=[.!?;:] ))(?:there (?:were|was|are) )?no (?:matching )?(?:records?|data|information|match(?:es)?) (?:was |were )?found(?= *(?:[.!;]|$))"
# "We received your request, but do not have these details in our system."
NOT_THESE_DETAILS = r"\b(?:do|does) not have (?:any of )?(?:these|those|your) (?:details|identifiers|records?|(?:personal )?(?:information|data)) (?:in|on|within) our (?:systems?|records|databases?|files)(?= *(?:[.!;]|$))"
# The ID of your phone for adverts. Such a broker keeps nothing by name or email address, so only that finds you there.
AD_ID = r"\b(?:(?:mobile )?advertis(?:ing|er|ement) (?:ids?|identifiers?)|(?:mobile|device) ad(?:vertising)? ids?|(?:mobile )?device (?:ids?|identifiers?)|maids?|gaid|idfa|technical identifiers?)\b"
NEEDS_IT = (r"\b(?:we (?:need|require)|(?:you )?(?:must|need to|have to|will need to) (?:submit|provide|send|include|give)|please (?:re-?submit|provide|send|submit|include|(?:reply|respond)(?: to this e-?mail)? with)|without (?:the|your|an?)|did not include)\b")
# "The identifier our data is organized by is the mobile advertising ID. If you send us the identifier we can act on your request."
KEPT_BY_IT = r"\b(?:identifier|id|key)\b[^.!?;]{0,60}?\b(?:our (?:data|records)|we)\b[^.!?;]{0,60}?\b(?:organi[sz]ed|indexed|keyed|stored|searched?|use|look\w*)\b"
IF_YOU_SEND_IT = r"\bif you (?:can )?(?:send|give|provide) (?:us )?(?:the|that|this|your) (?:[\w-]+ )?(?:identifier|id)\b[^.!?;]{0,20}\bwe (?:can|will) (?:act|process|look|search|delete|find)\b"
# Their form does nothing without it: "please submit the ID of each phone through the privacy portal".
AD_ID_BY_FORM = r"\bsubmit (?:your|the)\b[^.!?;]{0,40}?" + AD_ID + r"[^.!?;]{0,80}?\b(?:through|via|using|on|in) (?:the|our) (?:[\w-]+ ){0,3}?(?:form|portal)\b"
DONE_WITHOUT_IT = r"\b(?:already|have|has been|were) (?:\w+ )?(?:opt(?:ed|ing)[- ]?out|deleted|suppressed|removed)\b|\balready using that e-?mail\b"

# "If you would like us to delete another email address or an advertising ID as well, please reply with it": only if you want.
ONE_MORE = r"\bif you (?:would like|wish|want) (?:us )?to (?:also )?(?:delete|remove|erase|suppress|check|search)\b[^.!?;]{0,80}?\b(?:another|other|additional|further)\b"


def wants_ad_id(flat):
    """Whether they can only look you up by your phone's advertising ID, and say they need it."""
    said = re.split(r'(?<=[.!?;]) ', flat)
    said = [s for s in said if not re.search(ONE_MORE, s)]
    asks = any(re.search(AD_ID, s) and re.search(NEEDS_IT, s) for s in said) or any(re.search(AD_ID, s) and re.search(KEPT_BY_IT, s) for s in said) and re.search(IF_YOU_SEND_IT, flat)
    return bool(asks) and not re.search(DONE_WITHOUT_IT, flat)


# "Is there a company you work for?", "we ask you for a business email address": only where you work finds you there.
WORK_DETAIL = (r"\b(?:is there|do you have) (?:a |an )?(?:company|employer|(?:work|business|corporate|professional) e-?mail(?: address)?)\b[^.!;]{0,60}\?"
               r"|\b(?:what|which) (?:company|employer|organi[sz]ation) (?:do|did|are) you (?:currently )?(?:work|employed)\b"
               r"|\b(?:let us know|tell us) (?:if|whether) you have (?:a |an )?(?:work|business|corporate|professional) e-?mail\b"
               r"|\bwe (?:ask you for|need|require) (?:a|an|your) (?:work|business|corporate|professional)(?: \((?:work|business|corporate|professional)\))? e-?mail(?: address)?\b")
# "This request must be resubmitted while logged in": a letter does nothing there, only asking from inside your account.
LOG_IN_FIRST = (r"\brequests? (?:must|needs? to|has to|have to|can only|may only) be (?:re-?)?(?:submitted|made|sent|completed) (?:while|when|once|after|by) (?:you are |you have |being )?(?:logged|signed|logging|signing)[ -]?in\b"
                r"|\b(?:must|need to|have to|please|can only) (?:first )?(?:log|sign) ?in to (?:your|the) (?:[\w.-]+ ){0,2}?account (?:here )?(?:to|and|in order to) (?:exercise your right to |submit (?:a|your) request to |request )?(?:delet|eras|remov)"
                # They act only on mail from the address your account with them is under.
                r"|\bwe(?: will|[\'’]ll)? (?:need|require) an? e-?mail (?:sent )?(?:directly )?from the (?:e-?mail )?address (?:that )?you use to (?:log|sign) ?in\b")
# "Your opt-out is done. A deletion is reviewed and processed separately": the deletion is still to come.
REST_LATER = r"\b(?:delet\w*|eras\w*)\b(?:[^.!?]|\.(?=\w)){0,300}?\b(?:will be|is being|are being) (?:[\w-]+ (?:and|or) )?(?:reviewed|processed|handled|addressed) separately\b"
# Another mail is on its way that asks you to confirm.
CONFIRM_TO_COME = r"\b(?:receive|get|send you|sent you) (?:a |another )?(?:separate |second |follow-?up )?(?:e-?mail|message|link)\b[^.!?;]{0,40}\b(?:asking|to|that asks) (?:you )?(?:to )?(?:confirm|verify)\b"


# "Your request was received. No further action is required on your part. This mailbox is not monitored, write to service@..." is
# a receipt; where to write with questions moves nothing. Unless it sends requests somewhere else.
NOTHING_LEFT = r"\bno (?:further|additional|other) action is (?:needed|required|necessary) (?:on your (?:part|end|side)|(?:from|by) you)\b"
GOT_IT = r"\b(?:your request (?:was|has been) received|(?:we|i)(?: have|[\'’]ve)? received your (?:[\w-]+ )?request)\b"
SENT_ELSEWHERE = (r"\b(?:send|direct|forward|submit|resubmit) (?:your|this|such|any|all)\b|\brequests?\b[^.!?]{0,40}?\b(?:should|must) be (?:directed|sent|forwarded|submitted|addressed|emailed) to\b"
                  r"|\bno longer (?:monitored|used|in use|active)\b|\bnew (?:e-?mail )?address\b|\b(?:incorrect|wrong) (?:e-?mail )?(?:address|inbox|mailbox)\b|\bnot (?:processed|handled|accepted|actioned) (?:through|via|at|in|from)\b")
# The opt-out alone is finished, and "if your details are located in our system, they will be moved to our opt-out list": both
# answer you, and neither says that you are deleted.
ANSWERED_IN_PART = (r"\byour request to opt[- ]?out\b[^.!?;]{0,120}?\bhas been (?:processed|completed)(?= *(?:[.!;]|$))"
                    r"|\bif your (?:information|data|details|records?)\b[^.!?;]{0,140}?\b(?:located|found) in our (?:systems?|records|databases?|files),? (?:it|they) will be (?:moved|removed|deleted|erased|suppressed|added)\b")


# "Your request is complete", and then something that says otherwise. Each was read as a deletion, which closes the request.
DELETED_IT = (r"\b(?:we|i)(?: have|[\'’]ve)? (?:(?!not\b|never\b)[\w-]+,? ){0,3}?(?:deleted|erased|removed) (?:all |any |of |the )*(?:your|you)\b"
              r"|\byour (?:personal )?(?:information|data|details|records?|profile)\b(?: [\w-]+){0,4}? (?:has|have|was|were) (?:now |been |already |successfully |permanently ){0,3}(?:deleted|erased|removed)\b")
IF_SO = r"\b(?:if|believe|think|unless|should you|whether)\b"
LEFT_A_COMMENT = r"\b(?:left|added|posted) (?:you )?(?:a|an) (?:[\w-]+ )?(?:comment|message|note|reply)\b|\bview your (?:completed )?request and the (?:comment|message|note)\b"
VIEW_IT = r"\bto (?:view|see|access) your completed (?:privacy )?request\b"
NOT_THE_DELETION = r"\brequest type: ?(?:access|know|correct)\w*|\byour (?:access|correction|(?:identity )?verification|identity verification) request (?:\([^)]{0,60}\) )?has been completed\b"
OUTCOME_NO = (r"\b(?:result|outcome|status|resolution|decision)(?: of your request)?(?: is| was)?:? ?(?:denied|rejected|declined|refused|failed|unsuccessful)\b|\bdeletion (?:has )?failed\b|\bno action (?:was|has been) taken\b"
              r"|\brequest (?:was|has been) (?:closed|denied|rejected|declined) (?:as|because|since)\b[^.!?;]{0,80}\b(?:not|never|no)\b")
NOT_VERIFIED = r"\b(?:(?:could|were|was|are|can) ?(?:not|n[\'’]t)(?: able to)?|cannot|unable to) (?:verify|confirm|authenticate|validate) your identity\b"
TAKEN_BACK = r"\b(?:that|this|it|which|our (?:earlier |previous |last )?(?:e-?mail|message|notice)) (?:was|has been) sent (?:to you )?(?:in error|by mistake)\b"
ONLY_PART = r"\b(?:completed|processed|fulfilled) (?:your|the|this) (?:[\w-]+ ){0,3}?request (?:only )?(?:in part|partially|partly)\b|\b(?:partially|partly) (?:completed|processed|fulfilled) (?:your|the|this)\b|\brequest (?:was|has been) (?:only )?(?:partially|partly) (?:completed|processed|fulfilled)\b"
STILL_SHOWN = r"\b(?:listing|profile|page|record|information|data)\b[^.!?;]{0,80}?\b(?:remains?|stays?|(?:is|are) still) (?:online|listed|visible|published|public)\b"
YOU_SAY_SO = r"\byou (?:state|say|claim|wrote|said|mention)(?:ed)? that (?:we|i)\b"
STILL_TO_COME = r"\b(?:we (?:will|[\'’]ll) (?:delete|erase|remove) your (?:personal )?(?:data|information|details|records)|(?:the|your) (?:deletion|removal) (?:will|may|can) take)\b[^.!?;]{0,60}?\b\d+ (?:[\w-]+ )?(?:days|weeks|months)\b"
ONE_MORE_PRESS = r"\b(?:press|click|select|choose)(?: on)? (?:the )?\W?confirm\b"


def not_deleted_after_all(flat):
    """What a mail read as a deletion is when something else in it says that it is none, or 'done'."""
    sentences = re.split(r'(?<=[.!?;])\s+', flat)
    says = lambda pattern: any(re.search(pattern, said) and not re.search(IF_SO, said) for said in sentences)
    if says(ONLY_PART) or says(TAKEN_BACK) or says(OUTCOME_NO) or says(YOU_SAY_SO):
        return 'new_message' if re.search(VIEW_IT, flat) else 'unclear'
    if re.search(DELETED_IT, flat):
        return 'done'
    if turned_away(flat):
        return 'turned_away'
    if re.search(VIEW_IT, flat) and (says(LEFT_A_COMMENT) or says(NOT_VERIFIED) or says(NOT_THE_DELETION) or says(STILL_TO_COME) or says(ONE_MORE_PRESS)):
        return 'new_message'  # the real answer is behind the link
    if says(NOT_VERIFIED) or says(STILL_SHOWN):
        return 'unclear'
    return 'received' if says(STILL_TO_COME) else 'done'


def plainly(found, flat, holds_nothing):
    """What a mail read as `found` says outright further on, or `found`. `holds_nothing`: the reply as the rule for "no
    record" reads it, None where something in it rules that out."""
    if found in ('unclear', 'received', 'use_form') and wants_ad_id(flat) and (found != 'use_form' or re.search(AD_ID_BY_FORM, flat)):
        return 'wants_ad_id'
    if found in ('unclear', 'received', 'use_form') and holds_nothing is not None and re.search(NEVER_STORED, holds_nothing):
        return 'no_record'
    if found == 'moved' and re.search(NOTHING_LEFT, flat) and re.search(GOT_IT, flat) and not re.search(SENT_ELSEWHERE, flat):
        return 'received'
    if found == 'unclear' and re.search(ANSWERED_IN_PART + '|' + WILL_HONOR, flat):
        return 'received'
    if found == 'moved' and re.search(NO_REQUESTS_HERE, flat):
        return 'use_form'
    if found == 'unclear' and re.search(HERE_BY_FORM, flat):
        return 'use_form'
    if found in ('unclear', 'received') and re.search(THEIR_PAGE_FIRST, set_aside('use_form', flat)):
        return 'use_form'
    if found in ('unclear', 'received') and holds_nothing is not None:
        if re.search(NOTHING_FOUND_BARE + '|' + NOT_THESE_DETAILS, holds_nothing) and not re.search(STILL_LOOKING, holds_nothing):
            return 'no_record'
        nothing = next((m for m in re.finditer(FOUND_NOTHING, holds_nothing) if re.search(A_DENIAL_OF_IT, m.group(0))), None)
        if nothing:
            start = max(holds_nothing.rfind(end, 0, nothing.start()) for end in '.!?;') + 1
            rest = re.split(r'[.!?;]', holds_nothing[nothing.end():], maxsplit=1)
            if not re.search(STILL_LOOKING, holds_nothing[start:nothing.end()] + rest[0]) and not re.search(r'\bif\b', holds_nothing[start:nothing.start()]):
                return 'no_record'
    if found in ('done', 'unclear') and re.search(REST_LATER, flat):
        return 'received'
    if found in ('unclear', 'received', 'moved') and re.search(ONLY_BY_FORM, set_aside('use_form', flat)) and not (found == 'moved' and re.search(r'\b' + PRIVACY_INBOX, flat)):
        return 'use_form'
    return found


# "United States requests: please submit the request here ... We hold nothing on people outside the US": the second is about others.
HERE_BY_FORM = r"\b(?:united states|us|u\.s\.) (?:requests?|residents?|consumers?)\b[^.!?;]{0,120}\b(?:please )?submit (?:the|your|a) requests? (?:here|at|through|via|using|on)\b"
NONE_ABROAD = r"[^.!?;]*\b(?:outside(?: of)? the (?:us|u\.s\.|united states)|residents or citizens of)\b[^.!?;]*"


def classify(text, learned=(), *, letter='', company=''):
    flat = re.sub(NOT_ASKED, ' ', re.sub(NOT_NEEDED, ' ', ' '.join(str(text).lower().split())))
    flat = without_know_only(flat)
    said = {}

    def words_for(kind):  # the reply as a rule for this meaning reads it, or None where something in it rules the meaning out
        if kind not in said:
            checked = re.sub(OFFER_TO_CHECK, r'\1', flat) if kind == 'no_record' and 'if you' in flat else flat
            if kind == 'no_record' and re.search(HERE_BY_FORM, flat):
                checked = re.sub(NONE_ABROAD, ' ', checked)
                said[kind] = None if re.search(NOT_IF[kind], checked) else set_aside(kind, re.sub(NONE_ABROAD, ' ', flat))
                return said[kind]
            said[kind] = None if kind in NOT_IF and re.search(NOT_IF[kind], checked) else set_aside(kind, flat) if kind in SET_ASIDE else flat
        return said[kind]
    def built_in():
        found = by_rules()
        return not_deleted_after_all(flat) if found == 'done' else found
    def by_rules():
        found = first_rule()
        if found == 'wants_details' and form_first(flat):
            found = 'use_form'
        found = plainly(found, flat, words_for('no_record'))
        if found in ('unclear', 'received', 'refused', 'use_form') and turned_away(flat):
            return 'turned_away'
        if found in ('unclear', 'received', 'use_form') and (portal_code(text)[0] or reply_word(text)[0] or re.search(ACTION_VERIFY + '|' + FINISH_CLICK, flat)):
            return 'click_link'
        if found in ('unclear', 'received', 'use_form', 'click_link') and portal_message(flat):
            return 'new_message'
        if found in ('unclear', 'received', 'refused', 'use_form', 'moved', 'wants_id', 'wants_details') and each_email(flat):
            return 'each_email'
        if found in ('unclear', 'received') and re.search(LOG_IN_FIRST, flat):
            return 'log_in'
        if found in ('unclear', 'received', 'refused', 'wants_details') and re.search(WORK_DETAIL, flat):
            return 'wants_work'
        if found in ('unclear', 'received') and re.search(IDENTITY_LINK + '|' + CONFIRM_HERE, flat):
            return 'click_link'
        return 'done' if found in ('unclear', 'received') and only_marked_complete() else found
    def only_marked_complete():  # a ticket marked complete, or an opt-out they call finished, with no demand or refusal anywhere in the reply
        return ((re.search(MARKED_COMPLETE, words_for('done') or '') or words_for('done') is not None and re.search(OPT_OUT_FINISHED, flat)) and not re.search(REST_LATER, flat)
                and not any(kind in HOLDS_OPEN and re.search(asks, words_for(kind) or '') for kind, asks in REPLY_RULES))
    def first_rule():
        fallback = 'unclear'
        for kind, pattern in REPLY_RULES:
            if words_for(kind) is not None and re.search(pattern, words_for(kind)):
                if kind == 'received':
                    fallback = kind
                    break
                if kind == 'refused' and re.match(AUTOMATIC, flat):  # an automatic reply refuses nothing
                    return 'received'
                return 'done' if kind == 'suppressed' else kind
        outcome = short_answer(flat, letter, company)
        if outcome and words_for(outcome) == flat:
            return outcome
        return 'click_link' if finishes_opt_out(text) else fallback  # last: it never hides a demand, a refusal or a deletion
    # A rule someone taught is checked first, against the same words as the built-in rule for its meaning: a taught
    # "has been deleted" must not bring back what the safeguards above took out (issue 111). A taught rule that closes
    # the request gives way when the built-in rules find a demand, a refusal or a bounce in the same reply: one taught
    # phrase applies to every broker, and a reply that asks for an ID must never close a request because it also
    # carries the taught words.
    # The first taught rule that matches decides. A person's own rules come before the shared ones, newest first: teach()
    # moves a re-taught phrase to the end, so a later correction is read before an older, broader rule (issue 199, PR
    # #248). The shared list keeps learned.json's order. In each list a taught receipt is tried last: "replies to this
    # automated message are not reviewed" must not hide "please use our online privacy request form" in the same reply,
    # whichever was added first (sorted() keeps every other rule where it was).
    def receipts_last(rules):
        return sorted(rules, key=lambda rule: rule[0] == 'received')
    for kind, phrase in [*receipts_last(reversed(learned)), *receipts_last(LEARNED)]:
        if kind in MEANING and phrase in (words_for(kind) or ''):
            if kind in SETTLED and built_in() in HOLDS_OPEN:
                return built_in()
            # A taught receipt gives way to a new address or a bounce (issue 173): "does not constitute confirmation" closed
            # AmeriList's "you have reached the incorrect email address", so the letter never went to the address it named.
            # Only these two: a receipt taught over a misread refusal or "use our form" must keep fixing that misread.
            if kind == 'received' and built_in() in ('moved', 'bounced'):
                return built_in()
            return kind
    return built_in()


# The broker's own number for the request (issue 115): "Ticket #48213", "Case Number: 00123456", "your request ID is
# DSR-10447", "Your request (12345) has been received", "[#REQ-237981]". Quoting it in a follow-up or a complaint shows the request entered their system. A
# number has a digit and at least four characters; ours (req-...) and dates are not theirs. Not "confirmation" or
# "code": those are what a broker sends to verify you, not a number for the request.
# Each run of spaces is taken by one \s* only: "\s*[:#]?\s*\(?#?\s*" let three of them share one run, so "ticket"
# followed by a few thousand spaces took minutes, and a reply made that way held up every run behind it. The text it
# finds is the same: spaces, then a ":" or "#" with spaces after it, then "(" or "#" with spaces after them.
THEIR_LABEL = r'\b(?:ticket|case|request|reference|ref|incident|inquiry|enquiry|submission|dsar|dsr)(?:\s*(?:number|no\.?|num|id))?(?:\s+is)?\s*(?:[:#]\s*)?(?:\(#?\s*|#\s*)?([A-Za-z0-9][\w-]{3,40})'
THEIR_STAMP = r'#([A-Za-z]{2,8}-\d{3,})\b|\b((?:DSAR|DSR|REQ|CASE|TKT|INC)-\d{4,}(?:-\d+){0,3})\b'


def their_ref(text, ours=''):
    """The first number a broker's reply gives its request, in its own spelling; '' if none. `ours` is the reply as the
    rules read it, with every sentence of our own letters taken out: a number only in what we wrote is not theirs.
    Nor is the start of an email address, as in "your request (name99@...)"."""
    for match in re.finditer(THEIR_LABEL + '|' + THEIR_STAMP, str(text), re.I):
        number = next(part for part in match.groups() if part).rstrip('-_')
        if (re.search(r'\d', number) and len(number) >= 4 and not re.fullmatch(r'req-[0-9a-f]{8}', number, re.I)
                and not re.fullmatch(r'\d{1,4}[-_]\d{1,2}[-_]\d{1,4}', number) and not re.match(r'[\w.+-]*@', str(text)[match.end():match.end() + 80]) and (not ours or number.lower() in ours)):
            return number
    return ''


def find_ref(state, text):
    """Replies quote the subject line, and the subject line carries the reference."""
    for ref in re.findall(r'req-[0-9a-f]{8}', str(text).lower()):
        if ref in state['requests']:
            return ref
    return ''


def maybe_refs(state, text, most=9):
    """Requests a reply with no reference could answer (issue 115). Brokers rewrite subject lines, and the reference goes
    with them; what stays is the broker: its mail domain on a pasted From line or in a signature, or its name in the letter
    it quotes. A mail provider's domain says nothing, and a name counts only as whole words, without its legal form.
    Nothing is recorded from this: the person picks. A name is the weaker sign, since footers and dates carry names too
    ("Follow us on LinkedIn", "Wednesday"), and some brokers are called that."""
    flat = ' '.join(str(text).lower().split())
    def sign(broker):
        """2 when the reply carries the broker's own mail domain, 1 when only its name, 0 when neither."""
        domain = addresses.email_domain(broker.get('email'))
        if domain and domain not in inbound.SHARED_MAIL and re.search(r'(?<![\w-])' + re.escape(domain) + r'(?![\w-])', flat):
            return 2
        words = registry.name_key(broker.get('name', '')).split()
        return int(len(''.join(words)) >= 4 and bool(re.search(r'(?<!\w)' + r'\W+'.join(map(re.escape, words)) + r'(?!\w)', flat)))
    found = [(sign(state['brokers'].get(request['broker']) or {}), request) for request in state['requests'].values()]
    found = [(how, request) for how, request in found if how]
    # The person types the first number in a hurry, so the likeliest comes first: the company's own mail domain, then a
    # name alone; a request still open, then a closed one (a broker can confirm a deletion after an earlier receipt);
    # the latest letter, then older ones, then letters never marked sent (issue 96). A name alone still counts when a
    # domain matched too: a broker can answer from a privacy service's domain, not the one the letter went to.
    found.sort(key=lambda pair: (-pair[0], inbound.closed(pair[1]), -(pair[1].get('sent_at') or 0)))
    return [request['ref'] for _, request in found[:most]]


def about(state, ref):
    """One line that tells requests apart: the reference, the company, when the letter went, where it stands."""
    request = state['requests'][ref]
    company = (state['brokers'].get(request['broker']) or {}).get('name', request['broker'])
    went = 'sent ' + clock.day(request['sent_at']) if request.get('sent_at') else ''
    theirs = 'their number ' + request['their_ref'] if request.get('their_ref') else ''
    return '  '.join(part for part in (ref, company, went, tracker.STATE_WORDS.get(request['state'], request['state']), theirs) if part)


def refused_twice(state, profile, broker, request, result, why=templates.DECLINED):
    """They said no twice: one final notice, then the regulator. Fills in `result`."""
    request['state'] = 'refused'
    if 'final_notice' in request['answers']:
        result['meaning'] += ' You already sent the final notice. See "chase" for where to complain.'
    elif laws.REGULATOR[request['law']][0]:
        subject, body = templates.final_notice(profile, broker, request['law'], request, why)
        request['answers'].append('final_notice')
        request['notice_due'] = clock.now() + laws.NOTICE_DAYS * clock.DAY
        draft = records.queue(state, profile, broker, request['ref'], 'final-notice', subject, body) if broker.get('email') else ''
        result['answer'] = {'to': broker.get('email', ''), 'subject': subject, 'body': body, 'draft': draft, 'kind': 'final_notice'}
        records.log(request, 'Final notice written. They have ' + str(laws.NOTICE_DAYS) + ' days.')
    else:
        request['notice_due'] = clock.now() + laws.NOTICE_DAYS * clock.DAY  # no notice to write there, but the same days pass
        result['meaning'] += ' ' + laws.REGULATOR[request['law']][1]


# Replies quote the letter they answer, and our letters name the very outcomes the rules look for: "the specific reason
# any part of this request is declined", "if you hold no record matching the details", "you have asked for an identity
# document". Read as the broker's words, a quoted reminder closes a request that is still open and a quoted answer counts
# as a second refusal. So every sentence the tool writes on a request is taken out of the reply before it is read.
def our_letters(state, request):
    """Everything this tool writes on a request, in its current words, the way a broker would quote it back."""
    profile, broker, law, ref = person.for_broker(state['profile'], state['brokers'][request['broker']]), state['brokers'][request['broker']], request['law'], request['ref']
    letters = [request['subject'], request['body'], templates.form_text(state['profile'], law, ref), templates.ID_WALL]
    letters += [templates.first_letter(profile, broker, law, ref)[1]]
    if request.get('sent_at'):
        letters += [templates.reminder_letter(profile, broker, law, request)[1], templates.NO_ADDRESS] + [templates.answer_letter(profile, broker, law, request, kind)[1] for kind in templates.ANSWERS] + list(templates.OLD_ANSWERS)
        letters += [templates.final_notice(profile, broker, law, request, why)[1] for why in (templates.DECLINED, templates.FORM_AGAIN)] if laws.REGULATOR[law][0] else []
        letters += [request['partial_body']] if request.get('partial_body') else []
    return letters


def without_our_words(text, letters):
    """The reply with our sentences taken out, wherever they are quoted and however they are marked (>) or rewrapped.
    A sentence is matched word for word, whatever stands between the words: a helpdesk that re-spaces a quote ("above ,
    say so") or swaps its quote marks still quoted us, and what is left would read as the broker's own words (issue 111)."""
    def flat(words):
        return ' '.join(str(words).lower().replace('’', "'").split())
    reply = flat(re.sub(r'(?m)^[ \t]*(?:>[ \t]?)+', ' ', str(text)))
    for letter in letters:
        for sentence in {flat(part) for line in str(letter).splitlines() for part in re.split(r'(?<=[.!?])\s+', line)}:
            words = re.findall(r'\w+', sentence)
            if len(sentence.split()) >= 3 and words:  # whole sentences only, never a stray word that could be part of theirs
                reply = re.sub(r'(?<!\w)' + r'\W+'.join(map(re.escape, words)) + r'(?!\w)', ' ', reply)
    return reply


def above_the_quote(request, text):
    """What a reply says above the message it quotes, for a request that reached them another way than by this program, such
    as their contact form: the words quoted there are your own, and the program has no copy to take out."""
    if request.get('sent_at'):
        return text
    above = re.split(r'(?im)^[ \t>*_]*(?:From|Von|De)\s*:.{3,300}\n(?:[ \t>*_]*\n)?[ \t>*_]*(?:Sent|Date|Gesendet|Envoy\xe9|Enviado)\s*:|^[ \t>]*On .{8,200} wrote:', str(text), maxsplit=1)[0]
    return above if len(above.split()) >= 8 else text


# --- Answers for only part of what the letter gave ------------------------------------------------------------------

# A confirmation can name one of the addresses the broker was given and say nothing of the rest. These say it covers them all.
ALL_ADDRESSES = (r'\b(?:other )?(?:e-?mail )?addresses (?:(?:that )?(?:you|were) |(?:named |listed |given |provided |included )?in your (?:message|request|letter|e-?mail))'
                 r'|\b(?:all|both|each|every|any) (?:of )?(?:(?:the|your|these|those) )?(?:e-?mail )?address(?:es)?\b|\baddress\(es\)')
# A quoted letter starts with who sent it, and a mailing program's footer says where the mail went. Neither is the broker
# saying which address it covered.
AN_ADDRESS = r'(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+'
QUOTED_SENDER = (r'\b(?:from|von|de|da|van|fra|från) ?: *(?:mailto:|[^:]){0,160}?' + AN_ADDRESS + r'(?:mailto:|[^:]){0,160}?'
                 r'\b(?:sent|date|to|gesendet|datum|envoyé|enviado|fecha|inviato|data|verzonden|sendt|skickat) ?:'
                 r'|' + AN_ADDRESS + r'[>\])]* *(?:wrote|a écrit|ha scritto|escribió|schreef|skrev) ?:'
                 r'|\b(?:schrieb|skrev|schreef) (?:mailto:|[^:]){0,120}?' + AN_ADDRESS + r'[>\])]* ?:'
                 r'|\bdon[\'’]?t often get e-?mail from ' + AN_ADDRESS)
SENT_TO = r'\bthis (?:e-?mail|message) (?:was|is|has been) (?:sent|intended|delivered) (?:only )?(?:to|for) ?[<\[(]?' + AN_ADDRESS
LISTS_ADDRESS = r'\be-?mail address[\s*_]*:[\s*_]*(?:<?mailto:)?' + AN_ADDRESS  # how our letters list one
# "We found nothing associated with your email address" answers for one address. Read a sentence at a time: "contact us
# using the email address below" is not about a search.
ONE_EMAIL = (r'\b(?:(?:associated|linked|connected|tied|related|relating|registered) (?:with|to)|match(?:es|ing)?|under|for|with|using|by|via|against) '
             r'(?:only )?(?:your|this|that|the) (?:provided |given |supplied )?e-?mail(?: address\b(?!\(es\))|\b(?! address))')
A_SEARCH = r'\b(?:no|not|nothing|none|unable|search(?:ed)?|checked|looked)\b|n[\'’]t\b'
TO_REACH_THEM = r'\b(?:contact|reply|respond|write|reach|questions?|thank(?:s| you))\b'
# A reply that speaks of a name, or of everything the letter gave, looked further than one address.
LOOKED_FURTHER = (r'\bnames?\b|\bidentifiers?\b|\b(?:details|information|data) (?:that )?(?:you(?:[\'’]ve| have)? )?(?:provided|gave|supplied|submitted|shared|included)\b'
                  r'|\b(?:details|information) (?:in|from) your (?:request|letter|e-?mail|message)\b')


def names_address(text, address):
    """Whether the reply names this address, written out or masked the way confirmation pages do (a****n@example.com)."""
    local, _, domain = address.lower().partition('@')
    ends = re.escape(domain) + r'(?![\w-]|\.[\w-])'
    masked = re.escape(local[0]) + r'[*\u2022\ufffdx.]{2,}' + (re.escape(local[-1]) if len(local) > 1 else '') + '@'
    return bool(re.search(r'(?<![\w.+-])(?:' + re.escape(local) + '@|' + masked + ')' + ends, text.lower()))


def left_out(profile, kind, theirs, letter):
    """What a "deleted" or "nothing held" answered for only in part: the addresses to ask about once more, and the kind
    of letter that asks. None when it covers everything, or does not say what it covers: that is taken as all of it.
    Only addresses the letter already gave are ever named again."""
    listed = {line.split(': ', 1)[1].strip().lower() for line in letter.splitlines() if line.strip().startswith(('Email address: ', 'Other email address: '))}
    given = [address for address in person.lookup_emails(profile) if address.lower() in listed]
    text = re.sub(QUOTED_SENDER + '|' + SENT_TO, ' ', ' '.join(str(theirs).split()), flags=re.I).lower()
    if not given or re.search(ALL_ADDRESSES, text):
        return [], ''
    named = [address for address in given if names_address(text, address)]
    if named:
        return [address for address in given if address not in named], kind
    if kind != 'no_record' or (len(given) < 2 and not profile.get('reply_only')) or re.search(LOOKED_FURTHER, text):
        return [], ''
    # The address the letter came from, written out, says the same as "your email address".
    text = re.sub(r'(?:(?:your|this|that|the) e-?mail(?: address)?:? )?[<\[("]?(?<![\w.+-])' + re.escape(profile['email'].lower()) + r'(?![\w-]|\.[\w-])[>\])"]?', 'your email address', text)
    searched = any(re.search(ONE_EMAIL, piece) and re.search(A_SEARCH, piece) and not re.search(TO_REACH_THEM, piece) for piece in re.split(r'[.!?;]', text))
    return (given, 'one_email') if searched else ([], '')


def answered_the_rest(state, request, text):
    """They answer in one mail for each of your addresses. A letter asking about the others that still waits to go out is
    taken back once later mails named each of them."""
    letter = lambda item: item['ref'] == request['ref'] and item['label'] == 'answer-partial'
    if not request.get('partial_for') or not any(letter(item) for item in state.get('mail', [])):
        return False
    # Taking our own words out would take 'the email address "x"' of theirs too, as the letter has "Email address: x".
    ours = ['\n'.join(line for line in str(body).splitlines() if not re.search(LISTS_ADDRESS, line, re.I)) for body in our_letters(state, request)]
    said = re.sub(LISTS_ADDRESS + '|' + QUOTED_SENDER + '|' + SENT_TO, ' ', without_our_words(text, ours), flags=re.I)
    left = [address for address in request['partial_for'] if not names_address(said, address)]
    request['partial_for'] = left
    if left:
        return False
    records.log(request, 'They answered for your other addresses too, each in a mail of its own.')
    records.clear_mail(state, letter, sent=False)
    request.pop('partial_for')
    return True


def ask_about_the_rest(state, request, broker, kind, theirs):
    """One letter about what their answer left out, or None. The request stays closed as they said: if they never
    answer this one, nothing is late, no reminder follows, and nothing is listed for a complaint."""
    if request.get('via') == 'form' or not request.get('sent_at') or not broker.get('email') or 'partial' in request['answers']:
        return None  # a form is told one address at a time, and nobody is asked twice
    mine = person.for_broker(state['profile'], broker)
    missing, why = left_out(mine, kind, theirs, request['body'])
    if not missing:
        return None
    subject, body = templates.partial_letter(mine, broker, request, why, missing)
    request['answers'].append('partial')
    request['partial_for'] = list(missing)
    request['partial_body'] = body  # known again when they quote it
    draft = records.queue(state, state['profile'], broker, request['ref'], 'answer-partial', subject, body)
    records.log(request, 'Answer written (partial): ' + ('they searched by one email address only.' if why == 'one_email' else 'they named only some of your addresses.'))
    return {'to': broker['email'], 'subject': subject, 'body': body, 'draft': draft, 'kind': 'partial', 'why': why}


# What a request to delete, opt out or see your data is called in mail that asks something of you.
YOUR_REQUEST = r"\b(?:deletion|delete|removal|opt[- ]?out|erasure|privacy|data|consumer)(?: \w+)? requests?\b|\brequests? to (?:delete|remove|erase|opt)|\bright to (?:delete|erasure)\b|\b(?:removal|deletion|opt[- ]?out) process\b"


def still_needs_you(state, request, kind, theirs, to, at):
    """Whether mail that came after a request closed asks you for one more step, or came before that about another address of yours: log in and ask there, or confirm it. A
    receipt, "use our form" and a demand change nothing then, as they are most often their automatic reply."""
    shut = inbound.closed_at(request)
    if not shut or not at or not at < shut + inbound.CLOSED_WATCH * clock.DAY or request.get('rounds') or not re.search(YOUR_REQUEST, theirs, re.I):
        return False
    if at <= shut and not (at >= (request.get('sent_at') or 0) and inbound.closed_for_another(state, request, to)):
        return False
    return kind == 'log_in' or kind == 'click_link' and not re.search(SURVEY, theirs, re.I) and not portal_code(theirs)[0] and inbound.news_in(request, kind, theirs, at)


SETTLED = {'done': 'it is deleted', 'no_record': 'they hold nothing on you'}  # what closes a request for good


VERIFY_WORDS = r'verif|confirm|validat|activat'
NOT_VERIFY = r'unsubscribe|opt-?out of (?:e-?mail|marketing)|privacy[- ]?(?:policy|notice|statement)|terms|preferences|cookie|not[- ]my[- ]request|did ?n.?t (?:make|send|submit)|satisfaction|survey|feedback|rate (?:us|our)'
# A help desk's "how did we do?" mail: it has a link to click, but asks nothing of your request.
SURVEY = r'\b(?:how would you rate|rate (?:our|your|the) (?:customer )?(?:service|support|experience)|satisfaction survey|customer satisfaction|tell us how we did|how did we do)\b'


# "Please submit a separate request for each address at https://..." is their form, though the mail also talks of the
# verification code the form sends (DealMachine's did).
SUBMIT_AT = (r'\b(?:please|must|should|(?:need|have) to)\s+(?:\w+\s+){0,2}?(?:submit|complete|fill (?:out|in)|make|use)\b[^.!?]{0,80}\b(?:request|form|portal)s?\b'
             r'[^.!?]{0,60}\b(?:at|via|through|using|on)\b[^.!?]{0,20}https://')


def form_not_confirm(state, request, theirs, text, links):
    """Whether mail that reads as "confirm your email" really sends you to their form: it says to submit a request at a
    link, that link is a form of theirs, and it has no link to confirm with. Not once your form went in."""
    broker = state['brokers'][request['broker']]
    return (bool(re.search(SUBMIT_AT, theirs)) and not any(re.search(r'\bform submitted\b', line, re.I) for line in request['log'])
            and verify_link(broker, links_of(text, links)) == ('', '')
            and bool(formcheck.form_link(text, broker, person.for_broker(person.need_profile(state), broker), request['ref'])))


def links_of(text, links):
    return links if links is not None else [(url.rstrip('.,;:)]>\''), '') for url in re.findall(r'https://[^\s<>"]+', str(text))]


# "Access code: A1b2C3": a code you asked for to get into their portal, often letters and digits mixed.
PORTAL_CODE = re.compile(r"\b(?:access|log[- ]?in|sign[- ]?in) (?:pass)?code(?: is)? ?: ?((?=[A-Za-z]*\d)[A-Za-z0-9]{4,10}|\d{3}[ -]\d{3})(?![\w-])", re.I)
PORTAL_CODE_FOR = r"\b(?:portal|(?:access|view|open|see) (?:the |your |this )?(?:privacy |data )?request)\b"
LASTS = r"\b(?:valid|works?|good|expires?)\b[^.!?]{0,20}\b(\d{1,3} (?:minute|hour|day)s?)\b"


def portal_code(text):
    """The one-time code to get into a broker's portal, and how long they say it works: ('A1b2C3', '15 minutes'), or ('', '')."""
    flat = ' '.join(str(text).split())
    found = PORTAL_CODE.search(flat)
    if not found or not re.search(PORTAL_CODE_FOR, flat, re.I):
        return '', ''
    lasts = re.search(LASTS, flat, re.I)
    return found.group(1), lasts.group(1).lower() if lasts else ''


CODE_WORDS = r'\b(?:one[- ]time|verification|validation) (?:pass)?(?:code|pin|password)\b'
# A code with letters in it ("Verification code: K7m2QX"): right after a colon or "is", or alone on the next line.
LETTER_CODE = r'(?:(?: is)? ?: *\n?\s*| is +|[^\S\n]*\n\s*)(?P<code>[A-Za-z0-9]{4,10}|[A-Za-z0-9]{3,5}-[A-Za-z0-9]{3,5})(?![\w-])(?P<rest>[^\n]*)'


def letter_code(text):
    """The code with letters in it that a broker sent, just as they wrote it (small and capital letters can matter), or ''."""
    for said in re.finditer(CODE_WORDS, str(text), re.I):
        found = re.match(LETTER_CODE, str(text)[said.end():])
        if not found or not re.search('[A-Za-z]', found['code']):
            continue
        code, colon = found['code'], ':' in str(text)[said.end():said.end() + found.start('code')]
        if not colon and ' is ' not in found.group(0)[:found.start('code')] and found['rest'].strip():
            continue  # the first word of a sentence on the next line
        if re.search(r'\d', code) or re.search('[a-z][A-Z]|[A-Z]{2}[a-z]', code) or colon and code.isupper() and not found['rest'].strip():
            return code
    return ''


def verify_code(text):
    """The code a broker sent to type into its page instead of a link to click, and how long they say it works: ('0412345',
    '30 minutes'), or ('', '')."""
    flat, letters = ' '.join(str(text).split()), letter_code(text)
    if letters:
        lasts = re.search(LASTS, flat, re.I)
        return letters, lasts.group(1).lower() if lasts else ''
    for said in re.finditer(CODE_WORDS, flat, re.I):
        number = r'(?<![\w#/-])(\d{4,10}|\d{3}[ -]\d{3})(?![\w/-])'
        found = re.search(number, flat[said.end():said.end() + 160]) or re.search(number + r' is (?:your|the) (?:\w+ ){0,3}$', flat[max(said.start() - 60, 0):said.start()])
        if found:
            lasts = re.search(LASTS, flat, re.I)
            return re.sub(r'\D', '', found.group(1)), lasts.group(1).lower() if lasts else ''
    return '', ''


# The page a customer system opens to confirm an address, for the company that uses it. Only that page: the rest of such a
# site belongs to anyone who has an account there.
CONFIRM_PAGE = r'https://crm\.zoho(?:cloud)?\.(?:com|eu|in|jp|ca|sa|uk|com\.au|com\.cn)/crm/doubleoptin\?'


def subject_says(subject):
    """What a mail's subject says, to tell two mails to confirm from one sent twice."""
    return re.sub(r'[\W\d_]+', ' ', str(subject).lower()).strip()[:80]


def verify_link(broker, links, opt_out=False):
    """The link to confirm your email, if it is on the broker's own website or a privacy-form service it uses: (link,
    host of a confirm link that goes anywhere else). The tool never opens it; you do, after a look at where it goes.
    `opt_out`: the mail finishes an opt-out, so a link worded that way counts too, by its words only: their opt-out page is
    often linked in the same mail."""
    import urllib.parse
    theirs = {d for d in formcheck.their_domains(broker) if d not in inbound.SHARED_MAIL} | set(formcheck.FORM_HOSTS)
    elsewhere = ''
    for url, words in links:
        url = formcheck.unwrapped(url)
        host = (urllib.parse.urlsplit(url).hostname or '').lower()
        said = (url + ' ' + words).lower()
        for d in theirs:  # a company called "Verified Records" says nothing about where its links go
            said = said.replace(d, ' ')
        finishes = opt_out and re.search(r'\bopt[- ]?out\b|\b(?:complete|finish|finali[sz]e)\b', words.lower()) and not re.search(r'https?://|\bwww\.', words.lower())
        said = re.sub(r'/privacy[- ]?(?:policy|notice|statement)(?=/(?:verif|confirm|validat|activat))', '/', said)  # .../privacy-policy/confirm?token=... is no policy
        if not host or not (finishes or re.search(VERIFY_WORDS, said) or re.match(CONFIRM_PAGE, url, re.I)) or re.search(NOT_VERIFY, said):
            continue
        if any(inbound.under(host, d) for d in theirs) or re.match(CONFIRM_PAGE, url, re.I):
            return url, ''
        elsewhere = elsewhere or host
    return '', elsewhere


def confirm_here_link(broker, text):
    """The address written right after "if you made it, confirm it here:", if it is on the broker's own website, or ''."""
    found = re.search('(?:' + CONFIRM_HERE + r')[^.!?;]{0,30}?(https://[^\s<>"\')\]]+)', ' '.join(str(text).split()), re.I)
    host = (urllib.parse.urlsplit(found.group(1)).hostname or '').lower() if found else ''
    return found.group(1).rstrip('.,;:') if host and any(inbound.under(host, d) for d in formcheck.their_domains(broker) if d not in inbound.SHARED_MAIL) else ''


OPENS_IT = r"\b(?:view|open|access|see|read|go to|reply to|log ?in|sign ?in)\b|\bportal\b"


def portal_link(broker, links):
    """The link to the message in their portal, if it is on their own website or a privacy-form service: (link, host of
    one that goes anywhere else). The tool never opens it."""
    theirs = {d for d in formcheck.their_domains(broker) if d not in inbound.SHARED_MAIL} | set(formcheck.FORM_HOSTS)
    elsewhere = ''
    for url, words in links:
        parts, said = urllib.parse.urlsplit(url), words.lower()
        host = (parts.hostname or '').lower()
        if parts.scheme != 'https' or not host or re.search(NOT_VERIFY, said + ' ' + parts.path.lower()):
            continue
        if not (re.search(OPENS_IT, said) or not said.strip(' <>') and re.search(r'portal|privacyaccess|request|ticket', parts.path.lower())):
            continue
        if any(inbound.under(host, d) for d in theirs):
            return url, ''
        elsewhere = elsewhere or host
    return '', elsewhere


def read_reply(state, ref, text, links=None, to='', at=0):
    """Record a broker's reply and say what to do. Returns the answer to send, if there is one. `to` is the address of
    yours it came to, which says which one it is about where a broker wants a form for each. `at`: when it was sent."""
    result = take_reply(state, ref, text, links, to, at or 0)
    rounds.settle(state['requests'][result['ref']])
    return result


SAME_MOMENT = 120  # seconds: two mails this close were sent together, so neither answers the other


def you_can_send(state, request, theirs):
    """Which details this mail asks for that you may send: saved, ticked for letters, not sent to them yet, and not after
    a second refusal. The rest is answered as always."""
    if request['state'] not in ('sent', 'acknowledged', 'answered', 'verify_email', 'message') or 'final_notice' in request['answers'] or request.get('via') == 'form':
        return []
    asked = [key for key, words in ASKS_FOR.items() if re.search(words, theirs, re.I)]
    return tracker.can_send(state, {**request, 'asks': 'wants_' + '_'.join(asked)}) if asked else []


# "We will honor your request for deletion."
WILL_HONOR = r"\b(?:we|i)(?: will|[\'’]ll| are going to) (?:now )?(?:honou?r|fulfil?l|comply with|carry out|complete) (?:your|this|the) (?:[\w-]+ )?requests?\b(?! (?:if|once|when|after|as soon as|unless)\b)"


def agrees(request, words):
    """Whether they asked for a detail only you may send, and now say they will do it without."""
    return request['state'] == 'message' and bool(request.get('asks')) and bool(re.search(WILL_HONOR, ' '.join(str(words).split()), re.I))


def stop_asking(request):
    records.log(request, 'They will do it without that detail.')
    request['state'] = 'acknowledged'
    for old in ('asks', 'before_message', 'message_link'):
        request.pop(old, None)


def take_reply(state, ref, text, links, to, at):
    profile = person.need_profile(state)
    if not str(text).strip():
        raise errors.Oops('That reply is empty. Paste what the broker wrote.')
    given = str(ref or '').strip()
    ref = given or find_ref(state, text)
    if not ref:
        maybe = maybe_refs(state, text)
        raise errors.Oops('I cannot tell which request this reply is about. Give the reference: it is in the subject line and looks like req-1a2b3c4d. '
                          + ('The reply names a company you wrote to, so it may answer: ' + '; '.join(about(state, key) for key in maybe) + '.' if maybe else
                             'Looking the company up by name shows the references of your letters to it.'))
    request = state['requests'].get(ref)
    if not request:
        raise errors.Oops('No request with reference ' + ref + '.')
    text = str(text)[:READ_LIMIT]  # the reference was looked for in all of it; the rules read the first pages
    # Issue 113: a reference given by hand, for a reply that names only another broker's requests, is a mix-up of files
    # that would close the wrong request. One of the same broker's other requests is its own business.
    company = lambda key: (state['brokers'].get(state['requests'][key]['broker']) or {}).get('name', state['requests'][key]['broker'])
    named = [key for key in dict.fromkeys(re.findall(r'req-[0-9a-f]{8}', str(text).lower())) if key in state['requests']]
    if given and named and given not in named and all(state['requests'][key]['broker'] != request['broker'] for key in named):
        raise errors.Oops('This reply names ' + ', '.join(key + ' (' + company(key) + ')' for key in named) + ', not ' + given + ' (' + company(given) + '). '
                          'Nothing was recorded. Check that it is the right reply; if it does answer ' + given + ', take the other reference out of it and paste it again.')
    noted = ''
    if request['state'] == 'draft':
        # Issue 96: the letter went from the send page and nobody told the tool, or it went once and was redrafted to a
        # new address the broker gave (sent_at is set then). A reply naming the request says it reached them, so it is
        # recorded as sent (an earlier sent_at is kept; the deadline counts from today) and read like any other reply.
        tracker.mark_sent(state, [ref])
        noted = ' (It was still down as not sent. Their reply says it reached them, so it is recorded as sent now.)'
    if records.silent(request):
        tracker.answered_late(request)
    rounds.answered(request, to, text, mailboxes.own_addresses(state))
    theirs = without_our_words(above_the_quote(request, text), our_letters(state, request))
    broker = state['brokers'][request['broker']]
    kind = classify(theirs, state.get('learned', ()), letter=request['body'], company=broker['name'])
    if kind == 'done' and opt_out_alone(request, theirs):
        kind = 'suppressed'
    if kind == 'turned_away' and laws.has_law(request):
        kind = 'refused'  # a law stands behind you there, so they are answered like anyone else who says no
    if records.only_opted_out(request) and (kind in ('click_link', 'log_in', 'new_message') or kind == 'received' and promises_deletion(theirs)):
        tracker.answered_late(request)  # the deletion goes on after all
    if kind == 'click_link' and re.search(SURVEY, theirs, re.I):
        kind = 'unclear'
    if request['state'] == 'id_wall' and not request.get('sent_at') and kind in inbound.FORM_KINDS:
        # Their form was closed to you, and they answer all the same: you reached them another way, their contact form say.
        request.update(state='sent', sent_at=at or clock.now(), due_at=(at or clock.now()) + laws.DEADLINE_DAYS[request['law']] * clock.DAY)
        records.log(request, 'They answered a request you made another way. They have until ' + clock.day(request['due_at']) + '.')
    if kind == 'click_link' and form_not_confirm(state, request, theirs, text, links):
        kind = 'use_form'
    last_step = kind in ('use_form', 'unclear', 'received') and inbound.last_step(request, theirs)
    last_link = ''
    if last_step:  # the page is a form: it goes to Forms with their new link, or, with no link to be found, under Confirmations
        last_link = '' if request.get('rounds') else formcheck.form_link(formcheck.with_links(text, links_of(text, links)), broker, person.for_broker(profile, broker), ref)
        kind = 'use_form' if last_link else 'click_link'
    result = {'ref': ref, 'broker': broker['name'], 'kind': kind, 'meaning': MEANING[kind] + noted, 'answer': None}
    records.log(request, 'Reply: ' + kind + '.')
    if kind in ('done', 'no_record'):
        answered_the_rest(state, request, above_the_quote(request, text))
    if still_needs_you(state, request, kind, theirs, to, at):
        records.log(request, 'Open again: they still need something from you' + (' for ' + to if to else '') + '.')
        request.pop('by_page', None)
        request.update(state='sent', due_at=max(request.get('due_at') or 0, clock.now() + records.SILENCE_DAYS * clock.DAY))
    if kind == 'click_link' and request['state'] == 'done' and request.pop('by_page', None):  # their page said deleted, but they still wait for you
        records.log(request, 'Open again: they want you to confirm before it is done.')
        request['state'] = 'sent'
    extra = request['state'] in SETTLED and 'partial' in request['answers']  # what they answer now is about that one extra letter
    if kind == 'bounced' and not extra:  # the address it went to is dead: the next inbox check looks on their website for a better one
        request['bounced_to'] = broker.get('email', '')
        request.pop('address_looked', None)
        formcheck.note_bounce(state, request)
    number = their_ref(text, theirs)
    if number and number != request.get('their_ref'):  # the first one stays theirs; a later one is kept in the log
        records.log(request, 'Their reference: ' + number + '.')
        request.setdefault('their_ref', number)
        result['their_ref'] = request['their_ref']
    if kind == 'unclear':
        result['meaning'] += ' Then teach me, so I read the next one myself: teach KIND "a few words from it". KIND is one of: ' + ', '.join(k for k in MEANING if k != 'unclear') + '.'
    unusable = formcheck.unusable_form(request)
    if request['state'] == 'wont_delete' and kind == 'suppressed':
        request['before_refusal'] = {**(request.get('before_refusal') or {}), 'opted_out': True}
        records.log(request, 'They say they opted you out. Still not deleted.')
        return result
    if records.only_opted_out(request) and kind not in SETTLED:
        result['meaning'] = 'They opted you out before, and this changes nothing: nothing is sent.'
        records.log(request, 'Kept as opted out only: a later reply read as ' + kind + ' changes nothing.')
        return result
    if request['state'] == 'wont_delete' and kind not in SETTLED:
        # You marked them as refusing to delete you: nothing is written to them, and only word that it is deleted, or that
        # they hold nothing, changes that. Most often this is their automatic reply again.
        result['meaning'] = 'You marked them as refusing to delete you, so this changes nothing and nothing is sent. If they changed their mind, press Manage, then "Try them again".'
        records.log(request, 'Kept as refusing to delete: a later reply read as ' + kind + ' changes nothing.')
        return result
    if request['state'] == 'refused' and kind == 'use_form' and 'not_resident' in unusable:
        # Most often their automatic reply to the final notice. That form is not for you: back in Forms, it would go round again.
        result['meaning'] = 'They point to their form again, and you said it is not for you, so this changes nothing. When the days of the final notice are over, they move to Refused to Delete.'
        records.log(request, 'Kept as refused twice: they point to their form again.')
        return result
    # A mail domain anyone can sign up at says nothing about who holds an address there: for a broker at gmail.com, any
    # gmail.com address in a reply would pass for theirs, and the letter would go to a stranger. Such a new address is
    # left for the person to check.
    broker_domain = addresses.email_domain(broker.get('email'))
    broker_domain = '' if broker_domain in inbound.SHARED_MAIL else broker_domain
    named = [a for a in re.findall(r'(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+', str(text).lower()) if kind == 'moved' and a != broker.get('email', '').lower() and broker_domain and addresses.plain_domain(a) == broker_domain]
    # "Contact the right team: sales@..., billing@..., privacy@..." names many; the privacy one is ours, not the first.
    moved = next((a for a in named if re.match(PRIVACY_INBOX, a)), named[0] if named else '')
    # Their newer word makes what waits to go to them out of date (issues 49 and 50): a new excuse gets its own answer, and
    # "done", "nothing held", a bounce or a new address leaves nothing to send. "Received", a link to click or a reply
    # nobody can read changes nothing, so the mail waiting for them stays.
    out_of_date = bool(moved) or kind in ('done', 'no_record', 'bounced', 'wants_ad_id', 'wants_work', 'log_in') or kind in templates.ANSWERS
    queued_partial = any(item['ref'] == ref and item['label'] == 'answer-partial' for item in state.get('mail', []))
    # Told that their form is not for you, they answer with a form: the same one again is a second refusal (see below).
    told = kind == 'use_form' and request['state'] == 'answered' and 'not_resident' in request['answers'] and not any(item['ref'] == ref for item in state.get('mail', []))
    been = [formcheck.request_form(state, request), request.get('named_form')] if told else []
    if out_of_date:  # what they say now replaces it; it is set aside, never counted as sent
        records.clear_mail(state, lambda item: item['ref'] == ref, sent=False)
    if moved:  # only an address on the broker's own domain is believed; anything else could be anyone
        roster.move(broker, moved)
        mine = person.for_broker(profile, broker)
        if request.get('via') == 'form':
            request.pop('via', None)
            subject, body = tracker.write_letter(mine, broker, request['law'], ref, False)
            request.update(subject=subject, body=body)
        request.update(state='draft', draft=outbound.write_draft(mine, moved, request['subject'], request['body'], ref, 'request'))
        result['meaning'] += ' The letter now goes to ' + moved + '. ' + pages.letter_waits()
    elif kind == 'each_email':
        result['meaning'] += ' ' + tracker.after_each_email(state, request)
    elif kind == 'bounced' and extra:
        result['meaning'] = 'The extra letter about your other details did not reach them. They already said ' + SETTLED[request['state']] + ', so this stays closed.'
        records.log(request, 'Kept as ' + request['state'] + ': the extra letter came back.')
    elif kind in templates.ANSWERS and request['state'] in SETTLED:
        # They already said it is deleted, or that they hold nothing. A demand or "use our form" after that is most often
        # their autoreply again; reopening would answer it, then send the final notice and list them for a complaint
        # about a request they closed. It is logged and changes nothing.
        result['meaning'] = ('They already said ' + SETTLED[request['state']] + ', so this changes nothing and nothing is sent. '
                             'It is most likely their automatic reply again. If they really want more from you, answer them yourself.')
        records.log(request, 'Kept as ' + request['state'] + ': a later reply read as ' + kind + ' changes nothing.')
    elif last_link:
        records.drop_confirm(request)
        request.pop('before_verify', None)
        for old in ('named_form', 'warned', 'form_check'):  # these were about their first page
            request.pop(old, None)
        request.update(state='form', via='form', last_page=[last_link, at or clock.now()], body=templates.form_text(profile, request['law'], ref))
        records.log(request, 'They sent a link to one last page to fill in (on ' + urllib.parse.urlsplit(last_link).hostname + ').')
        result['form'] = last_link
        result['meaning'] = 'Your request is not finished: they sent a link to one last page to fill in. It is ' + pages.forms_place() + ' now. Such links often stop working within a day.'
    elif request.get('rounds') and kind in ('use_form', 'bounced'):
        if kind == 'use_form':
            result['meaning'] = 'Their form is already being filled in once for each of your email addresses, so this changes nothing.'
    elif kind == 'use_form' and request['state'] != 'form' and any(re.search(r'\bform submitted\b', line, re.I) for line in request['log']):
        # Their form already went in, so a second "use our form" reply changes nothing. Such a reply is often a new copy
        # of their autoreply, and a move back to the forms page asks for the form twice and restarts the clock.
        result['meaning'] = 'They point to their web form again, but it was already submitted, so nothing changes.'
    elif kind == 'use_form' and addresses.form_url(broker) or kind == 'bounced' and formcheck.known_form(state, request) and not formcheck.unusable_form(request):
        # You are right here, so filling their form beats arguing about it by email: the form they named, not just their home page.
        request.update(state='form', via='form', body=templates.form_text(profile, request['law'], ref))
        records.drop_confirm(request)
        request.pop('before_verify', None)
        # The email's HTML links too: the text they show may be shortened (".../webform/ab12-..."), the link under it is whole.
        if kind == 'use_form':
            formcheck.keep_form(state, request, text, links, person.for_broker(profile, broker))  # a link carrying your per-broker address is yours alone too
        result['form'] = formcheck.request_form(state, request)
        result['meaning'] += ' It is ' + pages.forms_place() + ' now' + pages.say(': run "forms".', '.')
        set_aside = formcheck.strangers_forms(text, broker) if kind == 'use_form' else []
        if set_aside:
            result['meaning'] += (' Their reply also links a Google Form (' + ', '.join(set_aside) + '). Anyone can make one and it is not the form their record names, '
                                  'so I left it out. If you know it is theirs, run "checkform ' + ref + ' ' + set_aside[0] + '" to see what it asks first.')
        elif request.get('named_form'):
            result['meaning'] += (' Their reply names a form on a site I do not know to be theirs: ' + request['named_form'] + '. I kept their own page as the form and show that one next to it. '
                                  'Look at where it goes before you fill it in.')
        named = request.get('named_form') or request.get('form_url')
        if told and named and named in been:
            said = formcheck.with_links(text, links_of(text, links))
            if tracker.after_wall(state, request, 'not_resident', said):
                again = tracker.second_wall(state, request, 'not_resident', said)
                result.update(meaning=again['meaning'], answer=again['answer'])
    elif kind == 'click_link' and portal_code(text)[0] and request['state'] not in SETTLED and (request['state'] != 'verify_email' or request.get('verify_access')):
        # You are opening their portal, and this is the code it asks for. Used or run out, the request goes back to where it was.
        code, lasts = portal_code(text)
        if request['state'] != 'verify_email':
            request['before_verify'] = request['state']
        request.update(state='verify_email', verify_link='', verify_code=[code, lasts], verify_opt_out=False, verify_access=True)
        records.log(request, 'They sent an access code for their portal' + (', good for ' + lasts if lasts else '') + '.')
        result['meaning'] = 'They sent the code you need to get into their portal: ' + code + (', good for ' + lasts if lasts else '') + '. It is under "Confirmations" in the dashboard.'
    elif kind == 'click_link' and reply_word(theirs)[0] and request['state'] not in SETTLED and not verify_link(broker, links_of(text, links))[0]:
        # They want a word sent back, not a click. You send it yourself, from the mailbox their mail came to.
        word, lasts = reply_word(theirs)
        if request['state'] != 'verify_email':
            request['before_verify'] = request['state']
        records.drop_confirm(request)
        request.update(state='verify_email', verify_reply=[word, lasts])
        records.log(request, 'They want you to reply ' + word + ' to their email' + (', within ' + lasts if lasts else '') + '.')
        result['meaning'] = 'They want you to confirm your request: reply to their email with the word ' + word + (', within ' + lasts if lasts else '') + ', from the mailbox it came to. Then press "I Replied" under "Confirmations" in the dashboard.'
    elif kind == 'click_link' and request['state'] not in SETTLED:
        # They want you to confirm your email first: the request waits on you. The link is kept only when it goes to
        # their own website (or the form service they use); you open it yourself from the dashboard.
        opt_out = finishes_opt_out(theirs)
        link, elsewhere = verify_link(broker, links_of(text, links), opt_out)
        link = link or confirm_here_link(broker, text)
        if last_step:
            link, elsewhere = formcheck.form_link(formcheck.with_links(text, links_of(text, links)), broker, person.for_broker(profile, broker), ref), ''
        if not link and request['state'] == 'verify_email' and request.get('verify_link'):  # a later mail with no usable link keeps the one you have
            link, elsewhere = request['verify_link'], ''
        had = request.get('verify_link') if request['state'] == 'verify_email' else ''
        subject, apart = subject_says(str(text).split('\n', 1)[0]), abs(at - (request.get('verify_at') or 0)) if at else clock.DAY
        more = request.get('verify_more', []) if had else []
        if link and had and link != had:  # two forms, or two things to confirm: each mail has its own link. The same mail sent again replaces the old one.
            more = [[old, said] for old, said in [[had, request.get('verify_about', '')]] + more if old != link and (apart <= SAME_MOMENT or apart < clock.DAY and said != subject)]
        code, lasts = verify_code(text)  # their mail as it came: a code can depend on small and capital letters
        if request['state'] != 'verify_email':  # what it goes back to once you confirm
            request['before_verify'] = request['state']
        request.pop('verify_access', None)
        request.pop('verify_reply', None)
        request.update(state='verify_email', verify_link=link, verify_code=[code, lasts] if code else [], verify_opt_out=opt_out, verify_at=at, verify_more=more, verify_about=subject if link and link != had else request.get('verify_about', subject))
        records.log(request, 'They want you to ' + ('finish your opt-out' if opt_out else 'fill in one last page' if last_step else 'confirm your email') + (' (with a code to type into their page)' if code else ' (link on ' + urllib.parse.urlsplit(link).hostname + ')' if link else ' (their link goes to ' + elsewhere + ', not their website: not kept)' if elsewhere else '') + '.')
        result['meaning'] = ('They want you to confirm your email before they act. ' + ('They sent a code, not a link: ' + code + (', good for ' + lasts if lasts else '') +
            '. Type it into the page where you filled in their form, then press "I confirmed it".' if code and not link else 'This tool never clicks links for you. ' + (
            'The link goes to their own website, or a service they use: open it from the dashboard ("Confirmations"), then press "I confirmed it".' if link else
            'Its link goes to ' + elsewhere + ', which is not their website, so it was not kept. Open the email yourself and check where it really goes before you click.' if elsewhere else
            'No link to their website was found in it. Open the email yourself, and click only a link that goes to their website.')))
        if last_step:
            result['meaning'] = 'Your request is not finished: they sent a link to one last page to fill in. Such links often stop working within a day. ' + (
                'Open it from the dashboard ("Confirmations"), then press "I confirmed it".' if link else 'Open the email yourself to find it, then press "I confirmed it" under "Confirmations" in the dashboard.')
        if opt_out:
            result['meaning'] += ' It finishes an opt-out, not a deletion.'
        result['verify_link'] = link
    elif kind == 'bounced':
        formcheck.after_bounce(state, request)
    elif kind == 'new_message':
        if request['state'] not in SETTLED:  # one that is settled stays so
            link, elsewhere = portal_link(broker, links_of(text, links))
            if request.get('verify_access'):  # you got in to their portal, or can ask for a new code
                records.leave_portal_code(request)
            request.pop('asks', None)
            if request.pop('log_in', None):  # this is a message of theirs, not the page to log in on
                request.pop('message_link', None)
            if request['state'] != 'message':
                request['before_message'] = request['state']
            if request['before_message'] == 'form':  # they answer it in their portal, so the form went in
                request['via'] = 'form'
            request.update(state='message', message_link=link or request.get('message_link', ''))
            records.log(request, 'They left a message in their portal' + (' (link on ' + urllib.parse.urlsplit(link).hostname + ')' if link else ' (its link goes to ' + elsewhere + ', which is not their website)' if elsewhere else '') + '.')
    elif kind == 'log_in':
        if request['state'] not in SETTLED and request['state'] not in ('message', 'refused'):
            if request.get('verify_access'):
                records.leave_portal_code(request)
            records.drop_confirm(request)
            request.pop('before_verify', None)
            before = 'sent' if request['state'] == 'verify_email' else request['state']
            home = addresses.web_address(re.split(r'[;,\s]', str(broker.get('website') or '').strip())[0])  # some list many sites, their own first
            request.update(state='message', before_message=before, log_in=True, log_in_as=to, message_link=home if home.startswith('https://') else '')
            records.log(request, 'They want you to log in to your account with them' + (' (' + to + ')' if to else '') + ' and ask there.')
    elif kind == 'suppressed':
        if request['state'] in SETTLED:
            pass
        elif laws.has_law(request) or deletion_to_come(state, request):
            request['state'] = 'acknowledged' if request['state'] == 'sent' else request['state']
            result['meaning'] += ' The request stays open until they say you are deleted.'
            records.log(request, 'They say they opted you out. The request stays open for the deletion.')
        else:
            tracker.refuses(state, ref, opted_out=True, unsaid=True)
            result['meaning'] += ' No law in your area makes them do more, so it ends here, as "Refused to Delete (Opt-out Only)".'
    elif kind == 'turned_away':
        if request['state'] not in SETTLED:
            tracker.refuses(state, ref, opted_out=opted_out(theirs))
    elif kind in ('done', 'no_record'):
        other = inbound.other_address(state, request, to, theirs) if request['state'] not in (*SETTLED, 'wont_delete') else None
        first = request['state'] not in (*SETTLED, 'wont_delete') or queued_partial  # a later one, or the answer to the extra letter, is never asked about
        request['state'] = request['state'] if extra and request['state'] == 'done' else kind  # deleted, then "nothing more held": still deleted
        result['answer'] = ask_about_the_rest(state, request, broker, kind, theirs) if first and not other and not request.get('rounds') else None
        if result['answer']:
            result['meaning'] += (' They looked by one email address only, so one letter asks them to search by your name and the addresses in your request.' if result['answer']['why'] == 'one_email' else
                                  ' They named only some of your addresses, so one letter asks about the rest.') + ' The request counts as closed either way.'
        for old in ('verify_link', 'verify_more', 'verify_about', 'verify_code', 'verify_opt_out', 'verify_access', 'verify_reply', 'before_verify', 'before_refusal', 'message_link', 'before_message', 'log_in', 'asks'):
            request.pop(old, None)
        if other:  # done for one address of yours, while another still waits for you
            request['state'] = 'sent'
            records.log(request, 'That was about ' + to + ' only. ' + other[2] + ' still needs you.')
            take_reply(state, ref, *other)
            result['meaning'] = 'They say it is finished for ' + to + ', but they still need something from you for ' + other[2] + ', so your request stays open. Look under "Messages to Read" or "Confirmations" in the dashboard.'
    elif kind == 'received':
        if request['state'] == 'verify_email' and (at and request.get('verify_at') and at <= request['verify_at'] + SAME_MOMENT or re.search(CONFIRM_TO_COME, theirs, re.I)):
            result['meaning'] = 'A receipt that came with their mail to confirm. You still have to confirm: it is under "Confirmations" in the dashboard.'
        elif agrees(request, theirs):
            stop_asking(request)
        elif request['state'] in ('sent', 'verify_email'):  # after "confirm your email", "received" says it went through
            request['state'] = 'acknowledged'
            records.drop_confirm(request)
            request.pop('before_verify', None)
    elif kind == 'wants_details' and you_can_send(state, request, theirs):
        asks = 'wants_' + '_'.join(you_can_send(state, request, theirs))
        if request['state'] == 'verify_email':
            records.drop_confirm(request)
            request.pop('before_verify', None)
        records.asks_you(request, asks)
        result['meaning'] += ' They ask for ' + records.ASKS[asks] + ', which you allow to be sent when a broker asks. Nothing was sent: it is under "Messages to Read" in the dashboard, to send or say no.'
    elif kind in records.ASKS:
        if request['state'] in ('sent', 'acknowledged', 'answered'):
            records.asks_you(request, kind)
    elif kind in templates.ANSWERS:
        if kind in request['answers'] or 'final_notice' in request['answers']:
            refused_twice(state, profile, broker, request, result)
        else:
            where = kind == 'wants_details' and re.search(ASKS_ADDRESS, theirs, re.I) and not re.search(ASKS_ELSE, theirs, re.I) and not person.used_in(profile, 'letters').get('street') and 'street' not in records.given(request)
            subject, body = templates.answer_letter(profile, broker, request['law'], request, kind, address=bool(where))
            request['answers'].append(kind)
            request['state'] = 'answered'
            draft = records.queue(state, profile, broker, ref, 'answer-' + kind, subject, body) if broker.get('email') else ''
            result['answer'] = {'to': broker.get('email', ''), 'subject': subject, 'body': body, 'draft': draft, 'kind': kind}
            records.log(request, 'Answer written (' + kind + ').')
    return result
