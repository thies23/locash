LOCash
===

## This project has been migrated to https://codeberg.org/thies23/locash !
** Please contribute over there! **

This mirror will receive updates for the time beeing.

Hacky local Strichlisten System for c3loc in Django.

Hastly written in Python with Django Framework

# Setup

- `git clone https://github.com/thies23/locash`
- `cd locash`
- `python3 -m venv .venv`
- `source .venv/bin/activate`
- `pip3 install -r requirements.txt`
- `python3 manage.py makemigrations shop`
- `python3 manage.py migrate`
- `python3 manage.py runserver`

## Create Django Admin User
- `python3 manage.py createsuperuser`

# Features
- Select User via ID / Scan User to login
- Select Product via EAN / Scan Product to buy
- Transfer Money between Users
- Top Up Account
- Withdraw money from Account
- Reverse transaction (and undo)


# Why LOCash?
This tool was written for c3loc the logistics team of CCC events.