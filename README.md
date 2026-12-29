# Anti Data Broker

**Tell data brokers to delete everything they hold about you, and keep after them until they do.**

Data brokers collect your name, addresses, emails, phone number, relatives and habits, and sell them to anyone who pays. Most US states, and many countries, give you the right to make them delete it. Few people use that right, because it means writing to hundreds of companies and chasing every one.

Anti Data Broker does that for you on your Windows PC. It writes each broker a deletion letter that quotes your law, sends it from your own email, reads their replies, answers their excuses, and reminds them when they are late. You check in on a dashboard.

**[Try the live demo](https://mykull413.github.io/Anti-Data-Broker-DEMO/)** in your browser. The person, brokers and emails in it are made up, and nothing is sent.

**[Download the latest version](https://github.com/mykull413/Anti-Data-Broker/releases/latest)** (`AntiDataBroker.zip`)

## What you need

- Windows 10 or 11. Nothing else to install: the Python that runs it comes inside the folder. It also runs on Linux, with its own guided setup and the same dashboard, as an experiment: see the [Linux guide](linux/README.md).
- An email address to send the letters from. A new free Gmail account made just for this is best, so broker replies stay out of your own inbox. Any other address can be used too, whatever its provider. For each address you choose **App Password** (the default for Gmail; Setup shows you how to make one) or **Mozilla Thunderbird Add-on** (the default for every other address), which uses the free [Thunderbird](https://www.thunderbird.net) mail app. Gmail is the only provider known to work with app passwords so far, but you can try one for any address.
- Chrome, Edge or Opera, for the forms some brokers insist on.

## Get started

1. Download **AntiDataBroker.zip**, right-click it and choose **Extract All**.
2. Move the **AntiDataBroker** folder where you want it installed, such as Documents, Desktop or User. Not in Program Files, Downloads and preferably not a OneDrive folder.
3. Double-click **Setup.cmd**. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.

Setup asks for your name, your email addresses and where you live, asks how to reach each address (App Password or Mozilla Thunderbird Add-on), schedules a daily run, and puts an **Anti Data Broker** shortcut on your desktop. That is all: from then on it works by itself.

## What it does every day

The daily run, in the background with no window:

- refreshes the broker list from the official registries
- writes and sends the next batch of letters (up to 40 each run unless you change it)
- reads the replies, works out what each one means, and answers the ones that need it
- sends reminders, then a final notice, to brokers past their legal deadline

It runs once a day at 9:00 AM to begin with. In the dashboard, under **Your info and Settings**, you can turn it off, change the time, or have it run up to 6 times a day.

## The dashboard

The desktop shortcut opens it in your browser. It runs only on your PC and no website can reach it.

- **Every request** with where it stands, its dates, its full history, and a View button for every letter and reply.
- **Totals at the top.** Click one, such as Waiting on you or Past their deadline, to see just those.
- **Tools** to run the daily task now, write and send letters, check your inboxes, and see a plain-language **Status** report.
- **Your info and Settings**: change your details, email addresses and settings, with a tick box for each detail: what goes in letters, and what goes in forms.
- **User log**: your last 10 actions, or all 30 it keeps, with **Undo**.

## Brokers that only take forms

Some brokers accept requests only through a form on their website. The **Form Submission Tool** takes you through them one at a time, in your own browser. The **browser button** fills in your details for you, and you do any robot check and press their submit button yourself. If a form is broken, demands ID, or is not for your state, one click sends the request by email instead.

## How it reads replies

- **Your sending mailbox** is read every day. It is only read: nothing is moved, deleted or marked as read.
- **Your other addresses**, the ones brokers already know you by, can be read too, so replies and "confirm your email" messages sent there are not missed.
- **Thunderbird** handles every address you set to **Mozilla Thunderbird Add-on**. A small Anti Data Broker add-on reads those inboxes for the tool and, once you allow it, can send your letters from the sending address. It needs Thunderbird 153 or later, and [one setting for the Junk folder](windows/README.md#addresses-through-thunderbird).

| They say | The tool does |
|---|---|
| "Your data has been deleted" | Marks it finished: they say deleted |
| "We found no records" | Marks it finished |
| "Deleted" or "nothing found", but for only some of your addresses | Marks it finished, and asks once about the rest |
| "We received your request" | Keeps the clock running |
| "Please send your ID" | Writes a refusal, and asks them to verify you from what they already hold |
| "Use our form" | Puts it in the Form Submission Tool |
| "Send a separate request for each email address" | Puts their form back in the Form Submission Tool once for each of your addresses, and closes the request when each has an answer |
| "You have a new message in our portal" | Puts it in the Message Tool. You open their portal, read it, and press what it said |
| "Click this link to confirm" | Puts it in the Email Confirmation Tool, which shows you where the link goes. You open it; the program never clicks links |
| "We cannot process this" | Writes one answer, then a final notice |

## What it will never do

- Give a broker any detail you did not tick, beyond your name and the address it writes from. It never sends your ID.
- Click a link in a broker's email.
- Get past a CAPTCHA for you.
- Move, delete or change anything in your mailboxes.
- Tell you that you are deleted when all it knows is that a letter was sent. It reports "they say deleted".

## Your data stays on your PC

Everything it saves (your details, letters, replies, logs) is in the `data` folder inside the AntiDataBroker folder. Passwords are encrypted with Windows, so only your Windows account on that PC can read them. The people who make this never receive any of it. The program connects to your own mailboxes, California's broker registry, brokers' own websites (to read a privacy page or form), and GitHub (for new versions and broker lists). The [policy](policy.md#7-what-leaves-your-pc) lists every connection and what each one is sent, and [what the browser button and the Thunderbird add-on can see](policy.md#6-what-each-part-can-see).

Each copy of the Anti Data Broker folder is for one user. To have multiple users on the same PC, extract a second copy of the Anti Data Broker folder, rename the folder if you need/want to and run its Setup.

The program is not portable! Do not move the Anti Data Broker folder after you run Setup.cmd, it will break things. So move the folder to where you want it installed before running Setup.cmd.

## Where it works

The letter quotes the law of the place you live. You pick it once, in Setup.

| You live in | The letter quotes | Who takes complaints |
|---|---|---|
| California | California Consumer Privacy Act (CCPA/CPRA) | California Privacy Protection Agency or Attorney General |
| Colorado | Colorado Privacy Act (CPA) | Colorado Attorney General |
| Connecticut | Connecticut Data Privacy Act (CTDPA) | Connecticut Attorney General |
| Delaware | Delaware Personal Data Privacy Act (DPDPA) | Delaware Department of Justice |
| Florida | Florida Digital Bill of Rights (FDBR) * | Florida Attorney General |
| Indiana | Indiana Consumer Data Protection Act (ICDPA) | Indiana Attorney General |
| Iowa | Iowa Code chapter 715D (ICDPA) * | Iowa Attorney General |
| Kentucky | Kentucky Consumer Data Protection Act (KCDPA) | Kentucky Attorney General |
| Louisiana | La. R.S. 51:1780.1 (LDPA) * | Louisiana Attorney General |
| Maryland | Maryland Online Data Privacy Act (MODPA) | Maryland Attorney General |
| Minnesota | Minnesota Consumer Data Privacy Act (MCDPA) | Minnesota Attorney General |
| Montana | Montana Consumer Data Privacy Act (MCDPA) | Montana Attorney General |
| Nebraska | Nebraska Data Privacy Act (NDPA) | Nebraska Attorney General |
| New Hampshire | RSA 507-H (NHCPA) | New Hampshire Attorney General |
| New Jersey | New Jersey Data Privacy Act (NJDPA) | New Jersey Division of Consumer Affairs |
| Oklahoma | 75A O.S. 300 (OCDPA) * | Oklahoma Attorney General |
| Oregon | Oregon Consumer Privacy Act (OCPA) | Oregon Department of Justice |
| Rhode Island | Data Transparency and Privacy Protection Act (DTPPA) | Rhode Island Attorney General |
| Tennessee | Tennessee Information Protection Act (TIPA) * | Tennessee Attorney General |
| Texas | Texas Data Privacy and Security Act (TDPSA) | Texas Attorney General |
| Utah | Utah Consumer Privacy Act (UCPA) * | Utah Division of Consumer Protection |
| Virginia | Virginia Consumer Data Protection Act (VCDPA) | Virginia Attorney General |
| Another US state | No state privacy law: the broker's own privacy policy, asking for deletion and opt-outs | Your state attorney general |
| Canada, outside Quebec | PIPEDA | Office of the Privacy Commissioner of Canada |
| Quebec | Law 25 | Commission d'accès à l'information |
| European Union, Norway, Iceland or Liechtenstein | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| United Kingdom | UK GDPR, Articles 17, 19 and 21 | Information Commission's Office (ICO) |
| Brazil | LGPD, Article 18 | ANPD |
| Australia | Privacy Act 1988, Australian Privacy Principles 7 and 11 | Office of the Australian Information Commissioner |
| Switzerland | Federal Act on Data Protection, Articles 25, 30 and 32 | Federal Data Protection and Information Commissioner |
| Mexico | LFPDPPP, Articles 7 and 24 | Secretaría Anticorrupción y Buen Gobierno |
| South Africa | POPIA, sections 11 and 24 | Information Regulator |
| Japan | Act on the Protection of Personal Information, Articles 27 and 35 | Personal Information Protection Commission |
| Chile | Law 19.628, Articles 3, 4 and 12 | A civil court (Chile's data protection agency starts in October 2027) |
| Argentina | Law 25,326, Articles 16 and 27 | Agencia de Acceso a la Información Pública |
| Colombia | Law 1581 of 2012, Articles 8 and 15 | Superintendencia de Industria y Comercio |
| Ecuador | Organic Law on Personal Data Protection, Articles 15 and 16 | Superintendencia de Protección de Datos Personales |
| Peru | Law 29733 and its Regulation, Article 26.5 | Autoridad Nacional de Protección de Datos Personales |
| Uruguay | Law 18,331, Articles 15 and 21 | Unidad Reguladora y de Control de Datos Personales |
| Israel | Protection of Privacy Law, sections 13 and 17F | Privacy Protection Authority |
| New Zealand | Privacy Act 2020, information privacy principles 3A, 6, 9, 10 and 11 | Office of the Privacy Commissioner |
| Philippines | Data Privacy Act of 2012, section 16(e), and its Rules, section 34(b) | National Privacy Commission |
| Singapore | Personal Data Protection Act 2012, sections 16 and 25 | Personal Data Protection Commission |
| South Korea | Personal Information Protection Act, Articles 35 to 37 | Korea Internet & Security Agency (KISA) |
| Anywhere else | The broker's own privacy policy | No route configured in this tool |

Each US state letter cites the sections of that state's own law: delete, opt out of sale, targeted advertising and profiling, confirm, the deadline, and the company's duty to explain a refusal. The laws are not all equal, so the letters say only what each one gives. Laws marked * have a catch. These are limits of the laws, not of this program: whichever state you live in, it asks every broker it can to delete your data.

- **Florida law** covers only companies with more than $1 billion in yearly revenue, so most brokers are outside it. The program still asks them all to delete your data, and to follow their own privacy policy.
- **Iowa law** gives brokers 90 days, not 45, and covers only data you gave them yourself, and its opt-out covers only the sale of your data. **Utah law** also covers only data you gave them, and has no appeal. Both letters also ask them to delete any other data they hold about you.
- The **Louisiana** and **Oklahoma** laws take effect on January 1, 2027.
- **Tennessee law** covers only companies with more than $25 million in yearly revenue. The program still asks them all here too.

Not every law reaches every company: most apply only above a number of residents' records or a share of revenue from selling data. Every letter also asks the company to follow its own privacy policy. Alabama and Vermont have passed privacy laws that start later (2027 and 2028); until a letter for them is added, people there get the "Another US state" letter. If you set up the tool before this change, run Setup again so your letters quote your state's law.

The broker list comes from US registries, because the US is where brokers are made to register. Laws elsewhere still reach many of them when they handle data about people who live there.

## The broker list

About 900 companies (over 1,600 entries, since many companies register in more than one state), from the official data broker registries of [California](https://cppa.ca.gov/data_broker_registry/), [Oregon](https://dfr.oregon.gov/business/licensing/data-broker-registry) and [Texas](https://texas-sos.appianportalsgov.com/data-broker-registry), plus reviewed reports of brokers on no registry. A company registered in more than one place is written to once. You can add any broker yourself from the dashboard.

To write only to the brokers on a registry, tick **Write to registered brokers only** in the dashboard, under Your info and Settings. It is off by default, because the reported brokers include many people-search sites. If you live outside the US, leave it off: the registries list the brokers that signed up with US states, not the ones where you live.

The lists are in [src/anti_data_broker/data](src/anti_data_broker/data): `brokers.json` (the registries), `more_brokers.json` (reported brokers and corrections, such as dead addresses), `our_brokers.json` (the same, for the ones this project adds itself) and `platforms.json` (companies that are not data brokers, see below). Each daily run checks them here and downloads any that changed, so a fix reaches everyone the next day without a new release. Every list is checked against the checksum in `index.json` before it is used, and the copy that came with the program is kept if anything is wrong.

To change a list, edit it, run `py anti_data_broker.py index-lists` to update `index.json`, and push both. To add a list of reported brokers or other companies, put the file beside the others, add it to `index.json` with its kind (`reported` or `platforms`), and run the same command.

`more_brokers.json` follows the list kept by the [original project](https://github.com/gary23w/f-ck_data_brokers). Once a week, the **Broker lists** job on GitHub compares the two. Changes that can only stop a letter go in by themselves: companies taken off, addresses that no longer work, and companies left out. New brokers and changed addresses wait in a pull request until someone here approves them. So put your own brokers and corrections in `our_brokers.json`, which the job never changes and which wins over the other list. To keep out a company from their list, add it there under `not_taken`, as `"Company name": "why"`.

### Companies that are not data brokers

`platforms.json` lists social media, shops, big tech, and phone companies in the US and Canada. They may hold your data, but they are not data brokers, so nothing is ever written to them. The dashboard shows links to their own pages under **Non-Data Brokers**: privacy policy, privacy requests, opting out, downloading your data and deleting your account.

To add or correct one, edit `platforms.json`, run `py anti_data_broker.py index-lists`, and push both files. It reaches everyone with the next daily run, like the broker lists. An entry looks like this; leave out any link the company does not publish:

```json
{
 "name": "Example",
 "website": "https://www.example.com",
 "policy_url": "https://www.example.com/privacy",
 "rights_url": "https://www.example.com/privacy/request",
 "opt_out_url": "https://www.example.com/privacy/opt-out",
 "export_url": "https://www.example.com/account/download",
 "delete_url": "https://www.example.com/account/delete",
 "evidence": "https://www.example.com/privacy",
 "checked": "2026-12-18"
}
```

`evidence` is the company's own page where you read it, and `checked` is the day you did.

**In California?** Also use the state's free [DROP](https://privacy.ca.gov/drop/) service: one request there reaches every broker registered in California.

## Updates

New versions are published here as [releases](https://github.com/mykull413/Anti-Data-Broker/releases). In the dashboard, **Check for updates** gets the newest lists and installs a newer version of the program if there is one, and **Auto update: On** lets the daily run do it by itself. Every download is checked against its published checksum first, and only the program is replaced: your `data` folder is never touched. The Thunderbird add-on and the browser button update themselves.

## Uninstall

Double-click **Uninstall.cmd** in the AntiDataBroker folder. It asks first, then removes the daily task, the desktop shortcut and the saved passwords, and offers to delete your data. Then delete the folder.

## The full guide

Everything in detail, from Setup's questions to fixing a mistake, is in the [Windows guide](windows/README.md). The same guide comes in the download as **README.txt**.

## Credits and license

Anti Data Broker is built on the open-source project [f*ck data brokers](https://databrokers.dev/) ([source](https://github.com/gary23w/f-ck_data_brokers)) and its contributors. MIT license: see [LICENSE](LICENSE).

It is not legal advice. A letter is a request made under your law; whether a broker really deletes you is something only the broker knows. See the [use and privacy policy](policy.md) for what it does with your information and who is responsible for what.
