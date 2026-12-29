# Anti Data Broker on Linux (experimental)

This guide sets up Anti Data Broker on a Linux computer or a server without a screen.

The program is made for Windows. On Linux it runs from the command line, with the same dashboard in your browser. Every change is tested on both, but there is no installer, and [a few parts are Windows only](#what-is-different-from-windows).

- [Before you start](#before-you-start)
- [Step 1: Install it](#step-1-install-it), or [move over from f*ck data brokers](#coming-from-fck-data-brokers)
- [Step 2: Set up your email](#step-2-set-up-your-email): Gmail, another provider, or your own mail server
- [Step 3: Send your first letters](#step-3-send-your-first-letters)
- [Step 4: Let it run every day](#step-4-let-it-run-every-day)
- [Step 5: Open the dashboard](#step-5-open-the-dashboard): on the same computer, or from another one with SSH
- [Forms](#forms), [useful commands](#useful-commands), [problems](#if-something-goes-wrong), [updating](#updating) and [removing it](#removing-it)

## Before you start

**Pick your setup.** Steps 1 to 4 are the same for everyone. Only the way you open the dashboard is different:

| Your setup | How you open the dashboard |
|---|---|
| A Linux computer with a desktop | In its own browser: [option A](#option-a-on-the-same-computer) |
| A server or small computer without a screen | In the browser of your everyday computer, through SSH: [option B](#option-b-from-another-computer-with-ssh) |
| No dashboard at all | Skip step 5. Everything except filling in forms works from the command line |

**You need:**

- Python 3.12 or newer. Check with `python3 --version`.
- `git`, and `cron` for the daily run. On Debian or Ubuntu: `sudo apt install git cron`
- An email address for the letters. **A new Gmail account made just for this is the easiest choice**, and it keeps the replies out of your own inbox.

Outlook.com, Hotmail and Live addresses don't work on Linux. Microsoft wants its own sign-in window, which this program only gets through its Windows add-on.

## Step 1: Install it

Run these as your normal user, not as root:

```sh
git clone https://github.com/mykull413/Anti-Data-Broker.git ~/Anti-Data-Broker
cd ~/Anti-Data-Broker
python3 anti_data_broker.py setup
```

Setup asks for your name, your email addresses and where you live. Press Enter to skip anything marked optional.

At the end it asks for an app password, a special password made just for this program. If you don't have one yet, **press Enter to skip it**. Step 2 shows how to make one.

Your details and letters are kept in `~/Anti-Data-Broker/data`, which only your user account can open.

### Coming from f*ck data brokers?

You can bring your requests and replies with you, so nobody is written to twice. Turn off the old program's schedule first. Then clone as above, but run this **instead of** `setup`:

```sh
cd ~/Anti-Data-Broker
python3 anti_data_broker.py bring-over
```

It copies everything from `~/.fuck_data_brokers` and leaves the old folder as a backup. If yours is somewhere else, add `--from` and its path. A password you saved in the old program isn't copied, so go on with step 2.

## Step 2: Set up your email

First make a settings file that only you can read, and open it:

```sh
install -m 600 /dev/null ~/Anti-Data-Broker/data/settings
nano ~/Anti-Data-Broker/data/settings
```

Then fill it in with **one** of the three options below. In `nano`, save with Ctrl+O and Enter, and close with Ctrl+X.

### Option A: Gmail

1. Turn on 2-Step Verification: https://myaccount.google.com/signinoptions/twosv
2. Make an app password: https://myaccount.google.com/apppasswords
3. Put this one line in the settings file, with your own 16 letters between the quotes, without spaces:

```sh
export FDB_SMTP_PASS='your app password'
```

### Option B: Another provider

Look for "app password" in your account's security settings. Some providers take your normal password instead. Their help pages also list their mail servers, called SMTP (sending) and IMAP (reading):

```sh
export FDB_SMTP_PASS='your app password'
export FDB_SMTP_HOST='smtp.example.com'
export FDB_IMAP_HOST='imap.example.com'
```

The program already knows the servers of the [common providers](../windows/README.md#app-password-or-thunderbird), such as Yahoo, AOL, iCloud, AT&T, Xfinity, GMX and Fastmail. Those need only the first line. For your own domain, give all three.

### Option C: Your own mail server

Start with your server's name and the password of your mailbox:

```sh
export FDB_SMTP_PASS='your mailbox password'
export FDB_SMTP_HOST='mail.example.org'
export FDB_IMAP_HOST='mail.example.org'
```

Many servers need nothing else. Add a line for anything that is different on yours:

| Setting | What it is | If you leave it out |
|---|---|---|
| `FDB_SMTP_PORT` | Port for sending | 587 |
| `FDB_IMAP_PORT` | Port for reading | 993 |
| `FDB_SMTP_SECURITY` | `starttls` or `ssl` for sending | `starttls`, or `ssl` on port 465 |
| `FDB_IMAP_SECURITY` | `starttls` or `ssl` for reading | `ssl` |
| `FDB_SMTP_USER` | Sign-in name, if it isn't your email address | Your email address |
| `FDB_IMAP_USER`, `FDB_IMAP_PASS` | A different sign-in for reading | The same as for sending |
| `FDB_MAIL_CA_FILE` | Your server's certificate file (PEM), if you made it yourself | Only certificates Linux already trusts |

For example, a server that reads on port 143 with STARTTLS and has a home-made certificate also needs:

```sh
export FDB_IMAP_PORT='143'
export FDB_IMAP_SECURITY='starttls'
export FDB_MAIL_CA_FILE="$HOME/mail-cert.pem"
```

- The certificate has to be for the server name you use here.
- Mail is always encrypted. A server without encryption or without a password doesn't work.
- These are the same names as in f*ck data brokers, so mail server settings made for it work here too.
- Proton Mail needs its paid Bridge program. It should work with these settings, but nobody has tried it with this program yet.

### Test it

This signs in to your mailbox and leaves again. **It sends nothing.** Use your own address:

```sh
cd ~/Anti-Data-Broker
. data/settings
python3 anti_data_broker.py mailbox you@example.com
```

You are ready when it says **It works**.

> **About the settings file:** the password in it is not encrypted. Anyone who can sign in as you, or as root, can read it. That is another good reason to use an email address made just for this.

## Step 3: Send your first letters

Start with five, so you can see how it goes:

```sh
cd ~/Anti-Data-Broker
. data/settings
python3 anti_data_broker.py brokers
python3 anti_data_broker.py letters --limit 5
```

The letters are now in `data/outbox`, and nothing has been sent yet. Read one if you like. When you are happy with them:

```sh
python3 anti_data_broker.py send
```

Replies can take minutes or weeks. To read them now:

```sh
python3 anti_data_broker.py inbox
```

The line `. data/settings` loads your password. You need it once in every new terminal window, before you send or read mail.

## Step 4: Let it run every day

The daily run writes new letters, sends them, reads the replies and reminds brokers that are late. Open your schedule:

```sh
crontab -e
```

Add this line at the bottom, then save:

```
5 9 * * * . $HOME/Anti-Data-Broker/data/settings; cd $HOME/Anti-Data-Broker && python3 anti_data_broker.py daily --limit 40 >/dev/null 2>&1
```

- **When:** `5 9` means 9:05 in the morning. `30 18` would be 6:30 in the evening.
- **How many:** `--limit 40` is the most new letters for each run. With a new email account, start with 10 or 20.
- **What it did:** each day has its own log in `data/logs`. The dashboard shows it too.
- **Stop it:** remove the line again with `crontab -e`.

The computer has to be on at that time.

## Step 5: Open the dashboard

The dashboard is a page in your browser. It shows every request and has a button for most commands.

### Option A: On the same computer

```sh
cd ~/Anti-Data-Broker
. data/settings
python3 anti_data_broker.py dashboard
```

Your browser should open by itself. If it doesn't, open the address the command prints.

### Option B: From another computer, with SSH

SSH is the safe way to sign in to another computer. Here it also carries the dashboard to you. **The server needs no desktop, screen or browser**, only the program. You use the browser on the computer in front of you: Windows, Mac or Linux.

**1. Check that SSH works.** On your own computer, open a terminal (on Windows: PowerShell) and sign in, with your own user name and the server's name or address:

```sh
ssh you@your-server
```

If you see the server's command line, type `exit` and go on. If not, install SSH on the server first. On Debian or Ubuntu:

```sh
sudo apt install openssh-server
hostname -I
```

The second command shows the server's address.

**2. Start the dashboard.** Run this on your own computer, as one line:

```sh
ssh -t -L 8123:127.0.0.1:8123 you@your-server '. ~/Anti-Data-Broker/data/settings; cd ~/Anti-Data-Broker && python3 anti_data_broker.py dashboard --port 8123 --no-browser'
```

**3. Open the address it prints** in the browser on your own computer. It looks like this, with a different key each time:

```
http://127.0.0.1:8123/?t=...
```

Leave the terminal open while you use the dashboard. When you close the dashboard's tab, the dashboard and the SSH connection stop by themselves after about 20 seconds. The daily run doesn't need the dashboard, so it carries on.

**Make it shorter (optional).** Add this to the file `~/.ssh/config` on your own computer (on Windows: `.ssh\config` in your user folder), with your own server and user name:

```
Host databroker
    HostName your-server
    User you
    LocalForward 8123 127.0.0.1:8123
    RequestTTY yes
    RemoteCommand . ~/Anti-Data-Broker/data/settings; cd ~/Anti-Data-Broker && python3 anti_data_broker.py dashboard --port 8123 --no-browser
```

From then on, this is all you type:

```sh
ssh databroker
```

**Sign in with a key instead of a password (optional, and safer).** On your own computer, make a key and press Enter to accept the suggested place. Skip this command if you already have one:

```sh
ssh-keygen -t ed25519
```

Then copy it to the server. From Mac or Linux:

```sh
ssh-copy-id you@your-server
```

From Windows, in PowerShell:

```powershell
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub | ssh you@your-server "mkdir -p -m 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

> **Keep the dashboard off the internet.** Don't open port 8123 in your firewall or router, and don't put the dashboard behind a public web server. It shows your personal details and can send mail as you. SSH is all you need. Away from home, connect to your own VPN first.

## Forms

Some brokers only take requests through a form on their website. You send those in yourself, from your own browser: open the dashboard, click **Forms**, and follow the directions there.

The program can fill in most of each form for you, in Chrome, Edge or Opera. There are two ways, and both also work when you open the dashboard over SSH. Always check the form before you submit it.

### The bookmark: nothing to install

Drag **Fill this form** from the form tool to your bookmarks bar. On a broker's form, click it. If it asks which broker this is, pick it from the list.

The bookmark holds the forms you had when you dragged it. When a broker is missing from its list, drag a fresh one.

### The browser button: better if you do many forms

The button is a small browser extension that is loaded from a folder.

**1. Make the folder.** Run this where the program is, so on the server if you use one:

```sh
cd ~/Anti-Data-Broker
python3 anti_data_broker.py extension
```

**2. Only over SSH: copy the folder to your own computer.** Run this there, with your own user name and server:

```sh
cd ~
scp -r you@your-server:Anti-Data-Broker/data/browser-extension .
```

**3. Add it to your browser,** once:

- Open `chrome://extensions` (in Edge `edge://extensions`, in Opera `opera://extensions`).
- Turn on **Developer mode**, and leave it on.
- Click **Load unpacked** and choose the `browser-extension` folder. Over SSH, that is the copy in your own user folder, not the path the dashboard shows.
- Pin **Anti Data Broker form filler** to the toolbar.

Reload the dashboard. The form tool now says the browser button is working.

**4. Use it.** Press **Open Form** in the dashboard, then click the button on the broker's page.

> **Over SSH, run the copy command from step 2 again before each round of forms.** Your copy doesn't follow the server by itself, so it would miss new forms and changed details. You don't have to add it to the browser again. The folder holds your personal details, so only copy it to a computer you trust.

## Useful commands

Run them in `~/Anti-Data-Broker`, each starting with `python3 anti_data_broker.py`:

| Command | What it does |
|---|---|
| `status` | Shows where things stand |
| `list` | Shows every request on one line |
| `letters --limit 20` | Writes new letters, without sending them |
| `send` | Sends the letters that are waiting |
| `inbox` | Reads the replies |
| `chase` | Writes reminders to brokers that are late |
| `find NAME` | Looks up a broker by name |
| `setup` | Changes your details |
| `--help` | Lists every command |

## If something goes wrong

| What you see | What to do |
|---|---|
| `No app password` or a question for it | Run `. data/settings` first, in the same terminal |
| The password is refused | Use an app password, not your normal one, and type it without spaces |
| `its certificate could not be checked` | Set `FDB_MAIL_CA_FILE`, and use the server name the certificate is for ([option C](#option-c-your-own-mail-server)) |
| `Another run of this tool is still working` | The daily run is busy. Try again in a few minutes |
| The daily run does nothing | Look in `data/logs`. If there is no log for today, check the line in `crontab -e`, and that cron is running: `systemctl status cron` (`crond` on Fedora and similar) |
| The dashboard page doesn't open over SSH | Keep the terminal open, use the whole address with its key, and keep 8123 the same in every place |
| `The dashboard is already running` | Close its other tab, wait half a minute, then start it again |
| `Address already in use` | Another program uses port 8123. Pick another number, such as 8124, and change it everywhere in the command |

Still stuck? [Open an issue](https://github.com/mykull413/Anti-Data-Broker/issues). Leave out your name, addresses and passwords.

## Updating

```sh
cd ~/Anti-Data-Broker && git pull
```

Your details and letters stay as they are. The broker lists update by themselves.

## Removing it

1. Remove the line from `crontab -e`.
2. Delete `~/Anti-Data-Broker`. Its `data` folder holds all your records, so copy that first if you want to keep them.
3. Delete the app password in your email account.

## What is different from Windows

| | Windows | Linux |
|---|---|---|
| Installing and updating | Setup.cmd, and a button in the dashboard | `git` |
| App password | Saved encrypted | In your settings file, not encrypted |
| Daily run | Windows' own scheduler, changed in the dashboard | `cron`, changed with `crontab -e` |
| Thunderbird add-on | Yes | No |
| Replies to your *other* email addresses | Read | Not read. They are still listed in your letters |
