from pricing import total_cents
from gateway import charge
from receipts import save


def place_order(items, payment_approved=True):
    """Validate, price, charge, then store a receipt only after approval."""
    if not items:
        raise ValueError('An order must contain at least one item')
    total = total_cents(items)
    payment = charge(total, approved=payment_approved)
    if not payment['approved']:
        return {'status': 'declined', 'total_cents': total}
    receipt = save(total, payment['transaction_id'])
    return {'status': 'completed', 'receipt': receipt}
