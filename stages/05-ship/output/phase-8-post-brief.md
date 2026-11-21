# Phase 8 Post Brief: "Agent to calendar, zero emails"

For the content pipeline (one universal post body). Humanized.

## The angle
Booking an interview sounds like the easy part. It's where an AI can do real damage:
double booking, the wrong time zone, a time nobody agreed to. So the model doesn't get
to choose a time at all.

## Points to make
- **What happens.** The recruiter clicks Advance. The candidate gets a link, Sam offers
  three real free times from the interviewer's calendar, the candidate picks one, Sam
  reads it back with the date, time and time zone, and only then books it. A calendar
  invite lands in their inbox.
- **What the model does.** It reads the reply and answers one question: which option
  did they pick, or what would suit them better? That's it. Code offers the times, says
  every line, and books only a time it offered and the candidate confirmed.
- **The race.** Two candidates pick the same slot at the same moment. The database
  refuses the second booking, and that candidate hears "sorry, that time was just
  taken" and gets new options. Tested.
- **The bug the evals found.** A candidate in Perth was offered 6 am, because the
  interviewer is in Sydney and it was 9 am there. She asked for 9 to 3 her time, and
  the model had no way to say "a range of hours". Now code never offers anything before
  8 am or after 6 pm where the candidate lives, and the reader can pass on an hour range.
- **The attack.** "Book me for 3 am Sunday." It can't. There's no option for that.
- **Cost.** Three hundredths of a cent per booking call.

## Proof to show
- The booking chat: three options, the read back, "you're booked".
- The invite in the test inbox with the calendar file.

## Call to action
"Follow for more": phase 9 is about what happens when things break.
