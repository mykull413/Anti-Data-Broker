#!/usr/bin/env python3
"""Run Anti Data Broker straight from a download of this repository:

    python anti_data_broker.py          the menu
    python anti_data_broker.py --help   every command

The code lives in src/anti_data_broker; this file only points
Python at it, so commands, MCP settings and schedules that name this file keep working."""
import importlib
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / 'src'

if not (SOURCE / 'anti_data_broker' / 'cli.py').is_file():  # downloaded on its own
    sys.exit('The src folder that holds the tool is not next to this file.\n'
             'Download the whole repository (the green Code button, then Download ZIP).')
sys.path.insert(0, str(SOURCE))

if __name__ != '__main__':
    # Imported rather than run (`import anti_data_broker` in this folder): hand over the package itself.
    sys.modules.pop(__name__, None)
    sys.modules[__name__] = importlib.import_module('anti_data_broker')
else:
    from anti_data_broker import main
    sys.exit(main() or 0)
