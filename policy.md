# Anti Data Broker: use, privacy and disclaimers

Anti Data Broker is free, open-source software under the [MIT License](LICENSE). This page says plainly what it does with your information and who is responsible for what.

## It comes as it is

The software is provided "as is", with no warranty of any kind, as the License says. The people who make it are not responsible for anything that happens because you, or anyone else, uses it.

## It is not legal advice

The letters quote privacy laws as written, but nothing here is legal advice. Whether a law covers you or a particular company, and what a company must do, depends on the facts. If you need advice about your own situation, ask a lawyer.

## You are the sender

Every letter goes out from your own email address, in your name. You choose who you are, where you live and which details go in each letter, and you are responsible for them being true. Only make requests about yourself.

The tool writes and sends letters, reads replies and answers them. It never:

- sends a detail you did not tick, or your ID
- clicks a link in a broker's email
- gets past a CAPTCHA or other robot check
- moves, deletes or changes anything in your mailboxes
- files a complaint with a regulator; it tells you where you can, and the choice is yours

## Your data stays on your computer

Everything the tool saves (your details, letters, replies and logs) stays in the `data` folder on your PC. Saved passwords are encrypted with Windows, so only your Windows account on that PC can read them. The people who make Anti Data Broker never see any of it.

It connects only to:

- your own mailboxes, to send your letters and read replies
- the official data broker registries, for the broker list
- brokers' own websites, to read a privacy page or form
- this repository's GitHub releases, to check for updates
- this repository's broker lists, to keep your copy of them up to date
- Have I Been Pwned, only if you use the optional password check; only the first five characters of the password's SHA-1 fingerprint are sent, never the password

What you send to a broker is then in that broker's hands, under its own privacy policy.

## Updates

Auto update is off by default.

Once a day it asks this repository's GitHub releases whether there is a newer version. The request carries none of your details.

- **Auto update off** (default): looks and tells you when a newer version is out. The **Check for updates** button on the dashboard installs it when you choose, and gets the newest lists too.
- **Auto update on**: automatically installs newer versions when they become available, by itself.

An update comes only from this repository's releases, and is thrown away unless it matches the checksum published with it. It replaces only the program's own files; your `data` folder is never touched. Each update is published by this repository's owner.

## No promise of results

A sent letter is a request. Whether a broker deletes your data is up to the broker, and "they say deleted" is only what they told you.

## GitHub

Downloading, forking or opening issues on this repository is between you and GitHub, under GitHub's own terms. Please do not put your personal details in an issue.

## Credits

Anti Data Broker is built on the open-source project [f-ck_data_brokers](https://github.com/gary23w/f-ck_data_brokers) and its contributors.
