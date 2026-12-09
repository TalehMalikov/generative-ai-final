# redact.py
#
# Removes contact details from transcript text before it is shown: a recording can
# catch someone reading out a phone number or an email address, and they never agreed
# to it being stored or shown.
##

import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NUMBER_RUN = re.compile(r"(?<![\w-])\+?\d[\d ().-]{6,}\d(?![\w-])")
MIN_DIGITS = 9                                  # a date such as 2026-03-14 has 8, a phone number more


def redact(text):
    """
    Helper method for hiding email addresses, and phone or card numbers, in a text.

    :param text: Any text
    :return: The text with each one replaced by a marker
    """
    text = EMAIL.sub("[email removed]", text)
    return NUMBER_RUN.sub(lambda m: "[number removed]" if sum(c.isdigit() for c in m.group()) >= MIN_DIGITS
                          else m.group(), text)

### EOF
