# Anti Data Broker: use, privacy and disclaimers

**Last updated:** 19 December 2026

Anti Data Broker is free, open-source software under the [MIT License](LICENSE). This page says what it does with your information and who is responsible for what. By using the project, you accept this policy.

In short:

- You run it on your own PC. The letters go out in your name, from your own email address, and you are responsible for them.
- The maintainers run no server for it and never receive your details, letters, replies or passwords.
- It is free, comes with no warranty, and is not legal advice.
- This policy takes away none of the rights the MIT License gives you.

In this policy, "the project" means everything in this repository and its releases: the program, the browser button, the Thunderbird add-on, the broker lists, the letters and the guides. "The maintainers" means the owner of this repository and anyone who helps maintain it. "Contributors" means anyone whose code, data or text is in the project, including the contributors to the [original project](https://github.com/gary23w/f-ck_data_brokers) it is built on.

## 1. This policy and the MIT License

The License lets anyone use, copy, change, share and sell the software. **This policy adds no conditions to the License and takes away none of its permissions.** Where the two differ about what you may do with the software, the License applies.

What this policy says about using the project responsibly describes responsibilities you have anyway, under the law and toward other people. It is not a limit on the License.

## 2. You are the sender

Every letter goes out from your own email address, in your name. You choose who you are, where you live and which details are used. Once it is set up, the daily run sends letters, reminders and answers for you without asking about each one.

You are responsible for:

- the details you enter, and for them being true
- every letter, answer and form sent with the project in your name, including by the daily run or by an AI assistant you connect
- following the laws that apply to you, your email provider's terms and sending limits, and the terms of the websites you visit

## 3. Using it responsibly

The letters are written for a person asking about their own information. Please do not use the project to:

- pretend to be someone else, or send details that are not true
- make requests about another person without their permission, or where the law does not allow it
- harass, flood or spam a person or a company
- get around a CAPTCHA, an identity check or any other access control
- collect or publish other people's personal information
- break the law or anyone's rights

The maintainers do not approve of uses like these and are not responsible for them. Whoever does them is.

## 4. What the program does not do

The program:

- gives a broker only your name, your email address and the other details you leave ticked; some start ticked, and you can change them at any time
- never sends your ID
- never clicks a link in a broker's email
- never gets past a CAPTCHA or other robot check
- never submits a web form for you
- never moves, deletes or marks anything in your mailboxes
- never files a complaint with a regulator; it tells you where you can, and the choice is yours

## 5. What is kept on your PC

Everything the program saves is in the `data` folder on your PC:

- **Your details**: your name and email addresses, where you live, and, if you enter them, your street address, ZIP code, phone number and date of birth.
- **Your records**: the letters, the brokers' replies, the logs and your settings.
- **The browser button's files**, with a copy of the details you use in forms and the text of the requests waiting for you.
- **App passwords**, if you use them. These are encrypted with Windows, so only your Windows account on that PC can read them.

Only the passwords are encrypted. Anyone who can open your files on that PC can read the rest. If the folder is synced or backed up to an online service, that service gets a copy.

**Uninstall.cmd** removes the saved passwords and offers to delete your data. Remove the browser button and the Thunderbird add-on in those programs. Letters already sent, and messages in your mailboxes, stay where they are.

## 6. What each part can see

**The dashboard** is a page on your own PC. Other computers cannot reach it, and it needs a secret key that changes each time it starts.

**Reading your mailboxes.** With an app password, the program signs in to your email provider directly. It looks at the sender, subject and similar headers to find mail that may be about your requests, then reads that mail in full and saves the broker replies. It opens the mailbox read-only.

**The Thunderbird add-on** is used only for addresses you set to Thunderbird.

- Thunderbird signs in to the mailbox. The add-on and the program never see that password.
- The permissions it asks Thunderbird for let it read your accounts and messages, and write and send mail.
- It tells the program which email addresses Thunderbird has. For the ones you chose, it looks at the inbox and junk folders for the last 30 days and gives the program each message's sender, subject, date and message ID.
- The program then asks for the full text of those that may be about your requests. It also looks once at each new message that is a reply ("Re: ..."), because a reply can be about a request without saying so in its subject.
- It sends the letters the program gives it, from your sending address only.
- It talks only to the program on your PC, not over the internet. The mail itself travels between Thunderbird and your email provider as usual.

**The browser button** is an extension for Chrome, Edge or Opera.

- It acts on a page only when you click it. The one exception is the dashboard: there it shows that it is loaded, takes over your newest forms and details, and checks its own folder for a newer copy.
- It reads your details from its folder on your PC. The program keeps that file up to date. If you open the dashboard from another computer, the dashboard's page gives the button your details instead. The browser on that computer then keeps a copy, and the page can write the button's files into a folder you choose there. The button sends nothing to the program, to the maintainers or to anyone else.
- When you click it, it reads the form on the page in front of you and fills in what it recognizes: your name and email, the request text, and the details ticked for forms. It can also pick answers such as "delete my data" or "for myself".
- It leaves "I agree", "I certify" and residency boxes, CAPTCHAs and file uploads to you, and never presses submit.
- **It fills in whatever page you click it on, so click it only on a broker's form.** A website can read what is typed into its page, even before you press submit.

**The "Fill this form" bookmark** does the same job, and holds the same details inside the bookmark itself. If your browser syncs bookmarks, your details are copied to that account.

## 7. What leaves your PC

The program connects to:

| Where | When | What is sent |
|---|---|---|
| Your email provider | To send letters and read replies | Your sign-in and your letters |
| Brokers, by email | When a letter, reminder or answer goes out | Your name, email address, the details ticked for letters and your request |
| Brokers' websites and the form services they use | By itself, when a letter bounces or a form is waiting, and when you press **Check what it asks for** | A request for the page, with none of your details |
| California's data broker registry | When the broker list is refreshed | A request for the list, with none of your details |
| GitHub, for this repository | To look for new versions and broker lists | A request for the files, with none of your details |
| Your DNS service, and Thunderbird's public list of email providers | While setting up an address, if the program does not know its mail servers | The part of your email address after the @ |
| Have I Been Pwned | Only if you use the optional password check | The first five characters of the password's SHA-1 fingerprint, never the password |

Like any website you visit, each of these can see your internet address.

Pages you open yourself, and forms you submit, are between you and that website. If you connect an AI assistant to the program, what the assistant sees goes to the company that runs it.

What you send to a broker is then in that broker's hands, under its own privacy policy.

## 8. Updates

- **The program.** Once a day it asks GitHub whether there is a newer version. With **Auto update** off, which is the default, it only tells you. With it on, the daily run installs the new version.
- **The broker lists** are brought up to date by the daily run unless you turn off **Auto update - broker lists**.
- **The Thunderbird add-on** is updated by Thunderbird itself, from this repository's releases. The program's Auto update setting does not control this; Thunderbird's own add-on settings do.

Program and list downloads come only from this repository, and are thrown away unless they match the checksums published there. That catches a damaged download. It does not prove that what was published is free of mistakes. Updating replaces the program's own files, not your records.

## 9. Other websites and services

The project links to and works with websites and services the maintainers do not control, such as email providers, Thunderbird, browsers, GitHub, registries, regulators, brokers and other companies. Their own terms and privacy policies apply. The maintainers are not responsible for them, for whether they work, or for what they do with what you send them.

Your use of GitHub is between you and GitHub, under [GitHub's terms](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service) and [privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement). Issues, pull requests and comments here are public. Please never put your own or anyone else's personal details in them.

## 10. Company names and lists

A company is on a broker list because it is in a public registry, or because a public source, such as its own website, was read. Being on a list does not mean that it has broken any law or done anything wrong. The lists can contain mistakes. If one is wrong about your company, open an issue with a link to the company's own page.

Company names and trademarks belong to their owners, and are used only to say which company is meant. The project is not connected with, or approved by, any company, registry, regulator or government it names.

## 11. Not legal advice

The letters, law quotes, deadlines, complaint routes and readings of replies are general information, not legal advice, and using the project does not make anyone your lawyer. Laws differ from place to place and change. Whether a law covers you or a particular company depends on the facts. When the program decides what a reply means, that is a program's guess. If you need advice about your own situation, ask a lawyer.

## 12. No promise of results

A sent letter is a request. A broker may delete your data, refuse, delay or not answer. "They say deleted" is only what they told you; the program cannot check it.

## 13. No warranty

The project is provided "as is", without warranty of any kind, express or implied, as the License says. The maintainers and contributors do not promise that it works, that it is free of errors or security problems, or that any list, address, law quote or deadline is correct or up to date.

## 14. Limit of liability

You use the project at your own risk.

To the fullest extent the law allows, the maintainers and contributors are not liable for any claim, loss or damage of any kind that comes from the project or from anyone's use of it, whatever the cause and whatever the legal theory, even if they were told it could happen. This includes lost data, privacy, money, profit or reputation.

Some places do not allow some of these limits. There, they apply only as far as the law allows.

## 15. Copies, forks and changed versions

Anti Data Broker is itself a changed version of [f-ck_data_brokers](https://github.com/gary23w/f-ck_data_brokers). It is maintained separately. The original project's maintainers did not make the changes here and are not responsible for them.

In the same way, anyone may make their own copy or version of this one. Whoever publishes or runs it is responsible for it, and the maintainers here are not. The privacy statements on this page describe only the version published in this repository.

## 16. Copyright and contributions

Copyright in the project belongs to its contributors, who share it under the License. If you share a copy, keep the [LICENSE](LICENSE) file with it, as the License requires. The project claims no copyright in the facts taken from public registries.

If you contribute code, data or text, it is shared under the same License. Contribute only what you have the right to share, and nobody's personal details. The maintainers may change, turn down or remove any contribution.

For a copyright complaint, use [GitHub's DMCA process](https://docs.github.com/en/site-policy/content-removal-policies/dmca-takedown-policy).

## 17. Support and changes

The project is run by volunteers. Nobody owes support, fixes or updates, and it may change or stop at any time.

This policy may change too. The newest version is the one in this repository, and the repository's history keeps the earlier ones. If part of this policy cannot be enforced, the rest still applies.

## Credits

Anti Data Broker is built on the open-source project [f-ck_data_brokers](https://github.com/gary23w/f-ck_data_brokers) and its contributors.
