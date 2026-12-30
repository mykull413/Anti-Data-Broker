# Anti Data Broker

**Tell data brokers to delete everything they hold about you, and keep after them until they answer.**

[![Latest release](https://img.shields.io/github/v/release/mykull413/Anti-Data-Broker?label=latest)](https://github.com/mykull413/Anti-Data-Broker/releases/latest) [![Tests](https://github.com/mykull413/Anti-Data-Broker/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/mykull413/Anti-Data-Broker/actions/workflows/tests.yml) [![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Data brokers collect your name, addresses, phone number, relatives and habits, and sell them. Many places give you the right to have that deleted, but using it means writing to hundreds of companies and chasing each one.

Anti Data Broker does the writing and the chasing, for free, from your own Windows PC. It sends each broker a deletion letter from your own email, reads the replies, answers excuses, and reminds the ones that are late. You check in on a dashboard and do the few things only you can do.

### [Download for Windows](https://github.com/mykull413/Anti-Data-Broker/releases/latest/download/AntiDataBroker.zip) · [Try the live demo](https://mykull413.github.io/Anti-Data-Broker-DEMO/) · [Read the guide](windows/README.md)

![The dashboard: totals for every kind of answer, the daily log, the tools and the list of requests](docs/images/dashboard.png)

*The person and the brokers in these pictures and in the demo are made up.*

## What it does for you

- **Writes to hundreds of companies**, from a list of about 950, a batch each day. The letter quotes the privacy law where you live, if there is one.
- **Reads their replies** and works out what each one means.
- **Answers** requests for your ID and weak excuses, and sends reminders and a final notice when a deadline passes.
- **Helps with web forms.** A browser button fills in your details; you check them and press submit.
- **Keeps a record** of every letter, reply and date, with an Undo for many of your own actions.

There is no subscription and no account to make. Your records stay on your PC.

## Get started

You need:

- **Windows 10 or 11.** Nothing else to install first. (On Linux? There is an [experimental version](linux/README.md).)
- **An email address to send from.** A new, free Gmail account made just for this is best: it keeps broker mail out of your own inbox. Other addresses work too, most easily through the free [Thunderbird](https://www.thunderbird.net) mail app. [Which should I choose?](windows/README.md#app-password-or-thunderbird)
- **Chrome, Edge or Opera**, for brokers that insist on a form.

Then:

1. **[Download AntiDataBroker.zip](https://github.com/mykull413/Anti-Data-Broker/releases/latest/download/AntiDataBroker.zip)**, right-click it and choose **Extract All**.
2. **Move the AntiDataBroker folder to where it will stay**, such as Documents or your Desktop. Avoid Downloads, Program Files and OneDrive. Do this now: moving it after Setup breaks it.
3. **Double-click Setup.cmd** and answer its questions. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.

Setup puts an **Anti Data Broker** shortcut on your desktop and schedules a daily run at 9:00 AM. You can change the time, or turn it off, in the dashboard.

**In California?** Also use the state's free [DROP](https://privacy.ca.gov/drop/) service: one request there reaches every broker registered in California.

## What a normal day looks like

**The program, by itself:** updates the broker list, sends the next letters (up to 40 a run unless you change it), reads new replies, and sends answers and reminders.

**You, when you feel like it:** open the dashboard and see if anything is waiting for you. The numbers at the top are buttons:

| Click | To |
|---|---|
| **Forms** | Fill in the forms of brokers that don't take email |
| **Confirmations** | Open a "confirm your request" link, after seeing where it goes |
| **Messages to Read** | Read an answer a broker left on its own website |
| **Refused to Delete** | See how to file a complaint, if you want to |

![The Form Submission Tool, with buttons to open the form, say it is submitted, or say what went wrong](docs/images/forms.png)

Click any request to see everything that happened with it, and **View** to read a letter or reply:

![One request with its history: letter written, sent, reminder written, reminder sent](docs/images/history.png)

<details>
<summary><b>How it handles each kind of reply</b></summary>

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

</details>

## What it will never do

- Send your ID, or give a broker any detail you did not tick, beyond your name and the address it writes from.
- Click a link in a broker's email.
- Get past a CAPTCHA for you.
- Move, delete or change anything in your mailboxes.
- Claim you are deleted when a broker only says so. It reports "Data Deleted" as their answer, not as proof.

## Your privacy

Your details, letters, replies and logs are saved in the `data` folder inside the AntiDataBroker folder. Email passwords are encrypted by Windows, so only your Windows account on that PC can read them. The people who make this never receive any of it.

The [use and privacy policy](policy.md) lists [every connection the program makes and what is sent](policy.md#7-what-leaves-your-pc), and [what the browser button and Thunderbird add-on can see](policy.md#6-what-each-part-can-see).

## Questions

**Does it work where I live?**
It has letters for the privacy laws of 22 US states, Canada, the EU, the UK and many other countries. Everywhere else, the letter relies on the broker's own privacy policy. The broker list itself is mostly American. [See every place and its law](docs/laws.md).

**Will this delete me from everywhere?**
No. Some brokers refuse, some never answer, and some collect your data again later. Only the broker knows whether it really deleted you.

**Where do the brokers come from?**
From the official registries of California, Oregon and Texas, plus reviewed reports of brokers on no registry. [More about the lists](docs/broker-lists.md).

**What about Facebook or Google?**
They are not data brokers, so it never writes to them. The dashboard has links to their own privacy and deletion pages under **Non-Data Brokers**.

**How do I update it?**
Press **Check for updates** in the dashboard, or turn on **Auto update**. Downloads are checked before they are used, and your `data` folder is left alone.

**Can two people use it on one PC?**
Yes. Extract a second copy of the folder, give it another name, and run its Setup.

**How do I remove it?**
Double-click **Uninstall.cmd** in the AntiDataBroker folder, then delete the folder.

## Help and more

- [Windows guide](windows/README.md): everything in detail, from Setup's questions to fixing a mistake. It also comes in the download as **README.txt**.
- [Linux guide](linux/README.md) (experimental)
- [What changed in each version](https://github.com/mykull413/Anti-Data-Broker/releases)
- [Report a problem or a broker](https://github.com/mykull413/Anti-Data-Broker/issues). Issues are public, so leave out your personal details.

## Credits and license

Built on the open-source project [f*ck data brokers](https://databrokers.dev/) ([source](https://github.com/gary23w/f-ck_data_brokers)) and its contributors. [MIT license](LICENSE).

This is not legal advice. A letter is a request made under your law, not a guarantee.
