"""Time, in whole seconds, and calendar days as your computer's clock shows them."""

import time


DAY = 86400


def now():
    return int(time.time())


def day(stamp):
    # Your own time zone, not UTC: in UTC an evening in the Americas is already tomorrow, and the log said so.
    return time.strftime('%Y-%m-%d', time.localtime(stamp))
