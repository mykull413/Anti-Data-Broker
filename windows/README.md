# Anti Data Broker on Windows

Anti Data Broker asks data brokers to delete what they hold about you, and keeps after them until they do.

## 1. Set up (once)

1. Right-click the zip file and choose **Extract All**.
2. Move the **AntiDataBroker** folder to where you want to keep it, for example **Documents**. The program and everything it saves stay in this folder, so pick a place you won't clean out (not Downloads), and preferably not a OneDrive folder, which would copy your records online.
3. Open the folder and double-click **Setup.cmd**.

The first time, Windows may say **"Windows protected your PC"**, because the file came from the internet. Click **More info**, then **Run anyway**. Setup clears that mark from the folder's files, so it won't ask again.

Setup needs nothing installed: the Python that runs it comes inside the folder. It:

- **Checks where the folder is.** It stops if you ran it from inside the zip or from Program Files, and warns about Downloads and OneDrive.
- **Asks for your details:**
  - your full legal name
  - the email address that sends the letters. Best: a new free Gmail account made just for this, so broker replies stay out of your own inbox.
  - your other email addresses brokers may know you by: your real, long-used ones
  - whether you made the sending address just for this. Say yes, and brokers look you up by your real addresses only.
  - your country, town and state. These pick the law your letters quote; if it can't tell, it shows a list.
- **Asks for an app password for the sending mailbox**, with step-by-step Gmail instructions. It is saved encrypted with Windows DPAPI, so only your Windows account on this PC can read it.
- **Checks it can log in to the mailbox** (read-only).
- **Offers to read your other addresses** (read-only). See [Replies at your other addresses](#replies-at-your-other-addresses).
- **Sets up the daily run** in Task Scheduler.
- **Puts an "Anti Data Broker" shortcut on your desktop** that opens the dashboard.

Everything it saves (your details, letters, replies, logs and the encrypted app password) goes in the `data` folder inside this folder. Each copy of the folder is one person's: to set up a family member on the same PC, extract a second copy somewhere else and run its Setup.

**Moving the folder later:** move the whole folder, then run Setup.cmd again from its new place, so the daily run and the shortcut point to it. The browser button then needs **Load unpacked** once more.

Records from an earlier version in `%USERPROFILE%\.fuck_data_brokers` are offered for copying the first time; the old folder is kept as a backup.

Options, from a command prompt in this folder: `Setup.cmd --limit 40` sets how many new letters go out per day. `Setup.cmd --at 09:00` sets the time of the daily run.

Your own catch-all domain (a different sending address for each broker) is still supported for those who run one. Setup asks about it only when you start it with `FDB_ADVANCED=1` set.

## 2. Every day, automatically

The daily task refreshes the broker list, writes and sends the next batch of letters, reads replies, and sends reminders to brokers that are late. It runs with no window. Logs are in `data\logs` inside this folder, and the dashboard shows the latest.

## 3. The dashboard

Double-click **Anti Data Broker** on your desktop. A page opens in your browser. It shows:

- every request: where it stands, its dates, its history, and the broker's form link
- totals at the top. Click one to show only those requests.
- the daily run's log

It has a button for every command. Commands that need typing (fill, setup) open in a console window of their own.

It runs on this PC only (127.0.0.1) and needs a secret key that changes every time it starts, so no website can press its buttons. It runs in the background with no window: press **Stop the dashboard** at the top of the page to close it. Clicking the shortcut while it is running just opens the page again.

### Forms to do

Some brokers only take requests through a form on their website. **Forms to do** takes you through them one at a time, in your own browser, which gets through Cloudflare and other robot checks:

1. Once: press **Set up the browser button**. Then:
   - open `chrome://extensions` (in Edge, `edge://extensions`)
   - turn on **Developer mode**
   - click **Load unpacked** and choose the folder it shows (`data\browser-extension` inside this folder; the path is already copied for you)
   - pin **Anti Data Broker form filler** to the toolbar
   
   The tool keeps it up to date, so you never load it again. No extension? Drag the **Fill this form** bookmark instead.
2. Press **Open their form**, then click the browser button. Your details go in, and the button knows which broker it is, even when the form is on another company's site. Anything left for you is outlined orange and listed in a small box.
   - The email box gets the sending address, so their reply and any "confirm your email" land in the mailbox the tool reads.
   - The request text, in the form's message box, names your other addresses and asks them to search for and delete records under those too.
   - A form with no message box gets the address they know you by instead, so they can still find you. Its reply goes to that address.
3. Do the check, press their submit button, then press **Submitted**. The next form comes up.

The bookmark holds your name, emails, place and the request texts, and sends them nowhere. If browser sync is on, your bookmarks (this one included) are copied to your account like any other bookmark.

### Replies at your other addresses

Forms give brokers the address they already know you by, so their replies often go there, not to the sending mailbox. Many ask you to **confirm your email** by clicking a link before they act.

Setup can read those addresses too, with an app password for each one. It finds the provider's server itself and shows where to make the app password. It only looks: nothing is ever sent from those addresses, and nothing in them is moved, deleted or marked as read. It reads the inbox and the spam folder.

- A **"confirm your email"** reply shows as **Confirm Your Email**. Click the request to see where its link goes. Press **Open link**, confirm on their site, then press **I confirmed it**. The tool never clicks links itself. A link that goes somewhere other than the broker's own site, or the privacy-form service it uses, is not kept.
- A **"your data is deleted"** or **"we have nothing on you"** reply updates the request, as with letters.
- **Your other addresses** on the dashboard shows when each was last read, or what went wrong.

Some Yahoo accounts no longer offer app passwords at all, and Yahoo lets in only mail apps it has approved, so those can't be read. Forms give brokers the sending address for that reason (see Forms to do).

Gmail, Yahoo, AOL, AT&T, iCloud, Fastmail, Zoho, GMX, mail.com and Comcast are known. For other providers it checks the domain's mail record. With your OK it also asks Thunderbird's public list of providers, which is sent only the domain. As a last step it asks you for the server name. **Outlook.com and Hotmail addresses can't be read yet**: Microsoft no longer accepts app passwords. **Proton Mail** can't be read either, except through its paid Bridge app.

To add or remove one later without running Setup again, from a command prompt in this folder:

```powershell
.\Setup.cmd readers add you@example.com
```

## Stop everything

From a command prompt in this folder:

```powershell
.\Setup.cmd remove
```

This removes the daily task, the desktop shortcut and the saved passwords, including those for reading your other addresses. Your request history stays in the `data` folder; delete the whole folder to remove it too. Also revoke the app password in your email account's settings.

## Where it comes from

Anti Data Broker is a personal edition of the open-source project https://github.com/gary23w/f-ck_data_brokers (MIT license; see LICENSE). It does not update itself: a newer copy comes from whoever gave you this one.
