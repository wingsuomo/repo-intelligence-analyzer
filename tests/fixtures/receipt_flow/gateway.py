def charge(amount_cents, approved=True):
    """Illustrative payment adapter, not an external network request."""
    if not approved:
        return {'approved': False, 'transaction_id': None}
    return {'approved': True, 'transaction_id': 'demo-transaction'}
