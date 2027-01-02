# Anti Data Broker on Windows

Anti Data Broker asks data brokers to delete what they hold about you, and keeps after them until they do.

## 1. Set up (once)

1. Right-click the zip file and choose **Extract All**.
2. Move the **AntiDataBroker** folder to where you want to keep it, for example **Documents**. The program and everything it saves stay in this folder, so pick a place you won't clean out (not Downloads), and preferably not a OneDrive folder, which would copy your records online.
3. Open the folder and double-click **Setup.cmd**.

The first time, Windows may say **"Windows protected your PC"**, because the file came from the internet. Click **More info**, then **Run anyway**. Setup clears that mark from the folder's files, so it won't ask again.

By using the software, you accept its [use and privacy policy](https://github.com/mykull413/Anti-Data-Broker/blob/main/policy.md). Setup shows this link when it starts.

Setup needs nothing installed: the Python that runs it comes inside the folder. It:

- **Checks where the folder is.** It stops if you ran it from inside the zip or from Program Files, and warns about Downloads and OneDrive.
- **Asks for your details:**
  - your full legal name
  - the email address that sends the letters. Best: a new free Gmail account made just for this, so broker replies stay out of your own inbox. Any other address works too.
  - your other email addresses brokers may know you by: your real, long-used ones
  - whether you made the sending address just for this. Say yes, and brokers look you up by your real addresses only.
  - your country, town and state. These pick the law your letters quote; if it can't tell, it shows a list.
- **Asks how to reach the sending mailbox**: App Password or Mozilla Thunderbird Add-on. See [App Password or Thunderbird](#app-password-or-thunderbird).
- **Tests an app password before saving it**, by signing in to read and to send. Nothing is sent or changed. It is saved encrypted with Windows DPAPI, so only your Windows account on this PC can read it.
- **Offers to read your other addresses** (read-only), with the same two choices for each. See [Replies at your other addresses](#replies-at-your-other-addresses).
- **Sets up the daily run** in Task Scheduler.
- **Puts an "Anti Data Broker" shortcut on your desktop** that opens the dashboard.

Everything it saves (your details, letters, replies, logs and the encrypted app password) goes in the `data` folder inside this folder. Each copy of the folder is one person's.

**A second person on the same PC** needs a copy of their own. There are two ways:

- **Their own Windows account (best).** They sign in to Windows as themselves, extract the program there and run its Setup. Their details, mail, Thunderbird and daily run are separate from yours.
- **The same Windows account.** Extract a second copy in another folder, run its Setup, and choose **App Password** for every address. Thunderbird can only be connected to one copy in each Windows account, so Setup asks before it takes Thunderbird over from another copy. Anyone who uses this Windows account can open both people's records.

A daily run only starts while its person is signed in to Windows. With **Switch user** both can be signed in, and both can run at the same time.

**Moving the folder later:** move the whole folder, then run Setup.cmd again from its new place, so the daily run and the shortcut point to it. The browser button then needs **Load unpacked** once more.

Records from an earlier version in `%USERPROFILE%\.fuck_data_brokers` are offered for copying the first time; the old folder is kept as a backup.

Options, from a command prompt in this folder: `Setup.cmd --limit 40` sets how many new letters go out per run. `Setup.cmd --at 09:00` sets the time of the daily run. Without them, running Setup again keeps the times and number you chose.

Your own catch-all domain (a different sending address for each broker) is still supported for those who run one. Setup asks about it only when you start it with `FDB_ADVANCED=1` set.

## 2. Every day, automatically

The daily task refreshes the broker list, writes and sends the next batch of letters, reads replies, and sends reminders to brokers that are late. It runs with no window. Logs are in `data\logs` inside this folder, and the dashboard shows the latest. An open dashboard updates itself within a few seconds of a change, or when you come back to its tab.

## 3. The dashboard

Double-click **Anti Data Broker** on your desktop. A page opens in your browser. It shows:

- every request: where it stands, its dates, its history, and the broker's form link
- totals at the top. Click one to show only those requests.
- the daily run's log
- **Non-Data Brokers**, one of the totals at the top: social media, shops and big tech, with links to opt out, download your data or delete your account. Click it to list them, and click a company for its website and privacy email. They are not data brokers, so the program never writes to them.

It has a button for every command. At the bottom of the right side you can see which version you have.

### Your info and Settings

The box at the top holds everything about you and how the program works. It stays closed so your details are not on screen; click it to show them. It has four parts.

**Your details**: your name, the address that sends your letters, your other email addresses, where you live, your phone number, your date of birth and your phone's advertising ID. Change any of them on the page, then press **Save my details**. Nothing is saved before that; **Cancel changes** puts back what was there.

- Where you live can be as much or as little as you like: a full street address, or just a city and state, or only your state. The street address, ZIP, phone number and date of birth are optional.
- Tick **LETTERS** and **FORMS** for each detail. By default, letters give only your emails and your city, state and country; forms get everything you saved. A broker may not hold your birthday yet, so leave it out of letters unless you want it there.
- **Street address, phone number and advertising ID are never in your first letters**, ticked or not. **LETTERS** means you may send one to a broker that asks for it by email: its message then gets a button such as **Send My Street Address** in the Message Tool, which shows you exactly what goes, and nothing goes out until you press it. Without the tick, a broker that asks for your street address or phone number is told no.
- **Advertising ID** is optional and off for both letters and forms until you tick it. It is the code advertisers know your phone by, and some brokers of ad data can't find you without it. On Android it is in Settings, under Google, then Ads; iPhones don't show theirs. Giving it out ties that code to your name. With **FORMS** ticked, the browser button fills it into boxes that ask for it.
- Your name and sending address always go: brokers need them to find and answer you.
- **Law for your letters** follows your state and country. Pick another yourself if you need to.
- Letters not sent yet are written again whenever something here changes.

**Your email addresses**: how the program reaches each one, or **Don't read it**. An address you add is not read until you choose how. One you remove is no longer read.

**Program settings**: whether new versions install by themselves, whether the broker lists update by themselves, whether companies that sell work contacts are written to, and how long to wait before asking a broker again.

- **Ask brokers again after** is 180 days unless you change it, from 30 to 730. Brokers may buy your data again, so one that deleted it, or said it had none, is asked again that many days after you last asked. It gets a new letter, or its form comes back to **Forms** if it takes no email. When you save, the page tells you how many are due now. New letters keep to the most per run.

**Daily task**, below them:

- **Enabled** turns it off or on. While it is off, no letters, reminders or answers go out and no replies are read, unless you press **Run daily task now**. Your times are kept.
- **Run at** lists the times it starts. **+ Add time** adds one, up to 6 a day. If the PC is off at a time, the task runs when it is next on.
- **Most new letters per run** counts for each run: 40 letters and 3 times make up to 120 a day. Several smaller runs spread your letters over the day. Email providers limit how many you may send in a day, so raise it slowly.

It runs on this PC only (127.0.0.1) and needs a secret key that changes every time it starts, so no website can press its buttons. It has no window of its own. It stops by itself about 15 seconds after you close its last tab, or the browser; if a button's work is still running, it finishes that first. **Stop the dashboard** at the top of the page stops it at once. The daily run does not need it open. Clicking the shortcut while it is running just opens the page again.

### Form Submission Tool

Some brokers only take requests through a form on their website. The **Form Submission Tool** (press the Forms tile) takes you through them one at a time, in your own browser, which gets through Cloudflare and other robot checks:

1. Once: Setup already made the browser button. Press **Show the setup steps** to add it to your browser:
   - open `chrome://extensions` (in Edge, `edge://extensions`; in Opera, `opera://extensions`)
   - turn on **Developer mode**, and leave it on: Chrome may switch the button off without it
   - click **Load unpacked** and choose the folder it shows (`data\browser-extension` inside this folder; the path is already copied for you)
   - pin **Anti Data Broker form filler** to the toolbar
   
   The tool keeps it up to date, so you never load it again. No extension? Drag the **Fill this form** bookmark instead.
2. Press **Open Form**, then click the browser button. Your details go in, and the button knows which broker it is, even when the form is on another company's site. Anything left for you is outlined orange and listed in a small box.
   - If their reply names a form on a site the program does not know, it is shown next to their own link, with a warning. **Open Form** goes straight to it when all the program has of their own is a home page or privacy policy. Check that the page names the broker before you fill it in. If the only link found is their privacy policy or home page, the program says so.
   - If the form sits in a box from another site, the small box offers **Fill in the box from** that site. Your browser asks once if you allow it; after that, boxes from that site fill in like any other form. Allow it only for a form you want filled in. You can take it back on your browser's extensions page. Some boxes, such as Zapier's, can only be opened in a tab of their own: press **Open that box in a tab of its own**, then click the browser button there.
   - The email box gets the sending address, so their reply and any "confirm your email" land in the mailbox the tool reads.
   - The message, in the form's message box, is short: what you ask, your name, all your email addresses to search for, and where to reply. An address you keep out of forms is left out.
   - A form with no message box gets the address they know you by instead, so they can still find you. Its reply goes to that address.
3. Do the check, press their submit button, then press **Form Submitted**. The next form comes up. **Previous** and **Next** move through the list.
4. If their page says your data is **already deleted**, press **Data Deleted** instead. It records the form as submitted and closes the request. Some brokers do this on the spot and never email you. If they still send an email to confirm, the request opens again by itself.

A broker you asked by form that is silent when its time runs out comes back to **Forms** once, as it may have deleted your data without a word. The form tool says when you sent it. If their site lets you look yourself up, do that first: press **Data Deleted** if you are gone, or send the form in again.

A broker that finished your request also comes back to **Forms** when it is time to ask again (180 days, unless you change it in **Program settings**). The form tool says when you last asked, and opens the same form as last time.

The bookmark holds your name, emails, place and the request texts, and sends them nowhere. If browser sync is on, your bookmarks (this one included) are copied to your account like any other bookmark.

### Email Confirmation Tool

Some brokers email you a link, or a code to type in, to **confirm your email** before they act. The **Email Confirmation Tool** (press the Confirmations tile) takes you through them one at a time, newest first, as these links can expire:

1. It shows who the email came from, its subject and which website its link goes to. Press **Open Confirmation Link**; it opens in your own browser. The program never clicks these links itself.
2. Finish on their page. Some have one more button to press.
3. Come back and press **I Confirmed It**, or **Data Deleted** if their page says your data is deleted: that records both and closes the request. The next one comes up.

If you filled in two of their forms, such as an opt-out and a deletion, they may send an email for each. When each has a link of its own, the tool shows a button for each. Open them all before you press **I Confirmed It**.

If a receipt arrives together with the email to confirm, the confirmation stays on your list until you deal with it.

Some brokers send a link to **finish an opt-out** instead. It shows here too, marked "This finishes an opt-out, not a deletion", and your request stays open after you confirm.

If they want a word sent back, such as **CONFIRM**, the tool shows the word and the address to reply from. Send it yourself, then press **I Replied**.

If they sent a code, the tool shows the code instead. Type it into the page where you filled in their form, so keep that page open: codes often work for only 30 minutes. If it is too late, fill in their form again.

**View Email** opens the saved email. If its link goes anywhere but the broker's own website, or a service it uses for privacy forms or confirmations, the tool shows no link: open the email and check it yourself.

**Something's wrong...** has:
- **The link expired or doesn't work**: asks them again. A request you made by form goes back to Forms; a letter is written again and goes with the next send.
- **It wants my ID** (requests made by form): carries on in writing instead.
- **Send it by email instead**: type their privacy address.

### Message Tool

Some brokers answer in **their own portal** and only email you that a comment or message is waiting. The program cannot see what it says, so it asks you to read it. Press the **Messages to Read** tile:

1. Press **Open Their Portal**. If it emails you an access code, check your inbox in the dashboard: the code shows under **Confirmations**. Type it into the portal and press **I Used It**. Codes often work for only 15 minutes; one that has run out leaves that list at the next inbox check.
2. Read their message, and answer it there if they ask you something.
3. Come back and press what it said:
   - **They deleted my data** or **They have nothing on me** closes the request.
   - **They refuse** marks it **Refused to Delete**.
   - **They asked me something, and I answered** or **Still working on it** puts it back to waiting.
   - **They want one form per email** brings their form up once for each of your email addresses (see below).
   - **They closed it, ask again** starts over: their form goes back to **Forms**, or your letter is written again if you wrote to them by email. For any request made by form, **Manage** has the same: **Put Back in Forms**.

It stays under Messages to Read until you press one, and a later message brings it back. **View Email** opens the saved email. If its link goes anywhere but the broker's own website, or the privacy-form service it uses, no link is shown.

Some brokers can only look you up by something you never gave them: **where you work**, or **the advertising ID of your phone**. That would tell them something new about you, so the program never sends it. They show under Messages to Read too, and you decide:
   - **Send My Street Address**, **Send My Phone Number** or **Send My Ad ID** shows when they ask for it, you saved it, and you ticked **LETTERS** beside it. It writes a letter that gives them only that, to find and delete your records.
   - **Tell Them No** writes a letter that says so, and asks them to search with the details they have or to say they hold nothing on you. It goes with the next send.
   - **I Answered Them**: you replied to their email yourself. The request waits on them again.
   - **They Have Nothing on Me** closes it.
   - **They Refuse** shows if they ask again after you said no. It marks them **Refused to Delete**.

If a broker only deletes your data when you ask **from inside your account with them**, it shows under Messages to Read too. **Open Their Website**, log in, ask there, then press **They asked me something, and I answered**. If they do this for each of your email addresses, **Sent to** says which one it is about, and the request stays open until each is finished. For 60 days after a request closes, an email that asks you to log in or confirm opens it again.

### Brokers that want one form per email address

Most brokers look for all the addresses listed in your message. A few take only one address per form. The program sees this when their reply says so. You can also say it yourself: **It takes only one email** under **Something's wrong** in the form tool, **They want one form per email** in the Message Tool, or **Manage**, then **One Form per Email**.

Their form then comes up in **Forms** once for each address brokers know you by. The tool names the address to use, and the browser button fills in only that one. Press **Form Submitted** and the next address comes up. Each address keeps its own confirmation link and case number, and the request closes when every address has an answer. An address you use only for these requests gets no form of its own.

### When a form or address doesn't work

- **Found for you.** Each inbox check reads a few pages on brokers' own websites, each page once:
  - When a letter bounces, the broker goes to **Forms** if it has a form, and otherwise to **Can't Be Reached**, labeled **Checking Website**. The program also looks in their privacy policy for a privacy address and offers **Write again to** that address; the label is then **New Address Found**, and those come first in the list. It remembers every address that bounced and does not suggest one of those. If you said their form can't be used, it stays off your list.
  - If every known address bounced and there is no form you can use, the label is **Dead End**. There is nothing left for you to do. The program looks at its website again once a month, and puts it back on your list if it finds another address or form.
  - Each form waiting for you is read for anything that would stop you, and a warning shows with it: for residents of some states only, mentions an ID document, asks for your phone's advertising ID, or the page is gone.
- **Something's wrong...** on each form, pick what happened:
  - **The form doesn't work** or **Their site blocks me**: your request goes by email instead and says so.
  - **It wants my ID** or **It's not for my state**: the same, saying why.
  - If your letter to them bounced, each of these asks for another address first, and fills in the one found on their website, if any. A dead address is not written to again, unless you type it yourself: the program then tells you when it bounced.
  - If they have no email address on record, each asks for one from their website. If they give none, leave it empty: **It's not for my state** then marks them **Refused to Delete**, and the first two mark them **Can't Be Reached**. **It wants my ID** needs no address: with none, it is marked **Form wants ID**.
  - **They refuse to delete me**: for a site that turns you away, such as one that serves only states with a privacy law. The broker is marked **Refused to Delete**: it gets no more letters or reminders, its deadline is gone and it leaves Forms. If it ever does say your data is deleted, that is still recorded.
  - **I can't reach them at all**: for a broker whose website is gone, for example. It is marked **Can't Be Reached**.
  - **I'm not listed on their site**: closes the request. Undo it from User log if your listing turns up.
  - **Send it by email instead**: type their privacy address.

### Fixing a mistake

- **Manage**, on every row of the table, opens what you can do with that broker. It shows only what fits where things stand:
  - **Next step**: what is waiting on you, such as **Form Submitted** or **I Confirmed My Email**.
  - **Change status**: pick where the request really stands and press **Save Status**, even if it is closed. This sends nothing. If something was waiting to go to them, it is set aside unless you tick the box to still send it. For a request that waits on them, choose whether their deadline stays or starts again. Mail read before your change does not change it back; a new reply still counts.
  - **Form**: open it, put it back in **Forms** to fill in again, ask for one form per email, or check what it asks for.
  - **Correct form link**: paste the address of the right form. The program keeps yours, whatever their mail links to.
  - **Something's wrong**: what happened with their form or their link (see above).
  - **Their email**: **Save Address** corrects it without writing to them. **Write Again** writes your letter again.
  - **Case number**, and **Ignore** (or **Unignore**).
  - If each of your email addresses has its own form, pick the address at the top before you change the status or put the form back.
- **Refused to Delete** has its own box at the top, listing every broker you marked so (also under **Manage**, for any request), and every broker whose mail plainly says it will not act because of the state you live in. A broker that refuses twice gets a final notice; if 7 days go by after it is sent and nothing changed, it moves here from **Refused Twice** too. A broker that is **Overdue** gets one reminder; if 14 days go by after it is sent and your request is still not settled, it moves here as well. If that broker writes later after all, the request opens again by itself. If you say a form is not for your state, and they answer your letter by sending you to a form again, saying it a second time opens the opt-out page their emails link, if there is one. This may be the same form: if you cannot use it either, say so again, and it counts as refusing twice. Above the list, click **Filing a Complaint** to open it: it says where to complain, why, and what to include, with **Copy Your Request** for what you sent them; **Form wants ID** has it too. You file each complaint yourself: the program never does. To try one again, press **Manage**, then **Try Them Again**, or **Write Again** to send a new letter.
- **Can't Be Reached** also has its own box. The label by each broker says whether you can write again (**New Address Found**), the program still has to look (**Checking Website**) or nothing is left to try (**Dead End**). Open a broker's row to see which addresses were tried and when they bounced. If you find an address yourself, press **Manage**, then **Write Again**. One you marked yourself also has **Try Them Again**.
- **User log** holds your last 30 actions on requests (Submitted, Form demands ID, Form not for my state, I confirmed it, Ignore, Write again), newest first. Click **Your actions** to open it: it shows the latest 10, and **Show All** the rest. Click a name to find that request in the table.
- **Add new broker** adds a data broker that isn't on the lists: its name and, if you know them, its privacy email and website. With an email, the daily run writes to it; with only a website, it goes to your Forms. List updates never change or remove the ones you add, and it won't add one that is already on your list.
- **Ignored** is where you stop the program writing to a broker: pick its name and press **Ignore**. It gets no letters, its form stays out of the Form Submission Tool, and its replies are left alone: no status change, no answer, nothing logged or kept. If you unignore it, the next inbox check reads the replies that came meanwhile. Click **Brokers you ignore** to see them, with a button to **Unignore** each.
- **Undo** puts a request back exactly as it was before that click. It only works while nothing else has happened to the request since, such as a reply being read or an email going out, because undoing then would lose that. An email that really went can't be taken back.
- **Write Again**, under **Manage**, writes the deletion letter again. Type a new address first if the old one bounced or was wrong; it becomes the broker's address from then on. The letter goes out with the next send, and their time to answer starts again then.

### A reply from an address it doesn't know

**Link Unknown Sender** lists mail that names one of your requests or brokers but came from an address nothing ties to them. Press **View Email** to read the saved copy, then **It's theirs** or **Not theirs**. **It's theirs** reads the email again at once and moves the broker to the status it calls for. If the program can't tell what the email means, it says so and changes nothing.

### A reply the program missed

Some brokers answer from an address nothing ties to them. If you find such a reply in your mailbox:

1. On the dashboard, go to **Link Unknown Sender**.
2. Type the address the email came from, pick the broker, and press **Add**.

Mail from that one address then counts as that broker's, and your inbox is checked for it right away. Only mail that came after your letter, in a mailbox the program reads, can be found (through Thunderbird, the last 30 days). For a broker with a web form, it looks back to the day the form was put on your list, so a reply is found even if you press **Submitted** late or not at all. If that reply shows they got your form, it is marked submitted for you.

- Mail that isn't about a privacy request, such as an invoice, is listed for you and changes nothing. So is mail that fails your provider's checks that it really comes from that sender.
- **Senders you linked** lists these addresses. **Unlink** takes one back; replies already read stay as they are.

### Copies of everything

- Every letter, reminder and answer the tool writes is saved in the `outbox` folder of your data folder.
- Every broker reply it reads is saved whole in the `replies` folder, named by request and date (`req-1a2b3c4d-2026-12-15-....eml`; open it with any mail program). Replies you paste are saved as `.txt`. Each request also lists its replies: who wrote, when, the subject and what it said.
- On the dashboard, open a request: each line of its log about a letter or a reply has a **View** button that opens the saved email in your mail program. Replies saved but not named in the log are listed at the end of it.
- Replies read before copies were kept are fetched once more from your mailboxes, saved, and not acted on again. Through Thunderbird this happens over the next few days, while Thunderbird is open.

### App Password or Thunderbird

Any email address works, whatever its provider. For each one you choose how the program reaches it:

| | What it is | Marked (default) for |
|---|---|---|
| **App Password** | A code you make in that account's security settings. The program signs in by itself. | Gmail |
| **Mozilla Thunderbird Add-on** | Thunderbird, a free mail app, signs in with the provider's own window, and our add-on for it reads and sends. No app password needed. | Every other address |

The default is only a suggestion. Gmail is the only provider known to work with app passwords so far, but you can try one for any address. The program tests it first. If the test fails, it tells you, keeps whatever worked before, and offers Thunderbird. You can also try another password, or open **Server settings** if the servers the program knows are wrong or out of date: your provider's help pages list the right ones.

For an app password the program needs the provider's mail servers. It knows more than 150 kinds of address, listed below, and checks the domain's mail record for others. With your OK it also asks Thunderbird's public list of providers, which is sent only the domain. If nothing finds them, you can type the server names from your provider's help pages, or use Thunderbird, which finds them itself.

The program already knows the servers of these, so you only paste a password. It tells you where to find or make it:

| | Known |
|---|---|
| **Free mail** | Gmail, Yahoo, AOL, iCloud, Outlook.com and Hotmail, GMX, mail.com, Zoho, Yandex, Naver, Onet, Seznam |
| **Paid mail** | Fastmail, mailbox.org, Posteo, Runbox, Hushmail, StartMail, Mailfence |
| **USA and Canada** | AT&T (and SBC Global, BellSouth), Verizon, Xfinity (Comcast), Cox, Spectrum (Charter), Optimum, EarthLink, CenturyLink, Bell |
| **UK, Australia, New Zealand** | BT, Sky, Virgin Media, Telstra, Xtra |
| **Rest of Europe** | T-Online, Vodafone, Orange, Libero, Virgilio, Ziggo, KPN, Swisscom |
| **Your own domain at** | Google, Microsoft, Zoho, Fastmail, iCloud, IONOS, GoDaddy, Namecheap, Hostinger, Titan, DreamHost, Rackspace, Gandi, OVH, Migadu, Purelymail |

Knowing the servers does not mean that the provider accepts a password from this program. Only the test shows that:

- **Outlook.com, Hotmail, Live and MSN** normally refuse app passwords.
- Many **Yahoo** accounts no longer offer them.
- **Proton Mail** lets mail apps in only through its paid Bridge program, which you would add to Thunderbird.
- **Tuta** and **HEY** let no other mail program in at all, not even Thunderbird. Use another address for your letters.

To change it later, open **Your info and Settings** on the dashboard. Under **Your email addresses**, each address has its own box:

1. Choose how the program reaches it.
2. For an app password, type it and press **Test and save**. It is hidden while you type; tick **Show password** to see it.
3. When it says **It works**, it is saved. If it doesn't work, it says why, and nothing is changed.

The password is saved encrypted on this computer. The dashboard never shows it again, only that one is saved.

You can do the same from a command prompt in this folder:

```powershell
.\Setup.cmd mailbox
```

```powershell
.\Setup.cmd mailbox you@example.com app-password
```

```powershell
.\Setup.cmd mailbox you@example.com thunderbird
```

The first one lists your addresses and how each is reached.

### Your own mail server

You can use a mail server you or your company runs, instead of Gmail or another big provider. There are two ways:

- **Mozilla Thunderbird Add-on:** if the address already works in Thunderbird, choose this. Thunderbird handles all the server settings.
- **App Password:** the program signs in to your server by itself. Use the password of your mailbox, or an app password if your server has them.

For an app password, open **Your info and Settings** on the dashboard. In the box of your address, choose **App Password** and open **Server settings**:

| Setting | What it is | Usual |
|---|---|---|
| Reading (IMAP) server | The server that holds your mail. A name or an IP address | `imap.` and your domain |
| Reading port and encryption | How the program connects to it | 993 with `ssl`, or 143 with `starttls` |
| Sending (SMTP) server | The server your letters go out through | `smtp.` and your domain |
| Sending port and encryption | How the program connects to it | 587 with `starttls`, or 465 with `ssl` |
| Sign-in name | Only if your server wants something else than your email address | Your email address |
| Certificate file | Only if you made your server's certificate yourself: its `.crt`, `.cer` or `.pem` file | None |

Type the password and press **Test and save**. The program then signs in to both servers to test the settings. **It sends nothing.** You are ready when it says **It works**. If it doesn't, it says why and you can correct it. To change only the settings later, leave the password empty: the saved one is used.

`.\Setup.cmd mailbox you@example.com app-password` asks the same questions in a command prompt.

- It works for your [other addresses](#replies-at-your-other-addresses) too. Those are only read, so they have no sending server.
- The password is saved encrypted, like any app password. The program keeps its own copy of the certificate, so you can move or delete the file. Never give it the file with the server's private key.
- The certificate has to be for the server name you type.
- Mail is always encrypted. A server without encryption or without a password doesn't work.

### Replies at your other addresses

Forms give brokers the address they already know you by, so their replies often go there, not to the sending mailbox. Many ask you to **confirm your email** by clicking a link before they act.

Setup can read those addresses too, each with its own app password or through Thunderbird. It only looks: nothing is ever sent from those addresses, and nothing in them is moved, deleted or marked as read. It reads the inbox and the spam folder.

- A **"confirm your email"** reply shows under **Confirmations**. For three days after you open or submit a form, the program looks for this mail from any sender, as many brokers have another company run their form. It counts only when it names that broker. The [Email Confirmation Tool](#email-confirmation-tool) takes you through them. The program never clicks links itself. A link that goes somewhere other than the broker's own site, or the privacy-form service it uses, is not kept.
- A **"your data is deleted"** or **"we have nothing on you"** reply updates the request, as with letters.
- **Your email addresses**, in **Your info and Settings** on the dashboard, shows when each was last read, or what went wrong.

To add one later, press **+ New email** beside **Other email addresses**, in **Your info and Settings** on the dashboard, type it and press **Save my details**. Its own box then shows below, where you choose how it is read. To read one with an app password without adding it to your details, from a command prompt in this folder:

```powershell
.\Setup.cmd readers add you@example.com
```

### Addresses through Thunderbird

Every address you set to **Mozilla Thunderbird Add-on** is handled by **Thunderbird**, the free mail app from https://www.thunderbird.net. It works exactly as with an app password. Thunderbird signs in with the provider's own window, and the tool's **Anti Data Broker add-on** for Thunderbird does the rest:

- It shows the tool the sender and subject of the mail in those addresses' **Inbox and Junk** folders, and which letter a message answers, and hands over the messages the tool picks, as an inbox check in Gmail does. Replies are read exactly as Gmail replies are.
- While Thunderbird is open, new mail is also read by itself, within a minute or so.
- **Check inbox** and **Send** ask Thunderbird directly and act right away. Thunderbird is started, minimised, if it is closed.
- If the sending address is one of these, it also **sends your letters** from it, automatically, as the tool does with Gmail. One letter at a time, only the ones the tool hands it, and each is recorded with its message ID. Thunderbird asks you to agree to this once: on the page the add-on opens, press **Allow sending**. If Thunderbird closes halfway through a letter, the tool looks for it in your Sent folder before it sends it again.
- It never moves, deletes, flags or marks a message, and it talks only to the tool, on this computer. Nothing listens on the network.
- It needs Thunderbird 153 or later. An older Thunderbird keeps the add-on it has, which still works but is slower to start.

Thunderbird checks only the Inbox for new mail by itself, and some brokers' mail lands in Junk. So do this once for each address in Thunderbird:

1. Right-click its **Junk** folder (it may be called **Spam** or **Bulk**) and choose **Properties**.
2. Tick **When getting new messages for this account, always check this folder**, and press **OK**.

Setup (step 4) checks Thunderbird is installed, builds the add-on, and shows you how to add each address in Thunderbird and install the add-on from its file. It then waits for the add-on to connect. The daily run starts Thunderbird minimised when it is not open. Thunderbird has to be open for mail to be read and letters to go; the dashboard shows when the add-on last connected, and anything that went wrong.

Thunderbird can be connected to only one copy of the program in each Windows account. If another copy took it over, for example because you ran its Setup to try something, the dashboard says so. Under **Your info and Settings**, press **Connect Thunderbird to this copy**, then close Thunderbird and open it again.

To send yourself a test letter through Thunderbird:

```powershell
.\Setup.cmd tbtest
```

## Without a screen, or from another computer

The program can run on a Windows PC that has no screen, such as a small PC in a cupboard. You use the dashboard in the browser of the computer in front of you.

Two things to know first:

- **The daily run needs you to be signed in to Windows on that PC.** A locked screen is fine, and so is a Remote Desktop window you closed without signing out. After a restart, sign in once.
- **Use an app password.** Thunderbird needs a signed-in desktop too, so it is harder to look after without a screen.

### With Remote Desktop

This is the easiest way, but the PC needs Windows Pro. Connect to it and use the program as if you sat there. When you are done, close the Remote Desktop window. Don't sign out.

### With SSH

SSH is a safe way to sign in to another computer from a terminal. Here it also carries the dashboard to you.

**1. Turn on SSH on the PC that runs the program (once).** Open PowerShell there as administrator and run these, one at a time. [Microsoft's guide](https://learn.microsoft.com/windows-server/administration/openssh/openssh_install_firstuse) explains them:

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
```

```powershell
Start-Service sshd
```

```powershell
Set-Service -Name sshd -StartupType Automatic
```

**2. Start the dashboard from your own computer.** Run this as one line, with your own user name, the PC's name or address, and the folder the program is in:

```powershell
ssh -t -L 8123:127.0.0.1:8123 you@your-pc "C:\AntiDataBroker\python\python.exe C:\AntiDataBroker\app\anti_data_broker.py dashboard --port 8123 --no-browser"
```

Use your Windows password when it asks, not your PIN.

**3. Open the address it prints** in the browser on your own computer. It starts with `http://127.0.0.1:8123/`. Leave the terminal open while you use the dashboard. When you close its tab, it stops by itself after about 20 seconds.

**View Email** opens a window on the PC itself, where you can't see it. In **Your info and Settings**, set saved emails to open in the built-in reader.

**The browser button works this way too.** In the dashboard, click **Forms**, then **Put the extension on this computer**. Make a new folder, for example inside Documents, choose it and allow the page to write there. Then follow the steps it shows. You do this once. New forms and changed details reach the button by themselves while the dashboard is open, and the dashboard updates the button as well.

This way in is new, and nobody has tried it on many PCs yet. If something doesn't work, tell us with **Get help** in the dashboard.

If the dashboard says there is no app password although you saved one, check that you signed in with your Windows password. With an SSH key, Windows may not unlock saved passwords.

> **Keep the dashboard off the internet.** Don't open port 8123 in your firewall or router. The dashboard shows your personal details and can send mail as you.

### Without the dashboard

Every dashboard button is also a command. In a command prompt in the program's folder, this lists them all:

```powershell
.\python\python.exe .\app\anti_data_broker.py --help
```

These are the ones you need most:

| Command | What it does |
|---|---|
| `status` | Shows where everything stands |
| `daily --limit 40` | Does a whole daily run now: writes letters, sends them and reads replies |
| `inbox` | Reads new replies |
| `schedule 09:00 40` | Changes when the daily run starts, and the most new letters each time |

Only filling in brokers' web forms needs a browser.

## Uninstall

Double-click **Uninstall.cmd** in this folder. It asks first, then:

- stops the dashboard if it is open
- removes this copy's daily task and desktop shortcut (another copy of Anti Data Broker on this PC keeps its own)
- deletes the saved app password and the passwords for reading your other addresses
- stops Thunderbird starting this program

It then offers to delete the `data` folder: your details, requests, letters and the brokers' replies. That cannot be undone; say no to keep them.

Three things it cannot do for you:

- remove the Anti Data Broker add-on in Thunderbird (Add-ons and Themes) and the browser button (your browser's extensions page)
- revoke the app passwords in your email accounts' security settings
- delete the program itself: close the window, then delete this folder

`Setup.cmd remove` does the same without asking, and always keeps the `data` folder.

## Where it comes from

Anti Data Broker is a personal edition of the open-source project https://github.com/gary23w/f-ck_data_brokers (MIT license; see LICENSE).

## Updates

New versions come from the project's GitHub releases. In the dashboard:

- **Check for updates**, under Help and updates, gets the newest lists (brokers, and the other companies that may hold your data), then looks for a newer version of the program and installs it. Installing changes only the program: your details, letters and replies in the `data` folder are never touched, and the old program is kept in `data\updates` in case it is needed.
- **Update broker lists**, beside it, gets the newest lists only. The program stays as it is.
- **Auto update**, in Your info and Settings under Program settings, sets what the daily run does. On, it installs a newer version by itself. Off (the start), it only looks, and Status shows "Out of date!" when one is out.
- **Auto update - broker lists**, just below it, sets whether the daily run gets the newest broker lists first. Off, your lists stay as they are until you press **Update broker lists** or **Check for updates**.

**Get help**, in the same place, opens the project's [Issues page](https://github.com/mykull413/Anti-Data-Broker/issues) on GitHub, to report a problem or ask a question. The page is public, so leave out your personal details.

Every download is checked against the checksum published with it and refused if it does not match. After an update the dashboard shows **Restart the dashboard**; the daily run and Thunderbird's helper pick up the new version by themselves.

The Thunderbird add-on updates itself through Thunderbird, about once a day. If it is newer than the program, its page says so, and it reads and sends again within minutes of the program's update. The browser button reloads itself from its folder when you open the dashboard. Status shows each one under UPDATE STATUS.
