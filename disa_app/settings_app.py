# -*- coding: utf-8 -*-

import json, os


## general

README_URL = os.environ['DISA_DJ__README_URL']

MAINTENANCE_MODE = json.loads( os.environ['DISA_DJ__MAINTENANCE_MODE_JSON'] )

DENORMALIZED_JSON_URL = os.environ['DISA_DJ__DENORMALIZED_JSON_URL']
DENORMALIZED_JSON_PATH = os.environ['DISA_DJ__DENORMALIZED_JSON_PATH']

BROWSE_JSON_URL = os.environ['DISA_DJ__BROWSE_JSON_URL']


## db

DB_URL = os.environ['DISA_DJ__DATABASE_URL']


## auth

TEST_META_DCT = json.loads(os.environ.get('DISA_DJ__TEST_META_DCT_JSON', '{}'))

LOGIN_PROBLEM_EMAIL = os.environ['DISA_DJ__LOGIN_PROBLEM_EMAIL']


## basic-auth

BROWSE_USERPASS_LIST = json.loads( os.environ['DISA_DJ__BROWSE_USERPASS_JSON'] )
