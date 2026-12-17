"""Anti Data Broker

Data brokers collect your name, address and habits without asking, sell them to
strangers, and then act confused when you object. This tool makes them delete you.

No dependencies. Everything stays on your computer.

    anti-data-broker          manual mode: a menu, no AI needed
    anti-data-broker mcp      let your AI drive it over MCP
    anti-data-broker auto     the whole routine in one go; schedule it
    anti-data-broker --help   every command

From a download of the repository, `python anti_data_broker.py` runs the same thing.

What it does:
  1. Gets the list of registered data brokers from official public registries.
  2. Writes each one a proper legal deletion and opt-out letter, in your name.
  3. When a broker insists on its web form, gives you the form and what to paste.
  4. Reads their replies and tells you what the excuse means and what to answer.
  5. Chases the ones that go quiet, and tells you where to complain.

What it never does: send your ID, put your street address or phone in a letter unless you choose to, click their links,
get past a CAPTCHA for you, or believe a broker that says "we value your privacy".

How the code is laid out, from the bottom up:
  errors, clock, laws, addresses    plain building blocks
  storage, person, templates        your state file, your details, the letter text
  registry                          the broker list, from registries and reviewed reports
  outbound, records, pages          sending, each request's record, the send and forms pages
  formcheck, roster, replies        reading forms, your copy of the list, reading replies
  inbound, tracker                  reading your mailbox, each request from draft to done
  browser, persona                  driving a browser on your computer, and the made-up people it reads as
  mcp_server, commands, menu, cli   the ways in: an AI, a menu, the command line
  prompts, intro                    the console, and the agent on first launch
"""

VERSION = '1.0.0'
__version__ = VERSION


def main(argv=None):
    """The command line. Kept here so `anti_data_broker:main`, the entry point of every release before the package
    was split up, still works for packagers and scripts that name it."""
    from .cli import main as run
    return run(argv)
