"""Validate the identity and contact details used to add research assistants."""

import re


class AccountProblem(Exception):
    """A message the coordinator can act on."""


SHORT_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._-]*')
