# Writing a cold email that reads like a person wrote it

The reader is busy and did not ask for this email. They decide in about five seconds. The email works if it is short, clearly written for them alone, and easy to answer.

## Shape

1. Opening line: the specific detail about them. Start with them, not with you. No greeting filler after "Hi <first name>,".
2. One or two sentences: who the sender is and why that detail connects to them. Only facts from `profile/me.md` or the brief.
3. The ask: one question, small enough to answer in a line. "Would you have 15 minutes next week?" beats "I'd love to connect and learn more."
4. Sign-off: first name only. Gmail adds the signature.

## Limits

- Body 50 to 120 words. Shorter is better.
- Subject 2 to 6 words, lower case or sentence case, specific to them. No "Re:", no clickbait, no exclamation mark.
- Plain text. No bullets, bold, links unless the brief requires one, and then one at most.
- One ask. One idea.
- No em dashes or en dashes. Use commas and full stops.
- No emojis.

## Voice

- Write the way the sender would say it aloud to this person at an event.
- Use contractions. Vary sentence length. A short sentence after a long one is fine.
- Be concrete. "your post on pricing experiments" beats "your impressive work".
- Give one clear reason they are the right person to ask.
- Flattery reads as automation. State what you noticed and move on.
- Do not explain what the sender's company does in more than one clause.
- Do not apologise for writing. Do not thank them in advance.
- Match formality to the reader: a founder gets a looser note than a managing director.

## Phrases that mark an email as templated

`tools/lint_email.py` rejects these. The list is there so you understand the pattern, not so you swap in a synonym. If the sentence only exists to sound polite, cut it.

- "I hope this email finds you well", "I hope you're doing well"
- "I came across your profile", "I wanted to reach out", "My name is"
- "I was impressed by", "truly inspiring", "passionate about", "thrilled"
- "leverage", "synergy", "delve", "seamless", "cutting-edge", "unlock", "elevate"
- "pick your brain", "touch base", "circle back", "quick question"
- "Looking forward to hearing from you", "Don't hesitate to", "at your earliest convenience"
- "Moreover", "Furthermore", "Additionally"

## Honesty

- Every claim about the reader comes from a source you read this run.
- Every claim about the sender comes from the profile or brief.
- No invented mutual connections, no "saw you viewed", no fake urgency.
- For sales campaigns, end with a short line that makes it easy to say no, for example: "If this isn't relevant, tell me and I won't follow up."

## Examples

Networking, to a product lead:

```
Subject: your pricing page teardown

Hi Meera,

Your teardown of the three-tier pricing page changed how I think about anchor plans. The point about the middle tier doing the selling stuck with me.

I'm a second-year economics student building a small pricing experiment for a campus food app, and I'm stuck on how to pick a first test when traffic is low.

Would you be open to a 15 minute call sometime in the next two weeks? Happy to send the two options I'm weighing beforehand so it's quick.

Arjun
```

Sales, to an operations manager:

```
Subject: invoice matching at Northwind

Hi Daniel,

Saw Northwind is hiring two accounts payable clerks for the Leeds office. That usually means invoice matching is eating someone's week.

We built a tool that matches supplier invoices to purchase orders and flags only the ones that don't line up. A logistics firm your size cut manual checks from about 400 a week to 60.

Worth a 20 minute look next week? If it's not relevant, tell me and I won't follow up.

Priya
```

These show the shape. Do not copy their sentences. The figures in them are illustrations, not facts to reuse.
