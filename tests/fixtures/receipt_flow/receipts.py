RECEIPTS = []


def save(total_cents, transaction_id):
    receipt = {'id': len(RECEIPTS) + 1, 'total_cents': total_cents, 'transaction_id': transaction_id}
    RECEIPTS.append(receipt)
    return receipt
