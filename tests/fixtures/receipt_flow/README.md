# Receipt Flow

Receipt Flow validates an order, calculates its total in integer cents, charges a
payment gateway, and stores a receipt. It rejects empty orders and non-positive
quantities. A declined payment returns a failure without storing a receipt.

The main entry point is `checkout.place_order`. Prices and quantities are passed
in by the caller. The in-memory gateway and receipt store are illustrative ports;
this repository does not include a real payment provider or an HTTP server.

`pricing.total_cents` calculates money using integer arithmetic. `gateway.charge`
accepts a test boolean to choose an approved or declined response. `receipts.save`
persists the successful receipt in memory. `reports.count_receipts` reads that
store to report how many successful receipts have been created.
