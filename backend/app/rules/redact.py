# redact.py
#
# Removes contact details from transcript text before it is shown: a recording can
# catch someone reading out a phone number or an email address, and they never agreed
# to it being stored or shown.
##

import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NUMBER_RUN = re.compile(r"(?<![\w-])\+?\d[\d ().-]{6,}\d(?![\w-])")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
MIN_DIGITS = 9                                  # a date such as 2026-03-14 has 8, a phone number more


def redact(text):
    """
    Helper method for hiding email addresses, and phone or card numbers, in a text.

    :param text: Any text
    :return: The text with each one replaced by a marker
    """
    text = EMAIL.sub("[email removed]", text)
    return NUMBER_RUN.sub(lambda m: "[number removed]" if looks_private(m.group()) else m.group(), text)


def looks_private(run):
    """
    Helper method for telling a phone or card number from a date and time, e.g. "2026-03-14 07".

    :param run: Digits with spaces, dashes, dots or brackets between them
    :return: True if it should be hidden
    """
    return sum(c.isdigit() for c in run) >= MIN_DIGITS and not DATE.search(run)

### EOF
