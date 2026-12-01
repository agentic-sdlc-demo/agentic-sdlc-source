---
name: payments-pci-review
description: Check a payments design, plan or change against the team's card-data rules (PCI DSS scope, tokenisation, logging, retention). Load it when the work touches card data, payment flows or the ledger.
---

# Payments PCI review

Use this checklist when the work in front of you touches card data, a payment flow or the ledger. Report each item
as met, not met (with where and why), or not applicable.

## Card data

- Full card numbers (PAN), CVV and expiry dates stay inside the tokenisation service. Everything else holds tokens
  and at most the last four digits.
- No card data in logs, traces, error messages, analytics events, test fixtures or documents.
- Card data is never written to a queue, cache or file outside the tokenisation service.

## Scope

- The design or change says whether it is in PCI DSS scope, and which systems that brings into scope.
- A new system that receives card data is a scope change: flag it for the team lead before it goes further.

## Retention and access

- Payment records keep only what reconciliation and disputes need, for as long as the retention table says.
- Access to payment data goes through the payments service's authorisation: no direct database reads from other
  services.

## Answer

List the items that are not met first, each with its location and a suggested fix. Then say in one line whether
the work can go ahead.
