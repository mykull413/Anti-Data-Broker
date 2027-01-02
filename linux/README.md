# Anti Data Broker on Linux (experimental)

This guide sets up Anti Data Broker on a Linux computer or a server without a screen.

The program is made for Windows. On Linux you install and update it from the command line, and it has the same dashboard in your browser. Every change is tested on both, but [a few parts are Windows only](#what-is-different-from-windows).

- [Before you start](#before-you-start)
- [Step 1: Set it up](#step-1-set-it-up), also if you are [coming from f*ck data brokers](#coming-from-fck-data-brokers)
- [Step 2: Send your first letters](#step-2-send-your-first-letters)
- [Step 3: Open the dashboard](#step-3-open-the-dashboard): on the same computer, or from another one with SSH
- [The daily run](#the-daily-run) and [your email settings](#your-email-settings)
- [Forms](#forms), [useful commands](#useful-commands), [problems](#if-something-goes-wrong), [updating](#updating) and [removing it](#removing-it)

## Before you start

**Pick your setup.** Steps 1 and 2 are the same for everyone. Only the way you open the dashboard is different:

| Your setup | How you open the dashboard |
|---|---|
| A Linux computer with a desktop | In its own browser: [option A](#option-a-on-the-same-computer) |
| A server or small computer without a screen | In the browser of your everyday computer, through SSH: [option B](#option-b-from-another-computer-with-ssh) |
| No dashboard at all | Skip step 3. Everything except filling in forms works from the command line |

**You need:**

- Python 3.12 or newer. Check with `python3 --version`.
- `git`, and `cron` for the daily run. On Debian or Ubuntu: `sudo apt install git cron`
- An email address for the letters. **A new Gmail account made just for this is the easiest choice**, and it keeps the replies out of your own inbox.

Outlook.com, Hotmail and Live addresses don't work on Linux. Microsoft wants its own sign-in window, which this program only gets through its Windows add-on. The same goes for Yahoo accounts that no longer offer app passwords.

## Step 1: Set it up

Run these as your normal user, not as root:

```sh
git clone https://github.com/mykull413/Anti-Data-Broker.git ~/Anti-Data-Broker
cd ~/Anti-Data-Broker
python3 anti_data_broker.py install
```

Setup asks you everything in four steps:

1. **Your details:** your name, your email addresses and where you live. Press Enter to skip anything marked optional.
2. **The password for your mail:** the program signs in to the address that sends your letters. It wants an app password, a code made just for this program. For Gmail, turn on [2-Step Verification](https://myaccount.google.com/signinoptions/twosv), then [make an app password](https://myaccount.google.com/apppasswords). For other providers it says where to look. It tests the password, and **sends nothing**.
3. **Your other addresses:** brokers often write to the address they already know. The program can read those too, each with its own password. It only looks: it never sends, moves, deletes or marks anything there.
4. **The daily run:** say yes, and `cron` starts it every day at 9:00.

No app password yet? Press Enter to skip it, and run this when you have one, with your own address:

```sh
python3 anti_data_broker.py mailbox you@example.com
```

You can run `install` again at any time. It keeps what you had.

Everything is kept in `~/Anti-Data-Broker/data`, which only your user account can open.

> **About saved passwords:** on Linux they are not encrypted. Each is in a file that only your user account can open, but anyone who can sign in as you, or as root, can read it. The daily run has to read them with nobody there, so a key would have to lie right beside them. That is a good reason to use app passwords and an address made just for this. If you don't want a password for your own mailbox on this computer, say no when setup asks about it.

### Coming from f*ck data brokers?

You can bring your requests and replies with you, so nobody is written to twice. Turn off the old program's schedule first. Then set it up as above. Setup finds `~/.fuck_data_brokers`, asks if it may copy it, and leaves the old folder as a backup.

If yours is somewhere else, run this before `install`, with your own path:

```sh
python3 anti_data_broker.py bring-over --from /path/to/the/old/folder
```

A password you saved in the old program isn't copied, so setup asks for it.

## Step 2: Send your first letters

Start with five, so you can see how it goes:

```sh
cd ~/Anti-Data-Broker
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

## Step 3: Open the dashboard

The dashboard is a page in your browser. It shows every request and has a button for most commands.

### Option A: On the same computer

```sh
cd ~/Anti-Data-Broker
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
ssh -t -L 8123:127.0.0.1:8123 you@your-server "cd ~/Anti-Data-Broker && python3 anti_data_broker.py dashboard --port 8123 --no-browser"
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
    RemoteCommand cd ~/Anti-Data-Broker && python3 anti_data_broker.py dashboard --port 8123 --no-browser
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

## The daily run

The daily run writes new letters, sends them, reads the replies and reminds brokers that are late. Setup adds it to your `crontab`. Change it in the dashboard, under **Your info and Settings**, or here:

```sh
python3 anti_data_broker.py schedule 18:30
python3 anti_data_broker.py schedule 09:00,18:30 20
python3 anti_data_broker.py schedule off
python3 anti_data_broker.py schedule on
```

- **How many:** the limit is the most new letters for each run, 40 unless you change it. With a new email account, start with 10 or 20.
- **What it did:** each day has its own log in `data/logs`. The dashboard shows it too.
- **The computer has to be on at that time.** A run that was missed is not made up for, but the next one carries on where things were.
- Your other lines in the crontab stay as they are. A line you added yourself from an earlier version of this guide is taken over.

## Your email settings

**The address that sends your letters can be a different one from the addresses you want deleted.** In the dashboard, under **Your info and Settings**, the sending address is **Sends from**. The addresses brokers may know you by go in **Other email addresses**. Each address has its own app password.

**To give an address its password, or replace it,** open **Your info and Settings** in the dashboard. Under **Your email addresses**, each address has its own box. Type the password and press **Test and save**. It is saved only when it works. If it doesn't, the page shows what the mail server said.

You can do the same in a terminal. This lists your addresses and how each is reached:

```sh
python3 anti_data_broker.py mailbox
```

To change which address sends, or go over all of this again, use the dashboard or run `python3 anti_data_broker.py setup`.

- `mailbox you@example.com` gives an address its password, or replaces it.
- `mailbox you@example.com none` stops reading one of your other addresses.

**If you change the sending address,** give the new one its app password too. Replies to letters you already sent still go to the old address. To keep reading those, add it to your other email addresses and give it its password too.

### Your own mail server

In the dashboard, open **Server settings** in the box of your address. There you can set the server names, ports, encryption, a sign-in name that is not your email address, and a certificate you made yourself. To change only these, leave the password empty: the saved one is used.

Setup and the `mailbox` command ask the same questions.

- A certificate has to be for the server name you use.
- Mail is always encrypted. A server without encryption or without a password doesn't work.
- Proton Mail needs its paid Bridge program. It should work with these settings, but nobody has tried it with this program yet.

### A settings file instead (optional)

**You don't need this file.** Setup and the `mailbox` command save everything by themselves, and the program never makes the file for you.

If you would rather keep the settings of the address that sends your letters in a file, as in f*ck data brokers, that works too. The names are the same. It has to be called `settings` and be in the `data` folder, not beside the program. What is in the file goes before what setup saved.

```sh
install -m 600 /dev/null ~/Anti-Data-Broker/data/settings
nano ~/Anti-Data-Broker/data/settings
```

```sh
export FDB_SMTP_PASS='your app password'
export FDB_SMTP_HOST='mail.example.org'
export FDB_IMAP_HOST='mail.example.org'
```

The [common providers](../windows/README.md#app-password-or-thunderbird) need only the first line. Add a line for anything that is different on your server:

| Setting | What it is | If you leave it out |
|---|---|---|
| `FDB_SMTP_PORT` | Port for sending | 587 |
| `FDB_IMAP_PORT` | Port for reading | 993 |
| `FDB_SMTP_SECURITY` | `starttls` or `ssl` for sending | `starttls`, or `ssl` on port 465 |
| `FDB_IMAP_SECURITY` | `starttls` or `ssl` for reading | `ssl` |
| `FDB_SMTP_USER` | Sign-in name, if it isn't your email address | Your email address |
| `FDB_IMAP_USER`, `FDB_IMAP_PASS` | A different sign-in for reading | The same as for sending |
| `FDB_MAIL_CA_FILE` | Your server's certificate file (PEM), if you made it yourself | Only certificates Linux already trusts |

The daily run reads this file by itself. In a terminal, load it first, once in every new window, also before you start the dashboard:

```sh
. ~/Anti-Data-Broker/data/settings
```

## Forms

Some brokers only take requests through a form on their website. You send those in yourself, from your own browser: open the dashboard, click **Forms**, and follow the directions there.

The program can fill in most of each form for you, in Chrome, Edge or Opera. There are two ways, and both also work when you open the dashboard over SSH. Always check the form before you submit it.

### The bookmark: nothing to install

Drag **Fill this form** from the form tool to your bookmarks bar. On a broker's form, click it. If it asks which broker this is, pick it from the list.

The bookmark holds the forms you had when you dragged it. When a broker is missing from its list, drag a fresh one.

### The browser button: better if you do many forms

The button is a small browser extension that is loaded from a folder. Open the dashboard in the browser you want to use it in, and click **Forms**.

**If the program is on this same computer:** press **Show the setup steps** and follow them.

**If you opened the dashboard from another computer, over SSH:**

1. Press **Put the extension on this computer**.
2. Make a new folder, for example inside Documents, and choose it. Your browser asks if the page may write there: allow it.
3. Open `chrome://extensions` (in Edge `edge://extensions`, in Opera `opera://extensions`).
4. Turn on **Developer mode**, and leave it on.
5. Click **Load unpacked** and choose that folder.
6. Pin **Anti Data Broker form filler** to the toolbar, and reload the dashboard.

You do this once in each browser. After that, new forms and changed details reach the button by themselves while the dashboard is open. When there is a newer version of the button, the dashboard updates it too. Your browser may ask again if the page may write in the folder: then press **Update it** and allow it.

**Already copied the folder yourself?** Keep it. Press **Update it** in the dashboard and choose that folder.

**If your browser can't write the files,** copy the folder yourself. Run this on your own computer, then load the copy as in steps 3 to 6:

```sh
scp -r you@your-server:Anti-Data-Broker/data/browser-extension .
```

**To use it,** press **Open Form** in the dashboard, then click the button on the broker's page.

> The folder and the browser hold your personal details, so only do this on a computer you trust.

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
| `setup` | Goes over your details and email settings again. Press Enter to keep what you have |
| `mailbox` | Shows how each of your addresses is reached |
| `schedule 18:30` | Changes when the daily run starts |
| `--help` | Lists every command |

## If something goes wrong

| What you see | What to do |
|---|---|
| `No app password` or a question for it | Type it in the dashboard, under **Your info and Settings**, or run `python3 anti_data_broker.py mailbox you@example.com`. If you use a settings file, load it first. Passwords saved on Windows don't work here, so after copying your `data` folder from there, run `setup`: it asks for each one again |
| The password is refused | Use an app password, not your normal one |
| `its certificate could not be checked` | Choose the certificate file under **Server settings** in the dashboard, and use the server name the certificate is for ([your own mail server](#your-own-mail-server)) |
| `Another run of this tool is still working` | The daily run is busy. Try again in a few minutes |
| The daily run does nothing | Look in `data/logs`. If there is no log for today, run `install` again, and check that cron is running: `systemctl status cron` (`crond` on Fedora and similar) |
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

1. Stop the daily run and delete the saved passwords:

   ```sh
   cd ~/Anti-Data-Broker && python3 anti_data_broker.py install --remove
   ```

2. Delete `~/Anti-Data-Broker`. Its `data` folder holds all your records, so copy that first if you want to keep them.
3. Delete the app passwords in your email accounts.

## What is different from Windows

| | Windows | Linux |
|---|---|---|
| Installing and updating | Setup.cmd, and a button in the dashboard | `git` and a setup command |
| Saved passwords | Encrypted | In files only you can open, not encrypted |
| Daily run | Windows' own scheduler, which makes up for a missed run | `cron`, which doesn't |
| Thunderbird add-on, for Outlook.com and others without app passwords | Yes | No |
