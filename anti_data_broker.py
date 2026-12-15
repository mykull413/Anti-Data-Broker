#!/usr/bin/env python3
"""Run Anti Data Broker straight from a download of this repository:

    python anti_data_broker.py          the menu
    python anti_data_broker.py --help   every command

Installed with pip, the same thing is the command `anti-data-broker`. The code lives in src/anti_data_broker;
this file only points Python at it, so commands, MCP settings and schedules that name this file keep working."""
import importlib
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / 'src'

if (SOURCE / 'anti_data_broker' / 'cli.py').is_file():
    sys.path.insert(0, str(SOURCE))
else:
    # Downloaded on its own, without the src folder: use a copy installed with pip, if there is one. This file's
    # folder is first on the path, and there `anti_data_broker` would mean this very file, so it is taken off.
    sys.path[:] = [folder for folder in sys.path if Path(folder or '.').resolve() != SOURCE.parent]

if __name__ != '__main__':
    # Imported rather than run (`import anti_data_broker` in this folder): hand over the package itself.
    sys.modules.pop(__name__, None)
    sys.modules[__name__] = importlib.import_module('anti_data_broker')
else:
    try:
        from anti_data_broker import main
    except ImportError:
        sys.exit('The src folder that holds the tool is not next to this file, and no installed copy was found.\n'
                 'Download the whole repository (the green Code button, then Download ZIP),\n'
                 'or install it with:  pip install anti-data-broker')
    sys.exit(main() or 0)
