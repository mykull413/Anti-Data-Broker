# Anti Data Broker

**Tell data brokers to delete everything they hold about you, and keep after them until they answer.**

[![Latest release](https://img.shields.io/github/v/release/mykull413/Anti-Data-Broker?label=latest)](https://github.com/mykull413/Anti-Data-Broker/releases/latest) [![Tests](https://github.com/mykull413/Anti-Data-Broker/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/mykull413/Anti-Data-Broker/actions/workflows/tests.yml) [![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Data brokers collect your name, addresses, phone number, relatives and habits, and sell them. Many places give you the right to have that deleted, but using it means writing to hundreds of companies and chasing each one.

Anti Data Broker does the writing and the chasing, for free, from your own Windows PC. It sends each broker a deletion letter from your own email, reads the replies, answers excuses, and reminds the ones that are late. You check in on a dashboard and do the few things only you can do.

### [Download for Windows](https://github.com/mykull413/Anti-Data-Broker/releases/latest/download/AntiDataBroker.zip) · [Check out the demo](https://mykull413.github.io/Anti-Data-Broker-DEMO/) · [Windows guide](windows/README.md) · [Linux guide](linux/README.md)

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

**Windows**

What you need:
- Windows 10 or 11.
- An email address to send from.
- Thunderbird 153 or newer, if you want to use the Thunderbird bridge add-on. [Thunderbird](https://www.thunderbird.net) is a free mail app.
- Chrome, Edge or Opera, if you want to use the browser extension form filler.
> [!NOTE]
> A new Gmail account made just for this is best: it keeps most broker mail out of your own inbox.<br/>
> You can use any email account that supports app passwords, you can also use any email server with IMAP/SMTP connection.<br/>
> If your email provider doesn't allow app password access, you can use the Thunderbird add on to connect that email.

Quick Install Guide:

1. Download the latest release [AntiDataBroker.zip](https://github.com/mykull413/Anti-Data-Broker/releases/latest/download/AntiDataBroker.zip), right-click it and choose Extract All.
2. Move the AntiDataBroker folder where you want the program stored, such as Documents or your Desktop. Avoid Downloads, Program Files and OneDrive. Do this now: moving it after running Setup breaks it.
3. Double-click Setup.cmd and go through the setup. If Windows says "Windows protected your PC", click More info, then Run anyway.

Setup puts an **Anti Data Broker** shortcut on your desktop and schedules a daily run at 9:00 AM. You can change the time or turn it off in the dashboard. To open the dashboard, double-click the Anti Data Broker shortcut on your desktop.

**Linux**

What you need:
- Linux machine, it can be a headless server.
- Python 3.12 or newer
- `git` to download it, and `cron` for the daily run (on Ubuntu or Debian: `sudo apt install git cron`)
- An email address to send from.
- Chrome, Edge or Opera, if you want to use the browser extension form filler.
> [!NOTE]
> A new Gmail account made just for this is best: it keeps most broker mail out of your own inbox.<br/>
> You can use any email account that supports app passwords, you can also use any email server with IMAP/SMTP connection.<br/>

Quick Install Guide:

1. Download [AntiDataBroker](https://github.com/mykull413/Anti-Data-Broker) from github. `git clone https://github.com/mykull413/Anti-Data-Broker.git ~/Anti-Data-Broker`
2. Move to the Anti-Data-Broker folder. `cd ~/Anti-Data-Broker`
3. Run the install command for the setup guide. `python3 anti_data_broker.py install`

Setup will schedule a daily `cron` run at 9:00 AM. You can change the time or turn it off in the dashboard.<br/>
To open the dashboard on the same machine, on its browser. `python3 anti_data_broker.py dashboard`<br/>
For headless servers, you can open the dashboard on another computers browser over SSH.

**In California?** Also use the state's free [DROP](https://privacy.ca.gov/drop/) service: one request there reaches every broker registered in California.

## What a normal day looks like

**The program, by itself:** updates the broker list and itself (If you have auto-updates turned on), sends the next letters (up to 40 a run unless you change it), reads new replies and sends answers and reminders.

**You, when you feel like it:** open the dashboard and see if anything is waiting for you. Some of things need to be completed by you. 

**The 4 buttons that need your attention:**

| Button | What it is used for |
|---|---|
| **Forms** | Fill in the forms the brokers said to fill for privacy requests |
| **Confirmations** | Open a "confirm your request" link, for the brokers who want proof you own the email |
| **Messages to Read** | Read an answer a broker left, either through email or on its own website (like help desk portals) |
| **Refused to Delete** | See how to file a complaint, if you want to, after a broker refused multiple times |

**The Buttons** - They act as filters when you click on them, some buttons also have a Tool associated with the button, like the **Form Submission tool**.

![docs/images/adb-buttons.png](docs/images/adb-buttons.png)

![The Form Submission Tool, with buttons to open the form, say it is submitted, or say what went wrong](docs/images/forms.png)

<details>
<summary><b>What each button means</b></summary>

| Button | What it is used for |
|---|---|
| **All Brokers** | All the data brokers in your list |
| **All Requests** | All of your current requests |
| **Sent, Waiting** | Brokers who have been written to and haven't replied |
| **Overdue** | Brokers who are past the programs deadlines |
| **Letters to Send** | New written letters to brokers waiting to be sent |
| **Replies to Send** | Written letters to broker replies that are waiting to be sent |
| **Forms** | Fill in the forms the brokers said to fill for privacy requests |
| **Confirmations** | Open a "confirm your request" link, for the brokers who want proof you own the email |
| **Messages to Read** | Read an answer a broker left, either through email or on its own website (like help desk portals) |
| **ignored** | List of brokers you ignored, they aren't written to |
| **Answered, Received** | Brokers who answered with a "We received your request", nothing has been done yet |
| **Answered, Gave Excuse** | Brokers who answered with an excuse, the program replies to try and move forwards |
| **Answered, Data Deleted** | Brokers who answered with "We Deleted your data", marks complete until 180 days for a re-check |
| **Answered, No Data** | Brokers who answered with "We don't have your data", marks complete until 180 days for a re-check |
| **Refused Twice** | Sends a final letter requesting to delete your data, if they still refuse, moves to Refused to Delete |
| **Refused to Delete** | See how to file a complaint, if you want to, after a broker refused multiple times |
| **Can't be Reached** | List of brokers who have no way to be reached, all emails bounced and no working forms |
| **Form wants ID** | If a form requires to upload an ID, this is the same as Refused to Delete |
| **Non-Data Brokers** | List of companies that aren't data brokers but may have your data if you used them. You need to opt out yourself |
</details>

Click any request to see a log of that broker, **Manage** button to edit the broker and **View** button to read a letter or reply:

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

- Send your ID, or give a broker any detail you did not tick in settings.
- Click a link in a broker's email on its own.
- Get past a CAPTCHA for you.
- Move, delete or change anything in your mailboxes.
- Claim you are deleted when a broker only says so. It reports "Data Deleted" as their answer, not as proof.

## Your privacy

Your details, letters, replies and logs are saved in the `data` folder inside the AntiDataBroker folder. On Windows - Email passwords are encrypted, so only your Windows account on that PC can read them. On Linux - Email passwords are stored on a user locked file, so only that user can read them. The people who make this program never receive any of it.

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
