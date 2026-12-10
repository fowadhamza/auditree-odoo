# Auditree Partner Polls (`xn_partner_poll`)

Polls for the partners only. Everyone adds options, each partner ranks all of
them in secret, and the lowest total wins.

## Steps

1. **Draft** - only the person who started the poll sees it.
2. **Suggestions** - every partner adds options and can change their own. The
   person who started the poll can change any of them.
3. **Voting** - the options and the list of voters are locked. Each partner taps
   the options in order: the first gets 1, the next 2, and so on. Every option
   must be ranked. A vote can be changed until the poll closes.
4. **Closed** - automatically after the last vote, or with *Close Now* once at
   least 3 partners have voted. Lowest total wins; equal totals go to the option
   with more 1st places, otherwise it is a tie and the partners decide.

## Secrecy

- `xn.poll.vote` has a record rule without a group (own rows only), so it also
  applies to administrators. Nobody has write access; `xn_submit_ballot` saves.
- Totals are written only when the poll closes. Who has voted is visible, what
  they voted is not.
- At least 3 votes are needed: with 2, subtracting your own ranks from the
  totals shows the other person's.
- Emails hold a link only, no question or result, because copies stay in the
  shared mailbox Odoo sends from.
- Not covered: someone with access to the server or database, or a Settings
  administrator who changes the record rules.

## Access

Role *Partner* under Partner Polls. Install gives it to the logins in
`__init__.py`; the administrator does not get it.

Sender: `hr@auditree.com`, or system parameter `xn_partner_poll.email_from`.

## Tests

`odoo-bin -d <copy> -u xn_partner_poll --test-enable --test-tags /xn_partner_poll --stop-after-init`
