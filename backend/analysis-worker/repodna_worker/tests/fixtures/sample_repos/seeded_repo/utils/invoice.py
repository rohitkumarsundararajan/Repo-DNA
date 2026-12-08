# Planted: duplicate function body.
def invoice_total(items):
    total = 0
    for item in items:
        if item["qty"] > 0 and item["price"] > 0:
            total += item["price"] * item["qty"]
    if total > 1000:
        total = total - total * 0.05
    return round(total, 2)
