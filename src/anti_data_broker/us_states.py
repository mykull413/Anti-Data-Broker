"""The US states with a consumer privacy law of their own, besides California and New Jersey (written out in laws.py).

Each was read in the state's own statute (its legislature's site or the enacted bill) in December 2026. One table holds what
differs between them, and letter() writes the paragraph a letter quotes from it, so every state's letter says the same things
in the same order and cites only sections that were read.
"""

# The usual opt-out list. Iowa and Utah give less, Tennessee says "personal information".
_ALL = 'targeted advertising, the sale of personal data, and profiling in furtherance of decisions that produce legal or similarly significant effects concerning me'
_POLICY = 'If you believe the {} does not apply to you, tell me why, and treat this as a request under your own privacy policy.'

# place key: dict of
#   state, law (key), act (name and citation), consumer (the Act's word), delete, scope (what the deletion right covers),
#   optout, purposes, confirm, deadline, days, more (days of the one extension), decline, appeal (the Act gives one),
#   noauth (section saying an opt-out needs no authentication), auth (every request may be authenticated),
#   third (section on data obtained from someone else), applies, extra, starts, regulator, complain,
#   word (what the statute calls itself: Act, law or chapter).
STATES = {
    'colorado': dict(
        state='Colorado', law='co_cpa', act='the Colorado Privacy Act (C.R.S. 6-1-1301 et seq.)',
        delete='C.R.S. 6-1-1306(1)(d)', scope='personal data concerning me',
        optout='C.R.S. 6-1-1306(1)(a)(I)', confirm='C.R.S. 6-1-1306(1)(b)',
        deadline='C.R.S. 6-1-1306(2)(a)', decline='6-1-1306(2)(b)',
        applies='The Act applies to a controller that controls or processes the personal data of 100,000 Colorado consumers or more in a calendar year, or of 25,000 or more and derives revenue or a discount from selling personal data (6-1-1304(1)).',
        regulator='the Colorado Attorney General',
        complain='The Colorado Privacy Act is enforced by the Attorney General and the district attorneys (C.R.S. 6-1-1311); there is no private lawsuit under it. File a consumer complaint at https://coag.gov/file-complaint/ and attach your request and any reply.'),
    'connecticut': dict(
        state='Connecticut', law='ct_ctdpa', act='the Connecticut Data Privacy Act (Conn. Gen. Stat. 42-515 et seq.)',
        delete='Conn. Gen. Stat. 42-518(a)(3)', scope='personal data provided by, or obtained about, me',
        optout='42-518(a)(5)', confirm='42-518(a)(1)',
        deadline='42-518(c)(1)', decline='42-518(c)(2)', noauth='42-518(c)(4)', third='42-518(c)(5)',
        applies='From July 1, 2026 the Act applies to a person doing business in Connecticut that controls or processes the personal data of at least 35,000 consumers, controls or processes sensitive data, or offers personal data for sale (42-516).',
        regulator='the Connecticut Attorney General',
        complain='The Connecticut Data Privacy Act is enforced by the Attorney General; there is no private lawsuit under it. File a complaint at https://portal.ct.gov/ag/common/complaint-form-landing-page and attach your request and any reply.'),
    'delaware': dict(
        state='Delaware', law='de_dpdpa', act='the Delaware Personal Data Privacy Act (6 Del. C. 12D-101 et seq.)',
        delete='6 Del. C. 12D-104(a)(3)', scope='personal data provided by, or obtained about, me',
        optout='12D-104(a)(6)', confirm='12D-104(a)(1)',
        deadline='12D-104(c)(1)', decline='12D-104(c)(2)', noauth='12D-104(c)(4)', third='12D-104(c)(5)',
        applies='The Act applies to a person that controls or processes the personal data of at least 35,000 Delaware consumers, or of at least 10,000 and derives more than 20 percent of its gross revenue from selling personal data.',
        regulator='the Delaware Department of Justice',
        complain='The Delaware Personal Data Privacy Act is enforced by the Department of Justice; there is no private lawsuit under it. File a consumer complaint at https://attorneygeneral.delaware.gov/fraud/cpu/complaint/ and attach your request and any reply.'),
    'florida': dict(
        state='Florida', law='fl_fdbr', act='the Florida Digital Bill of Rights (Fla. Stat. 501.701 et seq.)',
        delete='Fla. Stat. 501.705(2)(c)', scope='personal data provided by or obtained about me',
        optout='501.705(2)(e)', confirm='',
        deadline='501.706(2)', more=15, decline='501.706(3)', auth=True, third='501.706(6)',
        applies='Its duties fall on a controller with global gross annual revenue of more than $1 billion that also meets one of the other tests in 501.702(9).',
        regulator='the Florida Department of Legal Affairs (the Attorney General)',
        complain='The Florida Digital Bill of Rights is enforced only by the Department of Legal Affairs, the Attorney General\'s office (Fla. Stat. 501.72); there is no private lawsuit under it. It covers only companies with more than $1 billion in revenue, so most data brokers are outside it. File a complaint at https://www.myfloridalegal.com/how-to-contact-us/file-a-complaint and attach your request and any reply.'),
    'indiana': dict(
        state='Indiana', law='in_icdpa', act='the Indiana Consumer Data Protection Act (IC 24-15)',
        delete='IC 24-15-3-1(b)(3)', scope='personal data provided by or obtained about me',
        optout='IC 24-15-3-1(b)(5)', confirm='IC 24-15-3-1(b)(1)',
        deadline='IC 24-15-3-1(c)(1)', decline='IC 24-15-3-1(c)(2)', auth=True, third='IC 24-15-3-1(c)(5)',
        applies='',
        regulator='the Indiana Attorney General',
        complain='The Indiana Consumer Data Protection Act is enforced by the Attorney General; there is no private lawsuit under it. A company that denies your appeal must tell you how to contact the Attorney General (IC 24-15-3-1(d)). File a data privacy complaint at https://www.in.gov/attorneygeneral/consumers/dataprivacy-complaints/ and attach your request and any reply.'),
    'iowa': dict(
        state='Iowa', law='ia_icdpa', act='the Iowa consumer data protection law (Iowa Code chapter 715D)', word='chapter',
        delete='Iowa Code 715D.3(1)(b)', scope='personal data I provided to you',
        optout='715D.3(1)(d)', purposes='the sale of personal data', confirm='715D.3(1)(a)',
        deadline='715D.3(2)(a)', days=90, decline='715D.3(2)(b)', auth=True,
        applies='The chapter applies to a person that controls or processes the personal data of at least 100,000 Iowa consumers in a year, or of at least 25,000 and derives over 50 percent of its gross revenue from selling personal data (715D.2(1)).',
        extra='The chapter\'s deletion right covers the data I gave you; nothing in it stops you deleting what you obtained about me from others, and I ask you to delete that too.',
        regulator='the Iowa Attorney General',
        complain='Iowa\'s chapter 715D is enforced only by the Attorney General (Iowa Code 715D.8); there is no private lawsuit under it. Its deletion right covers only data you gave the company, and its opt-out covers only the sale of your data. File a consumer complaint at https://www.iowaattorneygeneral.gov/for-consumers/file-a-consumer-complaint/ and attach your request and any reply.'),
    'kentucky': dict(
        state='Kentucky', law='ky_kcdpa', act='the Kentucky Consumer Data Protection Act (KRS 367.3611 to 367.3629)',
        delete='KRS 367.3615(2)(c)', scope='personal data provided by or obtained about me',
        optout='KRS 367.3615(2)(e)', confirm='KRS 367.3615(2)(a)',
        deadline='KRS 367.3615(3)(a)', decline='KRS 367.3615(3)(b)', auth=True, third='KRS 367.3615(3)(e)',
        applies='The Act applies to a person that controls or processes the personal data of at least 100,000 Kentucky consumers in a year, or of at least 25,000 and derives over 50 percent of its gross revenue from selling personal data (KRS 367.3613(1)).',
        regulator='the Kentucky Attorney General',
        complain='The Kentucky Consumer Data Protection Act is enforced only by the Attorney General (KRS 367.3627); there is no private lawsuit under it. A company that denies your appeal must tell you how to complain to the Attorney General (KRS 367.3615(4)). Consumer complaints start at https://www.ag.ky.gov/Resources/Consumer-Resources/Pages/default.aspx ; attach your request and any reply.'),
    'louisiana': dict(
        state='Louisiana', law='la_ldpa', act='Louisiana\'s consumer data privacy law (La. R.S. 51:1780.1 et seq.)', word='law',
        delete='La. R.S. 51:1780.3(A)(2)(c)', scope='personal data provided by or obtained about me',
        optout='51:1780.3(A)(2)(e)', confirm='51:1780.3(A)(2)(a)',
        deadline='51:1780.3(B)(2)', decline='51:1780.3(B)(3)', auth=True, third='51:1780.3(B)(6)',
        applies='The law applies to a person with more than $25 million in annual revenue, or that controls or processes the personal data of at least 75,000 consumers, households or devices, or that derives at least 50 percent of its revenue from selling personal data (51:1780.2(A)).',
        starts='The law takes effect on January 1, 2027; if this reaches you before then, treat it as a request under your own privacy policy and act on it now.',
        regulator='the Louisiana Attorney General',
        complain='Louisiana\'s consumer data privacy law is enforced by the Attorney General (La. R.S. 51:1780.5(A)), and takes effect on January 1, 2027. A company that denies your appeal must give you a way to complain to the Attorney General (51:1780.3(C)(4)). Consumer complaints go to https://www.ag.louisiana.gov/ConsumerProtection ; attach your request and any reply.'),
    'maryland': dict(
        state='Maryland', law='md_modpa', act='the Maryland Online Data Privacy Act (Md. Code, Com. Law 14-4701 et seq.)',
        delete='Com. Law 14-4705(b)(4)', scope='personal data provided by, or obtained about, me',
        optout='14-4705(b)(7)', confirm='14-4705(b)(1)',
        deadline='14-4705(e)(2)', decline='14-4705(e)(3)', noauth='14-4705(e)(6)', third='14-4705(e)(7)',
        applies='The Act applies to a person that controls or processes the personal data of at least 35,000 Maryland consumers, or of at least 10,000 and derives more than 20 percent of its gross revenue from selling personal data (14-4702).',
        regulator='the Consumer Protection Division of the Maryland Attorney General',
        complain='The Maryland Online Data Privacy Act is enforced through the Consumer Protection Act by the Attorney General\'s Consumer Protection Division. A company that denies your appeal must tell you how to complain to the Division (Com. Law 14-4705(f)). Consumer complaints start at https://oag.maryland.gov ; attach your request and any reply.'),
    'minnesota': dict(
        state='Minnesota', law='mn_mcdpa', act='the Minnesota Consumer Data Privacy Act (Minn. Stat. 325M.10 to 325M.21)',
        delete='Minn. Stat. 325M.14, subd. 1(d)', scope='personal data concerning me',
        optout='325M.14, subd. 1(f)', confirm='325M.14, subd. 1(b)',
        deadline='325M.14, subd. 4(e)', decline='325M.14, subd. 4(f)', noauth='325M.14, subd. 4(h)', third='325M.14, subd. 4(k)',
        applies='The Act applies to a controller that controls or processes the personal data of at least 100,000 Minnesota consumers in a year, or of at least 25,000 and derives over 25 percent of its gross revenue from selling personal data (325M.12).',
        extra='Under 325M.14, subd. 1(h) I also ask for the list of the specific third parties to which you disclosed my personal data.',
        regulator='the Minnesota Attorney General',
        complain='The Minnesota Consumer Data Privacy Act is enforced only by the Attorney General (Minn. Stat. 325M.20); there is no private lawsuit under it. A company that denies your appeal must tell you how to complain to the Attorney General (325M.14, subd. 5). File a complaint at https://www.ag.state.mn.us/Office/Complaint.asp and attach your request and any reply.'),
    'montana': dict(
        state='Montana', law='mt_mcdpa', act='the Montana Consumer Data Privacy Act (MCA 30-14-2801 et seq.)',
        delete='MCA 30-14-2808(1)(c)', scope='personal data about me',
        optout='30-14-2808(1)(e)', confirm='30-14-2808(1)(a)',
        deadline='30-14-2808(4)(a)', decline='30-14-2808(4)(b)', noauth='30-14-2808(4)(d)', third='30-14-2808(4)(e)',
        applies='The Act applies to a person that controls or processes the personal data of at least 25,000 Montana consumers, or of at least 15,000 and derives more than 25 percent of its gross revenue from selling personal data (30-14-2803).',
        regulator='the Montana Attorney General',
        complain='The Montana Consumer Data Privacy Act is enforced only by the Attorney General (MCA 30-14-2817); there is no private lawsuit under it. File a complaint with the Office of Consumer Protection at https://dojmt.gov/office-of-consumer-protection/consumer-complaints/ and attach your request and any reply.'),
    'nebraska': dict(
        state='Nebraska', law='ne_ndpa', act='the Nebraska Data Privacy Act (Neb. Rev. Stat. 87-1101 et seq.)',
        delete='Neb. Rev. Stat. 87-1107(2)(c)', scope='personal data provided by or obtained about me',
        optout='87-1107(2)(e)', confirm='87-1107(2)(a)',
        deadline='87-1108(2)', decline='87-1108(3)', auth=True, third='87-1108(6)',
        applies='The Act applies to a person that does business in Nebraska, processes or sells personal data, and is not a small business as the U.S. Small Business Administration defines one (87-1103).',
        regulator='the Nebraska Attorney General',
        complain='The Nebraska Data Privacy Act is enforced only by the Attorney General (Neb. Rev. Stat. 87-1119); there is no private lawsuit under it. Consumer complaints go through https://protectthegoodlife.nebraska.gov ; attach your request and any reply.'),
    'new_hampshire': dict(
        state='New Hampshire', law='nh_nhcpa', act='New Hampshire\'s consumer data privacy law (RSA 507-H)', word='law',
        delete='RSA 507-H:4, I(c)', scope='personal data provided by, or obtained about, me',
        optout='RSA 507-H:4, I(e)', confirm='RSA 507-H:4, I(a)',
        deadline='RSA 507-H:4, III(a)', decline='RSA 507-H:4, III(b)', noauth='RSA 507-H:4, III(d)', third='RSA 507-H:4, III(e)',
        applies='The law applies to a person that controls or processes the personal data of at least 35,000 New Hampshire consumers, or of at least 10,000 and derives more than 25 percent of its gross revenue from selling personal data (RSA 507-H:2).',
        regulator='the New Hampshire Attorney General',
        complain='New Hampshire\'s consumer data privacy law is enforced by the Attorney General; there is no private lawsuit under it. File a consumer complaint at https://www.doj.nh.gov/bureaus/consumer-protection-antitrust/consumer-complaints and attach your request and any reply.'),
    'oklahoma': dict(
        state='Oklahoma', law='ok_ocdpa', act='Oklahoma\'s consumer data privacy law (75A O.S. 300 et seq.)', word='law',
        delete='75A O.S. 301(B)(3)', scope='personal data provided by or obtained about me',
        optout='301(B)(5)', confirm='301(B)(1)',
        deadline='302(B)', decline='302(C)', auth=True, third='302(F)',
        applies='The law applies to a person that controls or processes the personal data of at least 100,000 Oklahoma consumers in a year, or of at least 25,000 and derives over 50 percent of its gross revenue from selling personal data (314(A)).',
        starts='The law takes effect on January 1, 2027; if this reaches you before then, treat it as a request under your own privacy policy and act on it now.',
        regulator='the Oklahoma Attorney General',
        complain='Oklahoma\'s consumer data privacy law is enforced only by the Attorney General (75A O.S. 311(A)), and takes effect on January 1, 2027; there is no private lawsuit under it. A company that denies your appeal must give you the Attorney General\'s online complaint route (303(B)). File a consumer complaint at https://oklahoma.gov/oag/complaints-tiplines/complaints/consumer.html and attach your request and any reply.'),
    'oregon': dict(
        state='Oregon', law='or_ocpa', act='the Oregon Consumer Privacy Act (ORS 646A.570 et seq.)',
        delete='ORS 646A.574(1)(c)', scope='personal data about me, including data I provided, data you obtained from another source, and derived data',
        optout='646A.574(1)(d)', confirm='646A.574(1)(a)(A)',
        deadline='646A.576(5)(a)', decline='646A.576(5)(b)', noauth='646A.576(5)(e)', third='646A.576(7)',
        applies='The Act applies to a person that controls or processes the personal data of at least 100,000 Oregon consumers in a year, or of at least 25,000 and derives 25 percent or more of its gross revenue from selling personal data (646A.572(1)(a)).',
        extra='Under 646A.574(1)(a)(B) I also ask for a list of the specific third parties to which you disclosed my personal data.',
        regulator='the Oregon Department of Justice',
        complain='The Oregon Consumer Privacy Act is enforced only by the Attorney General (ORS 646A.589); there is no private lawsuit under it. File a consumer complaint through https://www.doj.state.or.us/consumer-protection/ and attach your request and any reply.'),
    'rhode_island': dict(
        state='Rhode Island', law='ri_dtppa', act='the Rhode Island Data Transparency and Privacy Protection Act (R.I. Gen. Laws 6-48.1)', consumer='customer',
        delete='R.I. Gen. Laws 6-48.1-5(e)(2)', scope='personal data provided by, or obtained about, me',
        optout='6-48.1-5(e)(4)', confirm='6-48.1-5(e)(1)',
        deadline='6-48.1-6(b)(1)', decline='6-48.1-6(b)(2)', noauth='6-48.1-6(b)(4)', third='6-48.1-6(b)(5)',
        applies='The Act applies to a for-profit business that controls or processes the personal data of at least 35,000 Rhode Island customers, or of at least 10,000 and derives more than 20 percent of its gross revenue from selling personal data.',
        regulator='the Rhode Island Attorney General',
        complain='The Rhode Island Data Transparency and Privacy Protection Act is enforced by the Attorney General (R.I. Gen. Laws 6-48.1-8). A company that denies your appeal must tell you how to complain to the Attorney General (6-48.1-6(b)(6)). File a consumer complaint at https://riag.ri.gov/forms/consumer-complaint and attach your request and any reply.'),
    'tennessee': dict(
        state='Tennessee', law='tn_tipa', act='the Tennessee Information Protection Act (Tenn. Code 47-18-3201 et seq.)', data='personal information',
        delete='Tenn. Code 47-18-3203(a)(2)(C)', scope='personal information provided by or obtained about me',
        optout='47-18-3203(a)(2)(E)', purposes='the sale of personal information, targeted advertising, and profiling in furtherance of decisions that produce legal or similarly significant effects concerning me',
        confirm='47-18-3203(a)(2)(A)',
        deadline='47-18-3203(b)(1)', decline='47-18-3203(b)(2)', auth=True, third='47-18-3203(a)(2)(C)',
        applies='The Act applies to a person with more than $25 million in revenue that controls or processes the personal information of at least 175,000 Tennessee consumers in a year, or of at least 25,000 and derives more than 50 percent of its gross revenue from selling personal information (47-18-3202).',
        regulator='the Tennessee Attorney General',
        complain='The Tennessee Information Protection Act is enforced only by the Attorney General; there is no private lawsuit under it. A company that denies your appeal must tell you how to complain to the Attorney General (Tenn. Code 47-18-3203(c)). Find the consumer complaint form on https://www.tn.gov/attorneygeneral and attach your request and any reply.'),
    'texas': dict(
        state='Texas', law='tx_tdpsa', act='the Texas Data Privacy and Security Act (Tex. Bus. & Com. Code ch. 541)',
        delete='Tex. Bus. & Com. Code 541.051(b)(3)', scope='personal data provided by or obtained about me',
        optout='541.051(b)(5)', confirm='541.051(b)(1)',
        deadline='541.052(b)', decline='541.052(c)', auth=True, third='541.052(f)',
        applies='The Act applies to a person that does business in Texas, processes or sells personal data, and is not a small business as the U.S. Small Business Administration defines one (541.002(a)).',
        regulator='the Texas Attorney General',
        complain='The Texas Data Privacy and Security Act is enforced only by the Attorney General (Tex. Bus. & Com. Code 541.151), who must keep an online complaint route for it (541.152); a company that denies your appeal must give it to you (541.053(d)). Start at https://www.texasattorneygeneral.gov/consumer-protection/file-consumer-complaint/consumer-privacy-rights and attach your request and any reply.'),
    'utah': dict(
        state='Utah', law='ut_ucpa', act='the Utah Consumer Privacy Act (Utah Code 13-61-101 et seq.)',
        delete='Utah Code 13-61-201(2)', scope='personal data I provided to you',
        optout='13-61-201(5)', purposes='targeted advertising and the sale of personal data', confirm='13-61-201(1)',
        deadline='13-61-203(2)(a)', decline='13-61-203(3)', appeal=False, auth=True,
        applies='The Act applies to a controller with annual revenue of $25 million or more that controls or processes the personal data of at least 100,000 Utah consumers in a year, or of at least 25,000 and derives over 50 percent of its gross revenue from selling personal data (13-61-102).',
        extra='The Act\'s deletion right covers the data I gave you; nothing in it stops you deleting what you obtained about me from others, and I ask you to delete that too.',
        regulator='the Utah Division of Consumer Protection',
        complain='Complaints under the Utah Consumer Privacy Act go to the Division of Consumer Protection, and the Attorney General enforces it; there is no private lawsuit under it. Its deletion right covers only data you gave the company. File at https://commerce.utah.gov/dcp/complaint/ and attach your request and any reply.'),
    'virginia': dict(
        state='Virginia', law='va_vcdpa', act='the Virginia Consumer Data Protection Act (Va. Code 59.1-575 et seq.)',
        delete='Va. Code 59.1-577(A)(3)', scope='personal data provided by or obtained about me',
        optout='59.1-577(A)(5)', confirm='59.1-577(A)(1)',
        deadline='59.1-577(B)(1)', decline='59.1-577(B)(2)', auth=True, third='59.1-577(B)(5)',
        applies='The Act applies to a person that controls or processes the personal data of at least 100,000 Virginia consumers in a year, or of at least 25,000 and derives over 50 percent of its gross revenue from selling personal data (59.1-576(A)).',
        regulator='the Virginia Attorney General',
        complain='The Virginia Consumer Data Protection Act is enforced only by the Attorney General (Va. Code 59.1-584(A)); there is no private lawsuit under it. A company that denies your appeal must tell you how to complain to the Attorney General (59.1-577(C)). File a complaint at https://www.oag.state.va.us/consumer-protection/index.php/file-a-complaint and attach your request and any reply.'),
}


def letter(s):
    """The paragraph a letter quotes, from one row of STATES."""
    days, more, data, word = s.get('days', 45), s.get('more', 45), s.get('data', 'personal data'), s.get('word', 'Act')
    out = ['I am a resident of ' + s['state'] + ' and a "' + s.get('consumer', 'consumer') + '" under ' + s['act'] + '.',
           'Under ' + s['delete'] + ' I request that you delete ' + s['scope'] + '.',
           'Under ' + s['optout'] + ' I opt out of the processing of my ' + data + ' for the purposes of ' + s.get('purposes', _ALL) + '.']
    if s['confirm']:
        out.append('Under ' + s['confirm'] + ' I also ask you to confirm whether you process my ' + data + '.')
    if s.get('extra'):
        out.append(s['extra'])
    out.append('Section ' + s['deadline'] + ' requires you to respond within ' + str(days) + ' days of receiving this request; you may extend that once, by ' + str(more)
               + ' days, only if you tell me why within the first ' + str(days) + '. Please answer this first request free of charge.')
    out.append('If you decline to act on any part of it, ' + s['decline'] + ' requires you to tell me why' + (' and how to appeal.' if s.get('appeal', True) else '.'))
    if s.get('noauth'):
        out.append('Under ' + s['noauth'] + ' a controller is not required to authenticate an opt-out request, so whatever else you decide, stop selling my '
                   + data + ' and processing it for targeted advertising and profiling now.')
    if s.get('auth'):
        out.append('If you cannot authenticate this request with commercially reasonable efforts, tell me exactly what further information you need, and act on the opt-out meanwhile.')
    if s.get('third'):
        out.append('A controller that obtained my ' + data + ' from a source other than me complies with this deletion request, under ' + s['third']
                   + ', by keeping only a record of the request and the minimum data needed to keep my ' + data
                   + ' deleted, and using it for nothing else, or by opting me out of all processing of that data the ' + word + ' does not exempt.')
    if s.get('starts'):
        out.append(s['starts'])
    out.append((s['applies'] + ' ' if s['applies'] else '') + _POLICY.format(word))
    return ' '.join(out)


def deletion_name(s):
    return s['state'] + ' privacy law deletion and opt-out request (' + s['delete'] + ')'


# For guess_place: each state by name and postal abbreviation.
NAMES = {key: (s['state'].lower(),) for key, s in STATES.items()}
ABBREVIATIONS = {'colorado': 'co', 'connecticut': 'ct', 'delaware': 'de', 'florida': 'fl', 'indiana': 'in', 'iowa': 'ia', 'kentucky': 'ky', 'louisiana': 'la',
                 'maryland': 'md', 'minnesota': 'mn', 'montana': 'mt', 'nebraska': 'ne', 'new_hampshire': 'nh', 'oklahoma': 'ok', 'oregon': 'or',
                 'rhode_island': 'ri', 'tennessee': 'tn', 'texas': 'tx', 'utah': 'ut', 'virginia': 'va'}
