"""Anti Data Broker

Data brokers collect your name, address and habits without asking, sell them to
strangers, and then act confused when you object. This tool makes them delete you.

No dependencies. Everything stays on your computer.

    python anti_data_broker.py          manual mode: a menu, no AI needed
    python anti_data_broker.py mcp      let your AI drive it over MCP
    python anti_data_broker.py auto     the whole routine in one go; schedule it
    python anti_data_broker.py --help   every command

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
  mcp_server, commands, menu, cli   the ways in: an AI, a menu, the command line
  prompts                           the console
"""

VERSION = '1.4.0'


def main(argv=None):
    """The command line. The launcher, anti_data_broker.py, calls this."""
    from .cli import main as run
    return run(argv)
