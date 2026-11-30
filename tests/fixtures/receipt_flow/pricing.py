def total_cents(items):
    """Compute a total using integer unit prices and positive quantities."""
    total = 0
    for item in items:
        if item['quantity'] <= 0:
            raise ValueError('Quantity must be positive')
        if not isinstance(item['unit_cents'], int) or item['unit_cents'] < 0:
            raise ValueError('Price must be a non-negative integer number of cents')
        total += item['unit_cents'] * item['quantity']
    return total
