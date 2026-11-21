# Phase 9 Post Brief: "What breaks in production"

For the content pipeline (one universal post body). Humanized.

## The angle
The demo works. Then a worker dies at the worst moment, someone hammers the public page,
and a job fails three times at 3 am. This phase is about the boring stuff that decides
whether an agent is a product.

## Points to make
- **Kill it mid step.** I made the worker die right after the model scored a CV, before
  the result was saved. On restart it scores again and saves once. Nothing half written,
  no second score.
- **The quiet one.** A call ends, and the server dies before moving the candidate on.
  Nothing would ever notice: the candidate waits forever. Now a sweep every ten minutes
  finds calls that ended without the candidate moving, and finishes the job. Exactly
  once.
- **Dead letters.** A job that fails every retry lands on a list with Retry and Dismiss,
  instead of disappearing into a log. Writing the test found a bug: retrying didn't save
  that it was retried, so you could retry twice.
- **Rate limits.** The apply page and the call page are public. Ten applications an hour
  per address, 120 call turns an hour per link. The turn limit is also a spending cap.
- **Every side effect has a key.** One test reads the database and checks that every
  email, call, turn, report and booking has a unique key, so a retry can't do it twice.
- **What it costs.** A new page shows model cost per stage and per booked interview, how
  often the recruiter agrees with the AI, and how often each guardrail fires.

## Call to action
"Follow for more": the last phase is letting strangers try it safely.
