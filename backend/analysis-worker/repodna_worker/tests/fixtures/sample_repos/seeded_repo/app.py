# Entry point of the seeded sample.
from models.account import Account
from services.order_service import process_order
from utils.invoice import invoice_total
from utils.price import cart_total


def main():
    items = [{"price": 10, "qty": 2}]
    print(cart_total(items), invoice_total(items), Account(), process_order)
