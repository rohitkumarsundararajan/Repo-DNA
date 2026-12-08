# Planted: SQL injection (query built from input).
import psycopg2


def find_order(order_id):
    cursor = psycopg2.connect("dbname=shop").cursor()
    cursor.execute(f"SELECT * FROM orders WHERE id = '{order_id}'")
    return cursor.fetchone()
