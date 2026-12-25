# BillSahi — demo script and judge Q&A

Everything below runs from the app that is already built and tested. Rehearse it twice; it takes
under three minutes.

---

## Before you present

```bash
cd billsahi
PYTHONPATH=backend python -m pytest backend/tests -q      # 234 passed — say this number out loud once
PYTHONPATH=backend python scripts/run_nepra_eval.py       # 9 of 9 reconstructed cases — our own tests, not NEPRA decisions
./run.sh                                                  # app on http://localhost:8000
```

Have a made-up sample bill PDF and a photo of one ready on the phone you will demo with.

---

## The three-minute demo

**0:00 — The hook (say it, do not read it)**
> "Every month, millions of households in Lahore pay an electricity bill they have no way to check. The
> rules that decide whether that bill is correct already exist — NEPRA wrote them, published them, and
> enforces them when someone complains. Almost nobody knows them. We built the thing that does."

**0:20 — Show the problem, not a slide**
Open the app. Say "this is a made-up sample bill", then tap the first sample: *34-day cycle, 212 units —
the slab cliff*.

**0:35 — The verdict card**
> "One late meter reading caused three problems on this bill. Possible overcharge: five thousand four
> hundred and twenty-four rupees."
Point at the three flags. Then open **How was this worked out?**
> "This is the part we would defend hardest. Every rupee is a line you can check with a calculator
> against the bill in your hand. The more expensive slab: nine hundred and thirty-nine. The wrong
> category: four thousand four hundred and eighty-five. The extra-day units, thirteen hundred and six
> rupees, belong on the next bill, so we show them separately and do not claim them."

**1:20 — Show a bill that is fine**
Tap the third sample: *A correct bill — nothing wrong*.
> "This matters as much as the other one. A tool that can only find violations is not a tool, it is an
> accusation. When the bill is right, we say so."

**1:40 — The complaint**
Go back, open the first bill, press **Write my complaint**. Show the Urdu tab, then the English tab.
> "It cites the clause. It sets out the evidence. It states the amount. It is ready for LESCO — and for
> NEPRA if LESCO does not fix it. We never send anything. That is always the household's choice."

**2:10 — The line that wins the room**
> "AI reads the bill. Rules make the decision. We deliberately keep the model out of the judgement. A
> language model is good at reading a blurry photo. It is not something a family should have to trust
> on whether they were cheated."

**2:30 — Close on proof, and on honesty**
> "234 automated tests pass. Nine of our test cases are reconstructed from patterns in NEPRA's published
> findings. We wrote them ourselves, so they show our rules work as intended. NEPRA has not validated
> this. Testing against actual published decisions is planned."

---

## If you have sixty seconds only

Upload the sample → verdict card → tap the Urdu complaint → *"AI reads the bill. Rules make the
decision."* → stop talking.

---

## Judge questions, and the answers that hold up

**"Is this legal advice?"**
No. It reports a possible violation of a named rule and shows the evidence, and every complaint it
produces says so in both languages. The household decides whether to send anything.

**"How do you know your rupee figure is right?"**
We do not claim it is exact, and the interface says "estimate" with the basis shown. Three things make
it defensible: rates come from a dated config file taken from the notified NEPRA schedule, never from
code; wherever the bill prints its own rates, adjustments and taxes we use the bill's numbers instead of
ours; and arrears and instalments are stripped out of both sides. Every line can be checked against the
printed bill with a calculator.

**"What if the AI misreads the bill?"**
Then the rules give the wrong answer, which is why the model is never allowed to be confident on its
own. Every field carries a confidence; anything below 0.75 goes back to the household to confirm, and
the report is marked provisional until they do. There is also a manual form — six numbers from the bill
— and every rule still runs with no AI at all.

**"Why not just let the LLM decide if the bill is wrong?"**
Because you cannot test it, cannot explain it, and cannot put it in front of NEPRA. Our engine is
deterministic: same bill, same verdict, same rupees, every time. That is what makes it evidence rather
than opinion.

**"Has NEPRA validated this?"**
No. We have nine test cases that we reconstructed from patterns in NEPRA's published findings, and our
rules give the expected result on all nine. That shows the rules work as we intended. It is not NEPRA
agreement or independent validation. Testing against actual published decisions is planned.

**"What about privacy? These are poor families' details."**
The bill is read in memory and never written to disk. Name, address, reference number and meter number
are masked in every report, and there is a test that fails the build if any of them appears in one. No
sign-up, no CNIC, no analytics. The unmasked details exist in exactly one place: the complaint the
household itself chooses to generate, because a complaint without a reference number cannot be filed.

**"LESCO will just ignore these complaints."**
Maybe individually. But a household can then take the same evidence to NEPRA, and the app drafts that
letter too. Complaints can matter: NEPRA held an inquiry after consumers complained of excessive and wrong
bills in July and August 2023 (source: <https://www.dawn.com/news/amp/1795120>). The scale argument is
that one rulebook covers every DISCO.

**"How does it make money / scale?"**
It does not need to make money to matter, but the path is clear: the Consumer Service Manual binds
every distribution company, so a new city is a new bill-layout adapter. Gas under OGRA has the same
slab problem. And the households that need this most are on WhatsApp, not app stores.

**"What stops someone using this to file false complaints?"**
The rules are the constraint. BillSahi only flags what is visible on the face of the bill — dates,
readings, printed category. It never alleges fraud, and a complaint that cites a
clause wrongly will fail at NEPRA, not succeed.

---

## Numbers you can say without hedging

* 234 automated tests, passing.
* 7 checks on every bill: 6 cite a named rule, and 1 (unusual rise) is our own warning.
* 9 reconstructed test cases, all giving the expected result. *Not NEPRA decisions or validation.*
* Target: upload to ready complaint in under one minute.

## Numbers from the proposal, to quote as context

* In July 2026, audit officials told a
  Public Accounts Committee panel that LESCO accounted for Rs 45bn of DISCO overbilling. Officials also
  said affected consumers had been refunded. Sources: <https://tribune.com.pk/story/2619943> and
  <https://www.thenews.pk/print/1427993>
* One unit past the 200-unit slab can take a bill from about Rs 2,330 to over Rs 8,000.
* 30 days is the legal maximum billing period; NEPRA found cycles of 30 to 40 days and more.

---

## If something breaks live

* No internet → the app still runs: PDF text layer, local OCR, or the manual form. Say so; it is a
  feature you built on purpose.
* The photo will not read → use a sample bill. Every sample is made up, internally consistent and generated from
  the same tariff config the engine uses.
* Someone disputes a number in the verdict → open **How was this worked out?** on the projector and read
  the lines. That is the whole design.
