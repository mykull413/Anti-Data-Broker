# The broker lists

[Back to the front page](../README.md)

Where the companies come from, and how to add or correct one. To add a broker just for yourself, use **Add new broker** in the dashboard: none of this is needed.

About 950 companies (over 1,900 entries, since many companies register in more than one state), from the official data broker registries of [California](https://cppa.ca.gov/data_broker_registry/), [Oregon](https://dfr.oregon.gov/business/licensing/data-broker-registry) and [Texas](https://texas-sos.appianportalsgov.com/data-broker-registry), plus reviewed reports of brokers on no registry. A company registered in more than one place is written to once. You can add any broker yourself from the dashboard.

To write only to the brokers on a registry, tick **Write to registered brokers only** in the dashboard, under Your info and Settings. It is off by default, because the reported brokers include many people-search sites. If you live outside the US, leave it off: the registries list the brokers that signed up with US states, not the ones where you live.

## Where the lists are kept

The lists are in [src/anti_data_broker/data](../src/anti_data_broker/data): `brokers.json` (the registries), `more_brokers.json` (reported brokers and corrections, such as dead addresses), `our_brokers.json` (the same, for the ones this project adds itself) and `platforms.json` (companies that are not data brokers, see below). Each daily run checks them here and downloads any that changed, so a fix reaches everyone the next day without a new release. Every list is checked against the checksum in `index.json` before it is used, and the copy that came with the program is kept if anything is wrong.

## Changing a list

To change a list, edit it, run `py anti_data_broker.py index-lists` to update `index.json`, and push both. To add a list of reported brokers or other companies, put the file beside the others, add it to `index.json` with its kind (`reported` or `platforms`), and run the same command.

`more_brokers.json` follows the list kept by the [original project](https://github.com/gary23w/f-ck_data_brokers). Once a week, the **Broker lists** job on GitHub compares the two. Changes that can only stop a letter go in by themselves: companies taken off, addresses that no longer work, and companies left out. New brokers and changed addresses wait in a pull request until someone here approves them. So put your own brokers and corrections in `our_brokers.json`, which the job never changes and which wins over the other list. To keep out a company from their list, add it there under `not_taken`, as `"Company name": "why"`.

## Companies that are not data brokers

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
