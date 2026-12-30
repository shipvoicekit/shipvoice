# Transcript redaction: `shipvoice.redact`

Masks personal numbers, addresses, emails and names in a call transcript before you keep it. The redactor runs inside
your agent's process as WebAssembly, so it works anywhere `pip install` does: LiveKit Cloud, Railway, Render or your own
machine. It is written in [Blood](https://github.com/anomalyco/blood).

```bash
pip install "shipvoice[redact]"
```

```python
from shipvoice.redact import Turn
from shipvoice.redact.local import LocalRedactor

redactor = LocalRedactor()
done = await redactor.redact(
    [
        Turn("agent", "What is your SIN?"),
        Turn("caller", "zero four six, four five four, two eight six"),
    ],
    names=["John Doe"],
)
done.turns[1].text  # "[SIN]"
done.counts  # {"SIN": 1}
done.redactions  # [Redaction(turn=1, label="SIN", start=0, end=44)]
```

A redaction says where a mask went and what kind it is, never what it hid, so the report is safe to log.

## Redact every call when it ends

```python
from livekit.agents import AgentServer, JobContext

from shipvoice.redact import Redacted
from shipvoice.redact.livekit import redacted

server = AgentServer()


async def save(ctx: JobContext, transcript: Redacted) -> None:
    await db.save_transcript(ctx.room.name, transcript.text(), transcript.counts)


async def not_saved(ctx: JobContext, kind: str) -> None:
    await alerts.send(f"call {ctx.room.name}: transcript not saved ({kind})")


@server.rtc_session(
    agent_name="front-desk",
    on_session_end=redacted(save, names=["John Doe"], on_failure=not_saved),
)
async def entrypoint(ctx: JobContext) -> None: ...
```

LiveKit runs `on_session_end` after the session has closed, with five minutes to finish by default. The caller and agent
turns of the call's history go through the redactor and `save` gets only the masked text. If redaction fails, `save` is
not called: `on_failure` gets the kind of error and no text, and the log line names only that kind. The transcript is
then not kept, so use `on_failure` to know about it. `names` can be a function of `ctx`, read at the end of the call,
for a caller the agent only learned during it. `save`, `on_failure` and a `names` function must be module-level
functions, not lambdas: LiveKit pickles them to start each job's process.

This covers the transcript your own code keeps, read from `session.history`, wherever the agent and the media server
run, self-hosted ones included. `session.history` itself is not changed.

## What it masks

| Label | When |
| --- | --- |
| `SIN` | 9 digits near "SIN" or "social insurance", or 9 digits that pass the Luhn check and do not start with 0 or 8 |
| `CARD` | 13 to 19 digits that pass the Luhn check, or 12 to 19 digits near "card", "Visa" or "Mastercard" |
| `CARD_EXPIRY` | A month and year ("09/27", "oh nine twenty seven", "April 2029") after a question about a card's expiry, also as two answers ("April", then "2029") |
| `CVV` | 3 or 4 digits after "CVV" or "security code", or after "three digits on the back" once a card has come up |
| `DATE_OF_BIRTH` | A date after "date of birth", "birthday" or "born", written or spoken. Later dates stay, unless they repeat or correct it |
| `DRIVERS_LICENCE` | The letters and digits after "driver's licence", or a number in the Ontario or Quebec shape |
| `UCI` | 8 or 10 digits near "UCI", "client ID" or "IRCC" |
| `PASSPORT` | Two capital letters and 6 digits, written or spoken, or 6 to 9 digits near "passport" |
| `HEALTH_CARD` | 10 digits near "OHIP" or "health card" |
| `BANK_ACCOUNT` | 5 to 17 digits near "account", "transit" or "institution", and 3 or 4 right after "institution" or "transit" |
| `PHONE` | A valid North American number, 7 digits near "phone", and "area code 416 ... 555 0123" |
| `EMAIL` | Written, spoken as "john dot doe at example dot com", or half of each: "john.doe at example.com". A plain "john at example.com", or "john doe at example.com" with a space, only after an email came up |
| `POSTAL_CODE` | A Canadian postal code |
| `ADDRESS` | A number, a name and a street type ("416 Main Street, unit 5", "22B Baker Street", "77 rue Saint-Denis"), a PO box, or a number and a name after a question about an address. Also a street name heard as a plain word ("416 Min Street") |
| `NAME` | Each name you pass and each part of it 3 letters or longer, whole words only, ignoring case and accents. Also a full name heard slightly wrong ("John Dough", "Pria Raman") or spelled out ("D O E") |
| `NUMBER` | Any other run of 9 or more digits |

Speech to text writes numbers as words, so the redactor turns "zero", "oh", "double five", "four hundred sixteen" and
"for" or "to" between digits into digits first. It reads the clue words before and after each number, also in the turn
before, so "What is your UCI?" counts for the caller's answer.

A security code, an expiry, a date of birth and a driver's licence look like any other number, so they are masked only
as the answer to a question or next to their own clue. The first value of the right shape closes the question, and later
values are masked only if they repeat or correct it. "Do you know your CVV?", "uh, one second", "it's 123" is caught,
and "it costs 123 dollars" after that is not touched.

Fillers such as "uh", "um", "and" and "then", and short replies, may sit between the parts of a number. Such a number is
masked only when a clue word names it, so "zero four six, uh, four five four, um, two eight six" after "your SIN?" is
masked while "In 2019 and 2020 and 2021" and "open 9 to 5, then 10 to 4" stay as they are.

A number read over several turns of the same speaker is caught. When the number was asked for ("your SIN?", "card
number?") and the caller reads it in parts, a reply of up to 10 words from the other speaker between the parts does not
break it: "Okay", "Next?", "Okay, zero four six." The reply is kept, except digits in it that read the number back,
which are masked too. Otherwise digits never join across speakers.

A part may end with an aside: "zero four six I think", "hold on", "let me see". When the last group of a number is read
back within three turns, on its own ("286, thanks") or after "ending in", it is masked too.

Names match whole words, ignoring case, accents (also when stored as separate marks) and apostrophes: "José
García-López" also masks "JOSE GARCIA", "García" and "Lopez", and "O'Brien" masks "OBrien". Names in Chinese, Japanese,
Korean and Thai match inside longer text, since those scripts have no spaces. A part shorter than 3 letters is masked
only within the full name, so "Li Wu" masks "Li Wu" but not "Li" alone. A name that is also a common word ("Will May")
masks that word everywhere.

Speech to text also writes names wrong. With "John Doe" and "Priya Raman" passed in, "John Dough", "John Doar" and "Pria
Raman" are masked: every part must be there, start with a capital, and sound or look like the one you passed.

`LocalRedactor(keep_phones=True)` leaves phone numbers readable; `keep_emails`, `keep_postal`, `keep_addresses` and
`keep_unknown_numbers` do the same for theirs.

`LocalRedactor(tags=True)` writes `<redaction type="ssn"/>` instead of `[SIN]`, for a reader that expects tags. `counts`
and `redactions` keep the labels above.

| Label | Tag type |
| --- | --- |
| `SIN` | `ssn` |
| `CARD` | `credit_card` |
| `CARD_EXPIRY` | `credit_card_expiration` |
| `CVV` | `cvv` |
| `DATE_OF_BIRTH` | `dob` |
| `DRIVERS_LICENCE` | `driver_license` |
| `UCI` | `government_id` |
| `PASSPORT` | `passport_number` |
| `HEALTH_CARD` | `healthcare_number` |
| `BANK_ACCOUNT` | `bank_account` |
| `PHONE` | `phone_number` |
| `EMAIL` | `email_address` |
| `POSTAL_CODE` | `location_zip` |
| `ADDRESS` | `location_address` |
| `NAME` | `name` |
| `NUMBER` | `numerical_pii` |

## What it can and can't reach

The module imports three functions: read its input, write its output, and exit. `LocalRedactor` gives it those three and
nothing else, so it cannot open a file, a socket or a clock, and the transcript goes in and out through memory, never
through the disk. Each run is stopped after `timeout` seconds (30 by default) or if it asks for more than `max_memory`
(256 MB by default).

Blood checks this a second time when it builds the module: the package grants only standard input, output and arguments,
and Blood refuses to build it if any code reachable from `main` opens a socket, a file or a C function. CI builds the
module from `redact/` and fails if it differs from the one in the wheel.

It changes only what `save` receives. `session.history`, your own logs, call recordings and any transcript LiveKit Cloud
keeps are untouched.

## Speed

On a 4-core Linux machine: about 0.4 s to load the module once per process, then 4 ms for a short call and 17 ms for a
one-hour call of 1,864 turns. The module is 1.4 MB. A Python process that
loads it and redacts that call peaks at 88 MB, 60 MB of it for wasmtime and the module.

## Compared with other options

We ran the redactor and three open source tools on 22 short calls with 37 values to mask. We wrote the calls, with
made-up values, before writing the rules for expiry, security codes, dates of birth, licences and addresses. These are
the scores of each tool's first run. Every tool saw the whole call at once. A false mask is a masked piece of text that
is not personal.

| Tool | Caught | False masks | One-hour call | Memory |
| --- | --- | --- | --- | --- |
| `LocalRedactor` | 31 of 37 | 1 | 17 ms | 88 MB |
| GLiNER 0.2.21, `gliner_multi_pii-v1` | 30 of 37 | 7 | 23 s | 2.8 GB |
| Presidio 2.2.358, `en_core_web_lg` | 19 of 37 | 22 | 1.5 s | 972 MB |
| scrubadub 2.0.1 | 4 of 37 | 0 | 20 ms | 151 MB |

All ran on the CPU of the same machine. Presidio and scrubadub ran with their default settings, and GLiNER with 15
labels matching the kinds above and a threshold of 0.5. `LocalRedactor` got the names of two of the callers, as it would
from a CRM. City and country names counted as not personal, so masking "Canada" was a false mask. 18 of Presidio's 22
are dates and times, which it masks by default.

For the times, every tool got the one-hour call as one text, except GLiNER, which got it in 46 pieces that fit what its
model reads at once. They leave out loading: 0.4 s for this redactor, 1.7 s for Presidio and scrubadub, 10 s for GLiNER.
Memory is the peak of the whole Python process.

The set is small, it is ours, and it is Canadian, so expect other scores on your calls. We fixed the false mask and one
miss afterwards, so the redactor now scores 32 of 37 with none, but the first run is the fair number. Since 0.28 it also
masks a spelled out name, which makes 33.
The calls, the
script and what each tool printed are in [`redact/eval`](https://github.com/shipvoicekit/shipvoice/tree/main/redact/eval).

A second set, `misheard.json`, has 44 calls with 66 values written the way speech to text gets them wrong: misheard
streets and names, emails with spaces, numbers and dates given in parts. Version 0.27.1 caught 14 of the 66. The first
run of the new rules caught 64, with 7 false masks. After fixes it catches 65, with 5, as many as 0.27.1. We wrote these calls for exactly
the misses the new rules close, so read them as a check of those rules and not as a score to expect.

**Where this redactor does better**

- Numbers said as words. It was the only one to catch "five five five five, five five five five ..." as a card number.
- Canadian immigration (UCI) numbers and card security codes: it caught the UCI and one of two codes, the others none.
- Few false masks: prices, years, opening hours and appointment dates mostly stay readable. See Limits for when not.
- Size and speed next to the two model-based tools. It needs no model, no GPU and no network, so the transcript never
  leaves your process.

**Where the others do better**

- Names nobody passed in. Of 8 names, GLiNER found 7, Presidio 6 and this redactor 3. All 5 of its remaining misses are
  such names.
- Other languages. GLiNER's model is multilingual, and Presidio can be set up for other languages.
- Kinds this redactor does not know, such as medical conditions, organizations or IP addresses.

If you need names you do not have, run a tool that finds them after this one.

We did not run hosted services, so this table holds only what their own docs say:

| Option | What its docs say |
| --- | --- |
| [LiveKit Cloud](https://docs.livekit.io/testing/observability/pii-redaction/) | A language model cleans the transcript and audio stored in LiveKit Cloud, names included. Best effort, and not available with self-hosted media servers. It does not change `session.history` or what your own code stores |
| [Deepgram](https://developers.deepgram.com/docs/redaction) | Redacts during speech to text. Numbers in several languages; names, addresses and other kinds in English only |
| [Amazon Comprehend](https://docs.aws.amazon.com/comprehend/latest/dg/how-pii.html) | English and Spanish text, with names, addresses, expiry, CVV and the Canadian SIN and health number |
| [Google Sensitive Data Protection](https://docs.cloud.google.com/sensitive-data-protection/docs/infotypes-reference) | Names, addresses, dates of birth and seven Canadian kinds, the SIN among them |
| [Azure Language](https://learn.microsoft.com/en-us/azure/ai-services/language-service/personally-identifiable-information/language-support) | Has a mode for call transcripts, in English, French, German and Spanish, with more languages in preview |

Used as hosted services, each of these receives the call, which may be fine if that company already handles it.

## Limits

- It cannot catch everything. It finds the kinds above in English, with the clues above.
- It does not find names it was not given. Pass the caller and contact from your CRM.
- It reads English number words.
- Spellings beyond accents are not matched: "Müller" does not mask "Mueller", "Straße" does not mask "Strasse", and
  Vietnamese letters such as "Đặng" do not mask "Dang".
- Numbers with only a comma between them are read as one, because speech to text puts commas between the groups of a
  spoken number. "046 454 286, 416 555 0123" is masked whole as `NUMBER`, even with `keep_phones`.
- A number read in parts is missed when the reply between the parts is longer than 10 words, or when words other than a
  short aside follow the digits ("zero four six is the first part").
- A misheard name is missed when it is far from the one you passed ("Shivon" for "Siobhan"), when only one part of it was
  said, or when it is written without capitals.
- Near a clue, years and amounts joined by "and" or split by a short reply can be masked too: after "your passport?",
  "it expired in 2019 and 2021" becomes "it expired [PASSPORT]".
- A question that got no answer stays open for a while. If the caller will not give a date of birth, the next date they
  say can be masked, and a three-digit count after an unanswered "security code?" can be too.
- After "do you have a driver's licence?", "I got it in 2015 and 2020" is masked. For a few turns after an expiry, the
  same digits as a time ("see you at 12 27") are masked.
- Someone else with nearly the same full name is masked too: "Joan Doe" when you passed "John Doe". So are the letters
  of a short name in a list: "vitamins D, O, E".
- An email with a space in it is masked whole only after an email came up. The words right before it can be masked too:
  "email me, Friday morning works at example.com" loses "Friday morning works".
- A month on its own can be masked after a question about an expiry that got no answer, until another question is asked.
- Some provinces' licences start with letters from the holder's name. The letters can stay when the digits are masked.
- An address with no street type ("123 Main") is caught only after a question about an address. City names stay. A
  phrase such as "1200 Bay Street parking" is masked as an address.

To bring another redactor, write a `shipvoice.redact.Redactor`: one `redact` call.
