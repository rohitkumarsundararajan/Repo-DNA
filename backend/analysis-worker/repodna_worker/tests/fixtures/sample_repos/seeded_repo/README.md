# Shop (seeded sample)

A small order service with problems planted on purpose, used to test RepoDNA.
Orders are stored in a MySQL database. The README says MySQL while
docker-compose.yml starts PostgreSQL: that mismatch is planted.

## Setup

Run `pip install -r requirements.txt`, then `python app.py`.

## API

GET /orders returns the list of orders.
