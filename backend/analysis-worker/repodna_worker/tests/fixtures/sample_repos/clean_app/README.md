# Users (clean sample)

A small, tidy user service used to check that RepoDNA raises no false alarms.
It keeps users in PostgreSQL and has three layers: controller, service and
repository. Each layer only calls the one below it, and the logic is tested.

## Setup

Run `pip install -r requirements.txt`, then `python app.py`.

## API

GET /users/{id} returns one user.
