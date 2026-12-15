"""python -m anti_data_broker"""
import sys

from .cli import main

sys.exit(main() or 0)
