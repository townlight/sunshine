# The request pile

Status: being built. Nothing here is in a release yet.

## The problem

Clerks get more open-records requests than they can read. Many come from
automated tools. A village may have one part-time clerk. A town of 100,000 may
have one clerk and a few assistants. Both need the same first help: get every
request into one list, see what is due first, handle repeats once, and see
early which requests cannot be answered as written.

## What this piece does

1. Reads requests from email messages, a read-only mailbox, or a list (CSV, XLSX).
2. Counts a due date for each request and lists what is due first.
3. Suggests which requests belong together.
4. Suggests which requests are too vague, and which ask for records this town
   does not keep.
5. Offers a letter for one request, from a standard text and saved facts. See
   [Draft answers](#draft-answers).
6. Offers a copy that was released before, when a person said that anyone may have it. See
   [Released copies again](#released-copies-again).

## What it never does

- It sends nothing. An import creates no notification of any kind.
- It decides nothing. Piles and marks are suggestions with a reason. A person
  confirms or dismisses each one. The request status never changes by itself.
- It drops nothing. Rows read = requests added + rows shown with a problem.
- It uses no AI unless the town turns it on. With the AI off, the same requests and the
  same town records always give the same result.
- It treats request text as untrusted data, never as an instruction.
- It never moves, marks, answers or deletes mail.

Approval of many requests at once is not part of this piece.

## Due dates

`date_received` holds when the request arrived. A rule file holds the law, with
a link. The town picks its rule once.

| Rule | Law | Days | Day 1 | Also |
|---|---|---|---|---|
| `co_cora` | C.R.S. 24-72-203(3)(b) | 3 working days (the law presumes this is reasonable) | first working day after receipt (C.R.S. 2-4-108(1)) | may be extended by at most 7 working days, only for listed reasons, with a written finding inside the 3 days |
| `co_criminal_justice` | C.R.S. 24-72-303(3) | 3 working days, to set a time to inspect records in use or in storage | first working day after receipt | no extension in that section |
| `ma_public_records` | M.G.L. c. 66 s. 10; 950 CMR 32.03(3), 32.06(2) | 10 business days | first business day after the receipt date; a request that arrives on a Saturday, Sunday, legal holiday, or a day the office is unexpectedly closed is received on the next business day | outside limit 25 business days when the town answered in writing within 10; later only by agreement or a supervisor's extension |

Where the law is silent, the default is the EARLIER date, because a town that
answers early breaks no law. Two town settings can make it later:

- `after_hours_cutoff` (default none): a request after this local time counts as
  received on the next working day.
- `count_only_open_weekdays` (default off): skip the weekdays on which the office
  is never open. The Massachusetts definition of a business day leaves out only
  weekends, legal holidays and unexpected closings.

Closed dates (snow day, power cut) are a list the clerk edits. Legal holidays
come from C.R.S. 24-11-101 and M.G.L. c. 4 s. 7 cl. 18: one that falls on a
Sunday moves to Monday; neither text moves a Saturday holiday.

A counted date is stored in `statutory_deadline`, with the words of the count in
`deadline_basis`. `deadline_reviewed_at` stays empty until a person checks it.

A person can confirm or correct the received date of an open request. Townlight keeps who did it
and when. The import row keeps the value of the import. The due date is counted again only if
Townlight counted it (an imported request) and no person set or checked it. Any other due date stays,
and the answer says so. The next refresh of piles and marks uses the new date.

## Piles

Two different things, never mixed on the screen:

- **Same request**: the same records, the same thing, the same period. One search
  answers all of them.
- **Same subject**: the same thing, but a different ask or period.

Joining two different requests is the costly error, because someone then gets a
wrong answer. When in doubt, the software does not join them.

### How repeats are found

Two requests are the same request when they share the thing, the period and the
papers. The words may differ, and a side remark ("I want to see who voted")
does not count. A conflict always wins, and no pile may hold one: another house
number, street, case number, name, board, project, phase, period, subject or kind of permit.

- **Part of a request is not the same request.** Body camera records alone do not
  join a request for the incident report, the arrest report and the camera records.
- **A long list stays apart** from a small request for one thing on that list.
- **Small spelling slips** are repaired for the comparison only. The clerk sees
  the text as it came.
- **A town record can tie a number to an address.** If a stored record says that
  parcel MB-0204 is 14 Merrowby Lane, a request with the number and a request
  with the address can join. The records must agree on one address. If the address
  has more numbers of the same kind, the requests must also name the day of the
  event. The **Why** line names the record.
- **A record that one department owns never makes a link**, because every Records
  user can read the **Why** line. It can only stop a link, when it shows that the
  address has another case.

**Limit.** The rules find copies, templates and small changes in the wording. It does not
find most repeats that people tell in their own words. In a made-up test set with
300 such requests, it found 2 of 295 pairs and joined no wrong ones.

### The local AI step (off until the town turns it on)

A Townlight administrator can turn on a local AI for this one job: to find people who
ask for the same records in their own words. Turning it on also starts the download.

- **Where it runs.** In the model program on the city's computer (`OLLAMA_BASE_URL`). In the
  Windows app that is always the same computer. No request text goes to another company.
- **The models.** `qwen3-embedding:0.6b` finds the nearest texts. `gemma4:e4b` reads two
  requests and answers a short question. Both are pinned by digest in
  `request_pile/ai/client.py`. If the downloaded model is another version, it is not used.
- **The questions.** Is this request clear? Do these two ask about the same thing? Would the
  same papers answer both? Is one only a part of the other? The words are in
  `request_pile/ai/prompts.py`. Request text goes in as data between marks.
- **The rules still win.** A hard conflict (another house number, case, year and so on) stops a
  pile, whatever the model says. One "yes" cannot chain many requests: the average answer of
  the whole pile counts. No clear answer never joins.
- **A person decides.** The step only suggests. Each such pile says that the local AI suggests
  it. The model never writes a reason, a letter or a date.
- **Saved answers.** Each answer is saved under a hash of the model and the question, without
  the request text. So the same requests give the same piles, and a restart continues where it
  stopped. After a full run, answers about closed requests are deleted.
- **A number and a record.** For a request that gives only a number, the model also reads a
  short piece of the town record with that number. A record that one department owns is never
  used for this.
- **Room for staff drafts.** After each use of another local model, this step rests for a
  minute. It also stops for a few seconds in each minute and lets its model go, because the
  model program cannot load another model while this one is always busy. So a draft can wait
  about a minute with a graphics card, and longer without one.
- **When the model fails.** The screen shows the problem, the piles stay, and the step tries
  again. An answer that the model did not give is never saved.
- **Off again.** Turning it off removes the AI piles nobody decided and brings back the rule
  piles. Piles that a person confirmed or dismissed stay.
- **Records.** Turning it on or off is in the audit log.

In a made-up test set with 338 requests, the step found 150 of 182 repeat pairs. The rules
alone found 4. In its piles, 6 of 130 requests were in the wrong pile. Another run gave 3 of
123, because the model does not always give the same answer. When fewer of the requests are
repeats, the wrong share is higher: up to about 9 of 100 in our earlier trial. So a person
must read each pile.

The first run for those 338 requests took about 2 hours 45 minutes with a 16 GB graphics card.
In our earlier trial, a 6 GB card needed 6 to 8 seconds for each question, so it takes longer.
Without a graphics card, one question took about 2 minutes, so a few hundred requests can take
days. After that, only new requests are read.

The worker is `request_pile/ai/runner.py`. It holds no database lock while the model works.
Its tests use a fake model program, so they need no model: `tests/test_request_pile_ai.py`.

The word lists are in `request_pile/words/`. The look-up runs when requests are
added, and uses the word index to read only the parts of records that name a code or an address
from an open request. If more than 20,000 parts match, it makes no link.

## Marks

- **Too vague**: the text names no record, thing or period that a clerk can search.
- **We do not keep this**: the ask matches the town's own list of records it does
  not keep. The town writes that list, with who does keep them. The software
  cannot know that a record does not exist. Only a search shows that.
- **A person must read this**: a scan, or a file with no readable text.

## Draft answers

Townlight fills a standard text with the facts of one request. A person reads the letter,
can edit it, and approves it with one press. That press counts for that one request only. No
route approves more than one request. Townlight sends no letter and closes nothing by itself.
This part uses no AI.

### Which letter is offered

The first kind that fits is offered. The clerk can choose another kind that fits.

| Kind | When |
|---|---|
| `copies` | there is a document, and every document has a release copy |
| `not_kept` | the request has a mark "we do not keep this", and Townlight found no words that may ask for more |
| `question` | a person confirmed the mark "too vague" |
| `acknowledgement` | the status is still "received" and no acknowledgement was saved before |

- **A person says that the `not_kept` letter covers the whole request.** The word lists cannot decide
  this: "email me the police reports" asks for no emails, and they do not know "drone logs". So
  the approval needs `asks_nothing_else: true`. Townlight saves who said it and when.
- The words that the town's list finds are taken out, and the rest is read again for record kinds,
  record families and papers. What is found is a warning (`more_words`, at most five). It stops
  nothing, but then Townlight does not pick `not_kept` by itself. The clerk can choose it.
- Two things still stop the `not_kept` letter: a person dismissed the mark for another record of the
  request, or the list of today finds a record that no mark names.
- A mark "a person must read this" stops the `not_kept` letter until a person dismisses it ("I read
  the file"). A confirmed mark still stops it: the file must still be read. So this kind can be
  dismissed after it was confirmed. The other marks stay as they were decided.
- The record and its keeper come from the town's list of today, not from the saved mark. If the
  list changed, the screen shows the words that the person confirmed and says that the list
  changed. If the record is no longer on the list, there is no letter.
- A guessed received date never goes into a letter. A text that uses `{received}` cannot be used for
  such a request until a person confirms or corrects the date (`POST /requests/{id}/received-date`).
  A text that uses `{due}` can also be used after a person set the due date.
- An acknowledgement never promises a due date that has passed. The line with `{due}` is left out then,
  and the screen says why.
- The words of a request never go into a letter. They never choose a field or give an order.
- A draft that a person or the local AI wrote stays on the screen. Only an approval replaces it.

### The texts

Four texts ship with the product (`BUILT_IN_TEXTS` in `request_pile/answers.py`). The town can
change each one. The fields are `{name}`, `{number}`, `{received}`, `{due}`, `{records}`,
`{keepers}`, `{missing}` and `{copies}`. A line with an empty field is left out with its
blank line, so put `{keepers}` on its own line. A letter never has two blank lines in a row. A value is filled in once and never read again for fields.

A confirmed pile with the relation "same request" can have its own wording. Each member still
gets its own name, number and dates, and its own approval. This wording can be of kind `copies`,
`not_kept` or `question`. An acknowledgement answers nothing, so a pile cannot have one.

### What an approval saves

`copies` and `not_kept` become the approved response of the request. For `not_kept` the same
press also confirms the mark. `question` becomes a request for more information, and
`acknowledgement` a message. These two are never the response, so they cannot close a request.

Each save adds one row to `request_letters`: the kind, the person, the time and hashes. It holds
no letter text. The audit log gets no letter text and no contact data from this step.

The approval names the words of the request that were on the screen (`words_sha256`, from the request
details). If the words are others now, the save is refused with 409 and the person must read the
request again. This counts for every kind.

The save is also refused with 409 when the draft, a fact, a copy or a standard text changed after the
person opened the letter. Letters are saved with LF line ends, so the approved text is the text that
the clerk copies. The order of locks is: pile, request, marks, audit. A save waits at most
10 seconds for each lock, because an import can hold the pile lock for a long time.

### Closing

The screen says what is missing before the approval. `before_close` in the answer lists each thing that a
person must still do before the request can close. It uses the same function as the release package
(`package_problems`), so both always agree. It does not stop the approval.

The checks for closing are the same as before, with these changes in `requests/artifacts.py`:

- **"We do not keep this" needs no release package**, because there is nothing to pack. This
  counts only when the newest saved letter is `not_kept`, a person said with that approval that the
  request asks for nothing else, its text is the approved response, and
  the request has no document, no release copy, no exemption decision or flag, and no mark
  "a person must read this" that nobody dismissed. An approval, an exported response and a named person are still needed.
- **The approval must be for the words of the request as they are now.** Townlight keeps a hash of
  the words with a `not_kept` letter. If someone changes the words later (only the web app can), a
  person must read the request and approve the letter again. A document that staff add still needs a package.
- **A new message from the requester stops nothing**, because Townlight cannot tell a "thank you" from
  a new wish. For every approved letter, also one from "Work on one request", the screen says: read it
  before you close the request. The line goes away when a person approves again.
- **An export and a package must hold the words of today.** Both files contain the words of the
  request. If the words change later, old files do not count, for every kind of letter and also for
  a response that was not written here. Files from before migration 034 count as before.
- **The file of each latest release copy must be there and unchanged.** The release package checks the
  size and the hash. If a file is gone or changed, a person must attach the release copy again.
- **The copies must be the approved ones.** If a copy or a document was added or changed after a
  `copies` letter was approved, the request cannot be marked as answered until a person approves the
  letter again. Then it needs a new export and a new package, because the old ones hold the old
  copies. For a request that has no letter from this part, the old checks stay as they were.
- **The received date must be the approved one.** If the text of the letter uses the received date and
  a person corrected that date later, a person must approve the letter again. This also counts for
  an edited letter. Only the day in town time counts, so the same day again needs no new approval.
  An edited letter that still has the old date, and not the new one, is refused.

- **A copy that is reused must still be offered to anyone.** See the next section.

## Released copies again

A second person often asks for the same records. A clerk can then attach the released copy of the
earlier answer with one press. The danger is a copy that was released to one person about that same
person. The program cannot know this. So a person decides, and the default is no.

### Who may have a copy

After a request is answered, a person can say for each released copy: `anyone`, `requester_only` or
`withdrawn` (with a reason). The answer, the person, the time and a version are in
`release_copy_reuse`. No row means that nobody said it, and then the copy is never offered. Old copies
get no row from the migration. Closing a request never asks for this answer.

A request with words such as "my" or "about me", or with the name of the requester in the request, the
title or the file name, gives a warning. Then `anyone` needs one more tick. A requester with only short names, such as "Bo Li", is found by the full name. **The warning is only a
hint.** When there is no warning, that proves nothing, and no text of the program may say so.

An answer changes nothing in the request, and each change is in the audit log. A `withdrawn` copy can be
offered again only with the tick.

### Which copies are offered

`verified_release` in `requests/reuse.py` is the only place that decides. The search, the attaching, the
file route and the closing all use it. All of this must be true:

- a person said `anyone` for this copy, and nobody said no for another copy with the same bytes. The
  "yes" can be saved before the other "no" is changed, but the offer waits for it;
- the request was answered, with a valid approval and a publication;
- a finished release package holds the hash of this copy, and it is the newest copy of its document;
- the document belongs to no department, and the two requests do not belong to different departments;
- the source of the document (Planning, Permitting, Inspections) is still public and unchanged;
- the file is not a note in place of a file, and a "redacted" copy is not the same file as the original;
- the file is not the original of a document that has, or had, a blacked-out copy in any request. A copy that
  is marked as blacked out, but has the same bytes as its own document, does not count here;
- no decision to black out parts or to keep something back counts for this file in its own request. See
  "May this copy leave?";
- no such decision counts for the same file in any other request either. A later `release` for that document in
  that other request frees the file again. **This rule is for offers only.** A request that already holds the
  copy keeps it, and its private page does not change: that requester has the file already.

If one is missing, the copy is not in the offers: no title, name, number, hash or reason. Only the count
`looked_at` can include its request, because the search counts each request that has the answer `anyone`
for a copy, before the full check. An attach
gets the same sentence for every such copy and for a number that does not exist.

### May this copy leave?

One function answers this: `may_leave` in `requests/reuse.py`. Approve, export, package, closing, the private page
and the offers all use it.

**The rule goes by the file, not by the title.** A decision against a document counts for the same bytes at every
place of that request: under a second title, or when the original of one document was attached by mistake as the
copy of another one. A copy with other bytes, such as a blacked-out copy, is not touched.

- A decision names its document in free words. Townlight is sure only when these words are exactly the title or
  the citation of one document, or the name that Townlight showed for it (capitals and signs do not count).
  **Otherwise the decision counts for every document of the request**, also when it was about a paper that is not
  in the list.
- `redact` (black out parts), and an unsure `exempt`, stop the whole request while it is open. `before_close` says
  it, and nobody can approve, export, package or mark it as answered. The clerk attaches a copy without the
  private parts, or saves a new decision.
- **`exempt` that names exactly one document keeps that document back whole.** Its file is then left out, and the
  rest of the answer can go. The letter does not list it, the package says "kept back, not in this answer", and it
  is not on the private page and not in the offers. The clerk reads this in the answer view, after saving the
  decision, and after each export. When the approval covered that file, the approval goes away, and a person must
  approve again. An export or a package from before does not count any more.
- **A later decision for the same document, or with the same words, takes the place of the earlier one.** The list
  and the audit log keep both.
- A later `release` that names exactly one document also answers all unsure decisions before it, for this one
  document, also in the check of the package. Another title of the same file needs its own `release`.
- When the words are the title of more than one document, a later `release` takes nothing back, because it can be
  about another one. The sentence for the clerk then has a name that works, such as "Plan (attached document 2)".
  A title over 200 characters gets such a short name too.
- **A reused copy follows the same rule in its new request.** Attaching an offer saves a decision by itself. That
  one speaks for the copy, also when it says "redact", because the first request blacked it out. Each later
  decision against that document stops the copy, also a blacked-out one.

An original that has a blacked-out copy in *another* request does not stop an open request. It never goes on
the private page and is never offered.

**Known limits.** A copy with other bytes still goes out when its document is kept back whole: Townlight cannot
see what is in it. When somebody attaches a cleared blacked-out copy as a document in another request and blacks out
more there, that copy goes out of the offers.

### How an earlier answer is found

- **By words.** The new request is compared with the newest 1,000 answered requests that have a copy for
  anyone. The rules are those of a same-request pile. The same subject is never enough. The answer says
  when there were more than 1,000.
- **By a pile.** A person confirmed that this request and an answered request ask for the same.

There is no search when the new request has words such as "my", is marked too vague, has a file that nobody
read, or has no text. This part uses no AI.

The earlier decisions are shown only when every document of that earlier request may be offered, because a
decision has no link to a document and could be about another one.

### What attaching does

It makes a new document from the **released** file, a copy row with `reused_from_id`, and a new decision in
the name of the person who pressed. A redacted copy needs the person's own reason. Nothing of the original
is copied: no path, no hash, no source data. The file is not stored twice. The bytes are checked first, and
the rules are checked again under the locks (pile, request, answer of the copy, audit).

The requester can read the title and the file name of the new document. So both are checked against the
number of the first request, the name of its requester and parts of the contact
(`names_first_request`). If the title may name one of them, the clerk must write a new title. If the file
name may do so, the new row gets the name `released-copy` with the ending of the file. This is a check of
words. It does not find a nickname, a spelling mistake or a hint, so the clerk must read the title. The
content of the file is not checked.

Attaching takes back an approval that was given without this copy. The older way to add a document on
"Work on one request" does not do this.

The new decision says "Same copy as released before". The requester can read it on the public status view
and in the files of the answer, so it does not name the earlier request. That number is in the audit entry
and in the answers for staff only.

`reused_from_id` always names the first copy, so one withdrawal stops every reuse. Attaching approves,
releases and closes nothing.

### When a copy is withdrawn later

- A request that holds the copy and is still open cannot be approved, exported, packaged or marked as
  answered, on each screen and in the web app. A file that was prepared before cannot be completed.
  `before_close` says why. The clerk attaches a newer copy to that document. A document cannot be taken out
  of a request on the native screen, so without a newer copy the clerk needs a new request.
- The same is true when a clerk attached the same file by hand, but only for `withdrawn`. An answer
  `requester_only` for another request does not stop a file that a clerk attached.
- Requests that were already answered stay as they are. The list of copies says how many hold this copy as
  the newest one, also those that were closed in the web app.
- A recording or file that is already on the city website stays there. This answer does not take it off.

## Many requests at once

A flood of requests must not stop the work. This counts for the website, the mailbox and the import of files.

- **Due dates and marks are saved first, a few requests at a time.** The piles are a step of their own. The
  settings row counts how often new requests came in (`piles_wanted`) and what the saved piles know
  (`piles_done`), so a stop at any place loses nothing.
- **An import into a list with at most 200 open requests (and 100,000 letters in them) is still all or
  nothing**, in one transaction. So is turning off the local AI. With more, the import works in steps: the
  requests, their due dates and their own marks are saved together, and the rest comes after that. An import
  that stopped in the piles is finished when a person adds the same import again, or by the next import.
- **When requests change again and again during the work**, an import and turning off the local AI try up to five
  times. If piles still wait after that, the answer says so in `message`, and `piles_wait` is true.
- The lock of the audit log is taken last, after the piles. Every other change in Townlight needs this lock.
- One text that Townlight cannot read stops nothing. It gets no suggestion, and the log names the number of the
  request in the database and the kind of the fault, without the words. This is not true for the local AI: there
  such a text gives a problem on the screen of the local AI.
- **The piles are calculated without a lock**, in a thread of their own. Then Townlight takes the lock, checks
  the requests again and saves. When a request was answered or changed in the meantime, each pile with it is left
  out as a whole, because it can be just the one that held the others together. Then the piles are calculated
  again. Older piles never take the place of newer ones.
- For the website the calculation can take longer than one round. It goes on between two rounds, and it rests
  after a cancel and when nobody asked for it for a minute. New piles come at most once a minute.
- Equal requests count as one with the weight of all. When very many requests stand on one shelf (the same
  place, person, code or kind of paper in the same period), letters that differ only in free words are taken as
  one letter, but only while one free word is in all of them that have any.

**What is not compared gets no pile. It never gets a wrong one.** These are the limits:

- A request with more than 150 names, places and codes, or more than 600 words in them, is compared with no
  other text. Only the same text again joins it. It gets no pile of the same subject. A shorter list would be
  wrong, because what is left out can be just what keeps two requests apart.
- On a shelf with more than 500 different requests each one is compared with its 200 nearest neighbours on both
  sides. One request is compared with at most 1,000 others.
- On such a shelf, letters with the same facts make at most five bundles that another letter can join. A letter
  that fits none of the first five stands alone and is compared like any other request.
- Of equal requests that the rules do not join, such as very vague ones, only the first 20 are compared.
- The joining of the pairs stops after 5,000,000 steps. The surest pairs come first.
- With more than 1,000 projects on one street, only the same project joins for "same subject". The **Why** line
  looks at 200 links at most.
- When requests name more than 5,000 codes or addresses, or when more than 20,000 parts of records match,
  Townlight does not look in the town's records which code belongs to which address. For one code in one part it
  reads the first five places.
- Spelling slips are repaired only in words of 5 to 40 letters.

Two older gaps are known and stay for now. A template word that all letters share, such as "Newsletter", can still
join two subjects. And a text that Townlight cannot read is not left out while it learns which names belong
together (`learn_links` in `piling.py`); no text is known that makes this step fail. A suggested pile always needs a
person.

**With the local AI on** the rules and their limits stay for new requests, until the AI has read them. The AI
has its own limits:

- It compares each request with the 12 nearest that nothing speaks against, out of the 150 nearest texts, and
  with those that a town record ties to it. After that it compares two requests that both match a third one,
  until a request matches 12 others.
- It reads the first 4,500 and the last 1,500 letters of a text that is longer than 6,000.
- For two groups it needs at most 40 answers and not one for each pair.
- **It does not know the limit of 150 names.** So the AI can suggest a pile with a request that the rules compare
  with no other text. Another house number, code, number or period still stops it, but not another person or
  project. As with each pile of the AI, a person must read it.

A person can still find such requests with the search and answer them one by one.

`GET /desktop/v1/records-state` holds every request, for the main screen. It reads them with a fixed number of
queries (`request_views` in `desktop_bridge/projection.py`), so its time does not grow with one query for each
request. Its size still grows with the requests. A document from Planning, Permitting or Inspections is still
checked one by one.

## Requests from the town website

The town website can take a records request. The website never calls this computer. Another program on
this computer fetches the commands from the website and calls four functions here. The requester sees one
private page, with a private link. This part is off until a person turns it on, and it uses no AI.

**The default is that nothing goes on the page.** The page shows the status, the date and the messages. The
answer and each file go there only after a named person ticked them for this one request.

### What comes in

`requests/website.py` has `create`, `read`, `reply` and `file_part`. Each one owns one transaction and gives
the result, or a `WebsiteError` with one code: `not-found`, `closed`, `gone` or `invalid`. A database fault goes
out as it is, so the command is not answered and comes again.

- A new request is a normal request in the normal pile. The received time is the time of the website, also
  when this computer was off for days. A time more than 5 minutes in the future is not used, and the timeline
  says so. The contact goes into `requester_contact`. `requester_email` stays empty, so no email is queued.
- The receipt and the change are one transaction. The same command again gives the saved result. A receipt
  holds no token, no words of the request and no message. After 90 days it goes away; the request itself
  still knows its command.
- A sign that the database cannot save (a zero byte or half a character) is taken out. A request is never
  lost for it.
- An answer of the requester changes no status, no approval and no version. "Answered you" in the list
  shows a request where the requester wrote after the last question. The next step of a person ends it.
- Due dates, marks and piles come after a batch (`sort_new_requests`). See "Many requests at once".
- Turning the website off stops new requests on the website. A request that the website already took still
  comes in, and old links still open.

### What goes out

The page is built from a short list and nothing else: number, one of six status words, dates, the notes of kind
`clarification`, messages that are not internal, and what a person put on the page. It never uses the
timeline, the public status texts, the basis of the date or the exported files.

**A clarification note is read by the requester, word for word.** It is the question of the town.

An answer or a file goes out only while all of this is true. It is checked for each view and for each part of
a file, and for a part once more under the locks after the reading:

- the link is the link of this request;
- a named person put it on this page, the end date is not reached, and nobody took it back;
- the request was marked as answered, and the approval still fits the text, the words, the received date and
  the copies;
- the answer is the exact text that was ticked, and the file has the ticked hash and size;
- the copy is the newest one of its document, stands in the finished release package, and its source is still
  public;
- nobody said "withdrawn" for this file, here or in another answer. A reused copy must still be for anyone;
- it is not the original of a document that has, or had, a blacked-out copy in any request;
- it is not marked as blacked out while it has the same bytes as its original;
- it is not the original of its own document, when a decision to black out parts or to keep something back counts
  for that document. See "When a decision speaks against the original". Without such a decision an original can
  go out, and the box says that it is the original;
- the bytes on the disk are those bytes. The part comes from the same reading that checks the whole file.

A file has at most 100 MiB and goes in parts of 4 MiB. A page holds at most 50 files.

### Take back

A person can take back the answer or a file at any time, also after closing, with a reason. The next part is
refused. The requester sees that something was taken back and when, but no name and no reason. The row stays.

When a person says "withdrawn" for a copy, Townlight takes the same file off every private page. A later "yes"
does not bring it back. A person must put it there again.

### The link

The token has 256 random bits. The database holds only its SHA-256. A person can make a new link when the
requester lost the old one. The new token is in that one answer only, and the old link opens nothing at once.
`request_web_closed_links` keeps the hash of the old token, so that the website can forget it too.

A request from the website is never found on the walk-up screen.

### After a restore of an older backup

**For city IT: a restored backup does not know what people did after it was made.** For the private pages this
is a risk for private papers:

- a link that a person replaced after the backup opens its page again;
- an answer or a file that a person took back after the backup is on the page again;
- a copy that a person withdrew after the backup can be offered and sent again.

So do this in this order:

1. **Before the restore, turn off the connection to the town website** (the program that fetches the commands).
   To turn off "Records requests from the website" is not enough: that stops only new requests, and old links
   still open.
2. Restore, and start Townlight without that connection.
3. Ask the records staff what they took back, withdrew or gave a new link since the time of the backup. If the
   database from before the restore can still be read, its audit log has it: look at the actions
   `withdraw-from-private-page`, `new-private-link` and `release-copy-reuse-set`.
4. Staff do each of these again, on the screen of each request.
5. **If nobody can say what was done**, make a new link for each request that has something on its page, and take
   back each file until a person looked at it again.
6. Only then turn the connection on. The website can send the commands of the last 30 days again. A request
   that is missing after the restore is then made again, and it can get another number.

### Limits

- "Taken back" does not reach a file that the requester already saved.
- Nothing checks that the person with the link is the requester. The link is the key.
- Nothing tells the requester that the answer is there. A person tells them.

## Where it lives

`backend/townlight_records/request_pile/`, served under `/desktop/v1/request-pile`
with the same access check as the other native Records routes. The private page has its
routes under `/desktop/v1/requests/{id}/website`. The Windows app is
the first screen. The list has its own paged query and does not load the full
Records state.
