# Auditree Subscriptions (`xn_subscription`)

Subscriptions, licences and recurring bills: who is responsible, what they
cost, when they renew and who holds each seat. Phase 1 of the budget and
subscription system; the department budgets come later and will read
`xn.subscription` and `xn.subscription.payment` by department.

## How it works

1. A manager adds an item with a billing cycle, amount, next renewal date,
   department and the one person responsible. That person gets access to the
   app automatically and sees only their own items.
2. Reminders go out at 09:00 IST on weekdays, as one email per person plus a
   to-do on the item.
3. After paying, *Record Payment* stores the actual amount and the invoice,
   moves the renewal date one cycle on and closes the to-do. Switch off *This
   Is the Renewal* for an extra charge, such as a seat added mid-month.

## Reminders

| Billing cycle | Responsible person | Operations Manager |
|---|---|---|
| Quarterly, half-yearly, yearly | 30, 15 and 7 days before | from 7 days before |
| Monthly, every 2 months | 7 days before | 7 days before |
| Date passed, nothing recorded | next weekday, then weekly | same |

- Monthly items use 7 days only: with 30 and 15 they would never be out of
  reminder. *Reminder Days* can be changed per item.
- *Commitment Ends* (a yearly agreement billed monthly) has its own reminders
  at 30, 15 and 7 days.
- Items nobody is responsible for go to the Operations Manager.
- *Paused* items send no renewal or commitment reminders. If *Resume On* is
  set, the responsible person gets a reminder 7 days before (then weekly once
  it has passed) to resume the item or set it to Not Active. Nothing restarts
  by itself.
- *Not Active* items and items without a renewal date send nothing.
- Billing cycles run from monthly to every 3 years (`cycle` is the number of
  months).
- The last step sent is stored (`renewal_reminded`, `term_reminded`,
  `resume_reminded`), so a
  missed day is caught up and nothing is sent twice. Changing the date resets it.
- The Operations Manager and the sender are in Settings > Subscriptions.

## Costs

*Monthly Cost* is always in the company currency:

- usage-based items use the last recorded renewal;
- foreign currency items use the rate really paid on the last renewal, else
  the Odoo rate. With neither, the cost is 0, not 20 USD counted as 20 INR.

## Seats

Available = purchased - assigned. One active seat per account or device. The
employee is filled in from the work email. Archiving an employee does **not**
free their seats: IT does that with *Free Seat*. The filter *Held by People Who
Left* lists them.

## Access

| Role | Can |
|---|---|
| Responsible Person (automatic) | read and update their own items, manage their seats, record payments. Cannot create items, delete, or change the type, department or responsible person |
| Manager | everything |

Install gives Manager to the logins in `__init__.py`. No passwords, card or
bank details belong in any field.

## Importing

Use *Import records* on Subscriptions, then on Seats (columns
`subscription_id`, `account`, `note`). The responsible person is matched by
login. The first reminder run after an import mails every item already due, so
check the dates first.

To update existing items from Excel, export them *with the ID column* and
import the edited file back: rows with an ID update that record, rows without
one create a new record. Re-importing the original CSVs creates duplicates.

## Vendor

*Vendor Name* is free text: the name people know (Microsoft, Canva). *Billing
Company* is the contact named on the invoice, and lists companies only --
every employee and user also has a contact, and those used to fill the list.
17.0.1.1.0 filled Vendor Name for the records imported on 2026-12-04.

## Tests

`odoo-bin -d <copy> -u xn_subscription --test-enable --test-tags /xn_subscription --stop-after-init`
