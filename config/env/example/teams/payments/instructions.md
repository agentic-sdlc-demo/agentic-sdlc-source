Payments builds and runs the services that take, refund and settle card payments. Its systems are in PCI DSS
scope.

- Money is an integer amount in minor units with an ISO 4217 currency code (`amount_minor`, `currency`). Never use
  floating point for money.
- Every operation that moves money is idempotent: it takes an `Idempotency-Key` and returns the first result for a
  repeated key.
- Card data never leaves the tokenisation service. Other services hold only tokens and the last four digits; logs,
  traces, test data and documents never contain a full card number (PAN), CVV or expiry date.
- Ledger entries are append-only. A correction is a new reversing entry, never an update or delete.
- Name systems as the team does: "payments-service" (the API), "payments-gateway" (acquirer connections), "the
  ledger" (double-entry records).
- When a change touches card data, the ledger or settlement, say so at the top of what you write, and name the
  lead as the reviewer.
