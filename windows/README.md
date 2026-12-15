# Anti Data Broker on Windows

Anti Data Broker asks data brokers to delete what they hold about you, and keeps after them until they do.

## 1. Set up (once)

Double-click **Setup.cmd** in the main folder. Or, from this project folder in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File windows\setup.ps1
```

It:

- **Checks for Python 3**, and offers to install it if it is missing.
- **Asks for your details:**
  - your full legal name
  - the email address that sends the letters. Best: a new free Gmail account made just for this, so broker replies stay out of your own inbox.
  - your other email addresses brokers may know you by: your real, long-used ones
  - whether you made the sending address just for this. Say yes, and brokers look you up by your real addresses only.
  - your country, town and state. These pick the law your letters quote; if it can't tell, it shows a list.
- **Asks for an app password for the sending mailbox**, with step-by-step Gmail instructions. It is saved encrypted with Windows DPAPI, so only your Windows account on this PC can read it.
- **Checks it can log in to the mailbox** (read-only).
- **Sets up the daily run** in Task Scheduler.
- **Puts an "Anti Data Broker" shortcut on your desktop** that opens the dashboard.

Everything it saves (your details, letters, replies, logs and the encrypted app password) goes in the `data` folder inside this folder. To move the program, move the whole folder and run Setup again from its new place; the browser button then needs **Load unpacked** once more. Records from an earlier version in `%USERPROFILE%\.fuck_data_brokers` are offered for copying the first time; the old folder is kept as a backup.

Options: `-Limit 40` sets how many new letters go out per day. `-At 09:00` sets the time of the daily run.

Your own catch-all domain (a different sending address for each broker) is still supported for those who run one. Setup asks about it only when you start it with `FDB_ADVANCED=1` set.

## 2. Every day, automatically

The task runs `windows\run-daily.ps1`. It refreshes the broker list, writes and sends the next batch of letters, reads replies, and sends reminders to brokers that are late. Logs are in `data\logs` inside this folder.

To run it by hand:

```powershell
powershell -ExecutionPolicy Bypass -File windows\run-daily.ps1
```

## 3. Forms, when you have time

```powershell
py anti_data_broker.py fill
```

A browser window opens with its own profile, separate from your everyday browser. For each broker that only takes a web form, it:

- fills in your name, emails, place, "delete" and "do not sell", and "myself"
- outlines in green what it filled in
- outlines in orange what is yours to do: the CAPTCHA, sworn statements, and anything your letters never gave them, such as a phone number

You check the form and press the broker's submit button. Then, in the terminal, type:

- `d`: you submitted it
- Enter: fill the page again, for example after you clicked "Next" or got to the actual form
- `s`: skip it for now
- `n`: the form demands ID. The request carries on in writing instead.
- `q`: stop

`--limit 10` sets how many forms per session. `--match "name"` picks brokers by name.

## The dashboard

Double-click **Anti Data Broker** on your desktop, or run:

```powershell
powershell -ExecutionPolicy Bypass -File windows\dashboard.ps1
```

A page opens in your browser. It shows:

- every request: where it stands, its dates, its history, and the broker's form link
- totals at the top. Click one to show only those requests.
- the daily run's log

**Forms to do** takes you through the broker forms one at a time, in your own browser, which gets through Cloudflare and other robot checks:

1. Once: press **Set up the browser button**, or run `py anti_data_broker.py extension`. Then:
   - open `chrome://extensions` (in Edge, `edge://extensions`)
   - turn on **Developer mode**
   - click **Load unpacked** and choose the folder it shows (`data\browser-extension` inside this folder; the path is already copied for you)
   - pin **Anti Data Broker form filler** to the toolbar
   
   The tool keeps it up to date, so you never load it again. No extension? Drag the **Fill this form** bookmark instead.
2. Press **Open their form**, then click the browser button. Your details go in. Anything left for you is outlined orange and listed in a small box.
3. Do the check, press their submit button, then press **Submitted**. The next form comes up.

The bookmark holds your name, emails, place and the request texts, and sends them nowhere. If Chrome sync is on, your bookmarks (this one included) are copied to your Google account like any other bookmark.

`fill` now skips forms that have a robot check and adds them to that list.

It also has a button for every command. Commands that need typing (fill, setup) open in a console window of their own.

It runs on this PC only (127.0.0.1) and needs a secret key that changes every time it starts, so no website can press its buttons. A small minimized PowerShell window keeps it running. Close that window to stop it.

## Other useful commands

```powershell
py anti_data_broker.py status
```

```powershell
py anti_data_broker.py list
```

```powershell
py anti_data_broker.py reply
```

## Stop everything

```powershell
powershell -ExecutionPolicy Bypass -File windows\remove.ps1
```

This removes the daily task and the saved password. Your request history stays. Also revoke the app password in your email account's settings.

## Getting the latest broker list and fixes

This folder is a git copy of https://github.com/gary23w/f-ck_data_brokers on a branch called `local-setup`. To pull in the author's updates:

```powershell
git pull origin main
```
