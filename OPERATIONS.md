# Autonomous operations in a simulated economy

Open [the replay](proof/operations.html) locally or regenerate it with `python3 -m civ.operations`. The command always creates throwaway ledgers. It has no production mode, login, worker, outbound connector or live database argument. It writes only an offline replay to `.state/operations.html`. It does not connect to the Mac scheduler.

## What the exercise tests

The existing market, routing, call accounting, award and settlement code runs with scripted bidders. Two owner businesses and an independent entrant can operate concurrently. One new service can start on days 1, 4 and 7. The fixture tries the unserved services in a fixed order. These launch decisions use no simulated acquisition cash. A separate simulated treasury pays for subsequent operations. Each service independently keeps working after launch without competing again for permission on every order.

The program compares offers, tests prices, makes fictional sales, reserves delivery capacity, performs numerical reconciliation against generated invoice data, delivers, invoices, collects or records losses, and reinvests available cash. All three sample services use the same narrow reconciliation function. The last four days clear outstanding work. The final outcome of each launch is settled once against its original award and checked against the cash ledger.

The operator can proceed on standard orders. Nonstandard scope goes to a separate queue. The simulation either provides a scripted confirmation the following day for five human minutes or lets the case expire after two days. Other business continues. This models a narrow handoff and does not prove that real humans can be contacted or can meet these deadlines.

## Starting assumptions

* Each run has 28 selling days, $180 starting capital, a $40 protected floor, a $120 daily spending cap, 12 offers and three deliveries per day. A new offer costs $3. Each accepted order reserves the full delivery cost. Unresolved scope requests also hold capacity.
* Service prices are $86, $62 and $110. Costs are $23, $16 and $29. The second price is 25% higher rounded down. Demand changes on day 15. Premium prices multiply the chance of an order by 0.79. These are invented conditions.
* Buyers are generated from a seed and a unique day and slot. Matched scenarios share these draws. Six percent of invoices are modeled as unpaid. A further six percent of collected payments are refunded. No taxes, overhead, legal analysis, human cost or inference expense are modeled.
* Net means collected cash less refunds, fulfillment and acquisition costs. The simulated operator ranks offers using recent mature net per offer, a small exploration bonus and a penalty for recent volume. An alternative rotates evenly. No ranking rule sees future outcomes.
* Each run is independent. The operator learns within a run. Nothing transfers into a personal ledger. There are no real model calls, customer interactions, external account changes or collection claims.

## Interpretation

Seven policies face the same 30 buyer sequences, seeds 101 through 130. The interactive trace uses seed 101. The independent adaptive operator beat equal rotation at fixed prices 24 times. Against equal rotation using both prices, it won 20 times. Adding up to fifteen minutes of simulated scope confirmations helped in 23 of the 30 paired runs. These outcomes depend on the assumed customers and on treating human attention as free within its limit.

The fixed-price adaptive operator was especially sensitive to using recent activity as a reason to stop selling. A separate test on seeds 201 through 230 kept the ranking rule and prices fixed while using only mature cohorts for the stop decision. The revision won 23 of 30 comparisons. Its worst result still lost $124. The dashboard keeps the original observations and this follow-up separate.

These checks exercise business mechanics and surface failure modes. Scripted entry, artificial price response, simplified delivery and immediate reinvestment limit what they establish about scale or profitability. A future test of autonomous business judgment would need blinded model decisions, realistic operating costs, and independent evidence of demand and fulfillment quality.

Run `python3 -m unittest tests.test_operations -v` for the offline invariant tests.
