# Storm Desk decision log

Source: [Project specification v1.1](PROJECT_SPEC.md). Dates identify when decisions were recorded in this planning set. No implementation or assessment confirmation is implied. `TBD` marks choices that require confirmation or implementation evidence.

## 2026-12-12 planning record

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Preserve the original text and a strict, report-level export. Prepare DuckDB and search artifacts separately. | The assignment scores one record per ID. The original text remains available for evidence and search even when extraction is partial. Derived artifacts can be reproduced. | The assignment changes the export contract or a derived artifact uses a different source or version. |
| Use a validated LLM plan and deterministic dispatch, SQL, normalization, calculation, and formatting. | One planner can interpret paraphrases. The compiler accepts validated plans and binds filter values. LangGraph is proposed, with plain Python dispatch as the timebox fallback. | A pilot shows an orchestration blocker or recurring plan errors. |
| Filter before retrieval. Start with BM25 as the fallback, then add local embeddings and RRF if time permits. | Exact metadata reduces the eligible cohort. Ranked results can support qualitative claims while arithmetic uses the entire eligible structured cohort. | Retrieval evaluation shows missed relevant reports or embedding input limits require chunking. |
| Use a local coordinate grid and no external geographic services. | The map shows only supplied positions and complies with the source boundary. Without coordinates, the table remains the way to inspect a report. | Superseded in part by issue #26: the map now draws bundled outlines. |
| Use distinct model identities for the app, benchmark generation, and evaluation. | Independent audit helps identify unsupported labels. A frozen model-audited sample is silver-standard evidence and may still carry correlated errors. | A pilot shows throughput or free-model constraints, or the assessment timebox leaves evaluation incomplete. |
| Use the workspace-standard `tech-stack.md` and `ui-ux-wireframes.md` as the maintained files. | `techstack.md` and `wireframe.md` are entry points to the same documents, so the requested filenames work without duplicate specifications. | The project naming convention changes. |

## 2026-12-12 source and record contracts (issue #2)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Fail the whole CSV load on the first invalid required field. Only coordinates degrade to null. | The export must cover every input ID, so a skipped row would hide a coverage gap. | The supplied CSV changes and has rows that cannot be repaired. |
| Store the three decimal measurements as JSON numbers (`float`) in `StormRecord`. | Pydantic serializes `Decimal` as a JSON string. Keep `Decimal` for normalization arithmetic and convert the final value when building the record. | D-05 sets an export precision. |
| Check sentence count with a small abbreviation list. | It needs no dependency. A summary whose first sentence ends in an abbreviation can pass as one sentence. An unlisted abbreviation before a capital or digit can be rejected. | The extraction pilot shows either error. |
| Accept repeated categories in `damaged`. | The assignment does not state whether two quotes for one category are allowed. Deduplication belongs to normalization. | The grader's expectation is confirmed. |

## 2026-12-12 extraction and normalization (issue #3)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Refuse Ollama models that run remotely, and any server address that is not loopback. | Ollama serves cloud models through the same local address. One would send supplied narratives to another host. | Settled for OpenRouter in the issue #16 decisions. Still applies to Ollama. |
| Checkpoint raw replies and assess them again on every run. | A stored result cannot hide an edit, an interruption or an outdated rule. Rule changes after the pilot do not repeat slow inference. Assessment takes milliseconds. | Assessment becomes expensive. |
| Hash the prompt and response schema for their versions. | An edit cannot keep an old version by mistake. A wording change retires every checkpoint. | Cosmetic prompt edits become costly. |
| One invalid candidate leaves its field null, apart from `damaged`. | The rejected candidate could be the true maximum or a conflicting count. This lowers coverage when a model misquotes. | The pilot shows many fields lost this way. |
| Scan the narrative for stated values that the model did not list. | A missed value would otherwise be exported as absent, or a smaller one as the maximum. The scan uses fixed patterns and can cost an extra correction. | The pilot shows false alarms or misses. |
| Correct only the fields with open problems. | In a local trial with a synthetic report, a full correction lost an event type that was right the first time, and each reply took about 150 seconds. Passed fields are not reconsidered, even if a correction would improve them. | The pilot shows passed fields that need a second look. |
| Ask for review, and do not reject, when an event or asset quote lacks a direct keyword. | Keyword lists are incomplete, so a miss does not prove a wrong label. | The independent audit supplies better labels. |
| Replace an invalid summary with one verbatim source sentence, flagged as failed. | A long or ungrounded summary should not discard validated fields. The record fails if no source sentence meets the limit. | The pilot shows frequent fallbacks. |

These rules settle details that the assignment leaves open. They are provisional unless marked as confirmed. The owner's confirmation does not establish the grader's expectation.

| ID | Case | Provisional rule |
| --- | --- | --- |
| D-12 | Lower bounds, such as `greater than 210 mph`, `at least 10 injuries` or `larger than a golf ball` | Export the stated number and note the bound. A value stated only as an upper limit, such as `below 10 mph`, is not exported. |
| D-13 | Several counts or dollar amounts | Use an amount whose quote says it is a total. Otherwise different amounts are ambiguous, and nothing is summed. Equal nonzero amounts in one sentence are also ambiguous. Equal amounts in different sentences count as one fact and ask for review. |
| D-14 | One death described without a number | Confirmed by the project owner on 2026-12-12. One clearly described person who died counts as 1. Counts newly supported by this rule, including `the guide died` and `he was pronounced dead`, are flagged for review. Vague, plural, denied, or uncertain wording stays ambiguous. Existing injury count rules still apply. |
| D-15 | Partial denials, such as `no serious injuries` | Ambiguous, not zero. |
| D-16 | Several EF ratings | Export the one rating whose nearby wording rates the tornado, such as `EF-4 tornado` or `rated EF-4`. Otherwise ambiguous. A single distinct rating is accepted from any wording. |
| D-17 | An unsupported hail size beside a known one | Confirmed by the project owner on 2026-12-12. Export the largest size that can be converted, ask for review, and keep the unsupported wording internally. This replaces the earlier null, which discarded real measurements such as 3.25 inches beside `ping pongs`. The maximum stays null if the text itself shows larger hail: the unsupported size tops a range that starts at or above the known maximum, as in `quarter to half dollar`, or the text calls it the largest. An explicit `largest` statement or an equivalent in parentheses settles the value without review. An exported value may still be below the true maximum. Wind in other units keeps the null rule. |
| D-18 | Costs other than damage, such as firefighting or debris removal | Not property damage. Repair and replacement costs count as damage. `No damage` does not mean zero dollars. |
| D-19 | Hail fractions | `quarter inch` is 0.25. `quarter` without a unit is the coin, 1.00. |

## 2026-12-12 export and prepared artifacts (issue #4)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Publish only if all 300 reports have a usable record. Export partial records and disclose them. | A failed or pending report has no valid line, so the export would miss an ID. A partial record is valid and holds nulls for unresolved fields. | The assignment allows missing lines. |
| Use one validation path for a new run and an existing export. | The exact bytes that get published are checked, and the app data can be rebuilt without a model. | The export contract changes. |
| Write each build under a new name and switch with a manifest written last. | Several files cannot be replaced in one step. Hashes of the inputs and outputs turn an interruption into a refusal, not mixed data. Windows also cannot replace a DuckDB file that a running app holds open. | The artifacts fit in one file. |
| Lock preparation with an exclusive SQLite transaction on an empty file. | Cleanup or publication by a second process could otherwise remove or mix builds. SQLite is in the standard library, locks the same way on Windows and POSIX, waits with a timeout, and loses the lock when its process dies. A file that only marks presence would stay behind after a crash. | The directory moves to a network drive, where file locks can be unreliable. |
| Include a hash of the store and search code in the manifest. | An edited tokenizer or table cannot be used with old files. Any edit to those modules needs a rebuild, which takes seconds. | Rebuilding becomes slow. |
| Implement BM25 in Python without `rank-bm25`. | The corpus has 300 short texts. The package adds NumPy, gives common terms a zero or adjusted weight, and has no filter. The index is readable JSON, with no pickle. Plural folding and EF forms are the only term rules. | Retrieval evaluation shows misses, or embeddings are added. |
| Score with statistics from the whole corpus and filter before the limit. | A filter cannot change a score or push eligible reports out of the top results. An ID outside the index is an error. | Ranking within small cohorts proves poor. |
| Store decimals as `DECIMAL(18, 6)` and `damaged` as a list of categories. | Sums and ties are exact. The list supports category filters without repeated rows, and its quotes stay in `field_evidence`. | D-05 sets a precision. |
| Leave `extraction_status` null when no audit entry matches the record. | An export without its audit can be prepared, but nothing known about its extraction may be invented. | The audit becomes part of the submission. |
| Omit `extracted_at`. | Checkpoints record no time, and adding one now would leave earlier replies without it. | Processing time is needed for evaluation. |

## 2026-12-12 question workflow (issue #5)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Dispatch routes in plain Python, not LangGraph. | The flow has one branch and one bounded repair per model call. The specification allows this fallback. | A route needs several dependent model steps. |
| Implement hybrid. It is required for submission. | It reuses the analytical and reading steps, and §16.1 lists it. The owner settled the open priority (D-02) on 2026-12-13. | Never. |
| Let the planner copy measurements as written and convert them in Python. | A model must not do arithmetic. `60 knots` and `golf ball` in a question get the same conversion as in a report. A filter value must equal one that the question states after the same conversion. The 7B model turned `golf ball` into a number on its own, and could as easily invent one. A comparison without an authorized size leads to a clarification. | The assignment authorizes more sizes. |
| Check the plan against plain conditions in the question: measurement and its direction, state, period, report ID, rating, and the group of a percentage. | In a live test the 7B model dropped `over 50 knots`, and the app counted all reports. Review then showed that a condition could also appear in the wrong month, direction or denominator. Fixed patterns miss some phrasings, so the filters are also shown under the answer. | Evaluation shows other dropped conditions or false alarms. |
| Correct planner errors with one clear meaning in code: `maximum` with a limit, an asset filter in a text search, a percentage condition in a plain count or repeated in both lists, and `over` read as `at least`. | Each has one clear meaning, and the 7B model repeated the first two after a correction request. Other invalid plans still get one repair and then an error. | Another model makes them unnecessary. |
| Treat a missing value under a filter as undetermined, not as a no. | SQL drops null rows silently. A count of reports with deaths would otherwise look complete. | Extraction covers every field. |
| Base a percentage on all matching reports, and disclose the share among those that could be checked. | Narratives rarely deny an event. In a live test, the share of known cases gave `100%` for deaths, from 4 of 15 reports. The main figure is a lower bound. | The grader expects one definition. |
| Keep every entry tied with the last place of a limit. | Dropping one of several equal entries would be arbitrary. The answer says why there are more. | The owner prefers a strict limit. |
| Mark a result partial only if the question insists on the complete figure. | §12.8 separates `total` from `exact total`. Coverage is disclosed in both cases. The planner makes this judgement, so it needs evaluation. | Evaluation shows wrong states. |
| Show the filters under every answer. | A plan can be valid and still misread the question. The user can see that without technical knowledge. | The page shows the plan in another way. |
| Keep reports with an unknown event type in a text search. | In the 15-report sample, all rip-current reports lacked an event type and a filter hid them. The text is read anyway. | Event types are complete. |
| Read the winning group, not only the reports with a value, for a hybrid explanation. | A question about what was damaged in a state also concerns reports without a dollar amount. | Explanations become too broad. |
| Show the report's own full sentences in an explanation, not a paraphrase. | The first version compared wording, figures and negation of a model sentence with its quote. Review found contradictions that passed, such as "Homes were destroyed" from a passage that denies it. No text rule can prove a paraphrase. The answer reads less smoothly, but it cannot misstate a report. | An independent check of meaning is added. |
| Drop quotes that are not in the report, and repair only if none is left. | One repair costs a full model call on a CPU. The number of dropped quotes is disclosed. | Evaluation shows many lost quotes. |
| Treat a denial about one asset as no statement about the others. | "No damage to the barn" does not say that homes were undamaged. Only a general denial counts as `explicit_none`. | The audit records denials per asset. |
| Give unsupported questions fixed wording. | A model-written reason could contain an unsupported fact. | More reasons are needed. |
| Refuse a text search for a question that counts, totals or compares reports. | In a live test the 7B model picked the biggest hail from a ranked sample. Only SQL sees all matching reports. The check looks for fixed words, so it can miss other phrasings. | Evaluation shows missed phrasings or false alarms. |
| One plan computes one metric. | "More injuries or deaths?" needs two. The planner can pick one of them; the answer names the metric it used. Known limitation. | Evaluation shows that such questions matter. |

## 2026-12-13 hosted inference (issue #16)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Offer OpenRouter free models next to Ollama, as the owner asked. Ollama stays the default. | CPU inference needed over a minute per report and up to two per question. A free hosted model took about 4 seconds per report and 3–14 per question. Report text and questions are sent only after someone sets `LLM_PROVIDER`. | The reports may not leave the machine. |
| Use `nvidia/nemotron-3.5-super-vl:free`. | Of the free models on 2026-12-13 it is the only one tested that enforces a JSON schema and can answer without reasoning first. On the 15-report sample every measured value matched the local model, and it found six event types that the local model left empty. | OpenRouter withdraws it, or the evaluation favors another. |
| Accept that the provider may keep prompts or train on them. | OpenRouter refuses this model if such providers are excluded. The owner was told before providing the key. The specification allows verified free tiers. | Reports become confidential. Use Ollama then. |
| Refuse paid models, set a maximum token price of zero and turn off web search on every request. | The owner's key can spend credit. A wrong model ID or an account default must not cost money, and web search would break the source-only rule. | Superseded in part by issue #30: questions can use a paid Claude model. |
| Wait out short rate limits, but stop at the daily limit. | The per-minute limit clears within a minute. The daily one can take hours, and a rerun resumes from the checkpoints. | Requests run in parallel. |

## 2026-12-13 search by meaning (issue #17)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Fuse an embedding ranking with BM25 by reciprocal rank. | On four reworded queries over all 300 narratives, labelled by text patterns, BM25 placed 12 of 37 relevant reports in the top 10, the embeddings 26 and the fusion 23. Such queries favor embeddings, and exact terms such as a county or `EF2` favor BM25, so both are kept. | The independent evaluation shows that one ranking alone is better. |
| Store the vectors in DuckDB and rank with its cosine function. | 300 vectors need no vector index, NumPy or extra file. The existing database hash also protects them. | The corpus grows by orders of magnitude. |
| Make embeddings optional, and fall back to BM25 with a note. | The app must start from the CSV and the export without a key or a model. | Embeddings become required. |
| Refuse to compare vectors of different models. | Their numbers are unrelated, so the ranking would be random. A changed `EMBED_MODEL` falls back to words until the next preparation. | Never. |
| Use `nvidia/nemotron-3.5-embed-1b:free`, not the 8B version. | Both ranked alike on eight queries, and the 8B endpoint was unavailable part of the day. | OpenRouter withdraws it. |

## 2026-12-13 HTTP API (issue #6)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Open and check the prepared data on every request. | It takes about 50 ms for 300 reports. The API then refuses stale data and picks up a rebuild without a restart, and no connection is shared between threads. | The data grows, or many people use one server. |
| Report the model's state from its last use, and never wait for it in `/health`. | A provider check can take minutes, and a test question would use the free quota. The state can be outdated, so it is a hint and does not block questions. | The page needs a live state. |
| Answer 500 or 503 when processing fails, and 200 for an abstention. | A client must not read a failed model call as "the reports do not say". | Never. |
| Send fixed error messages. | Provider replies and file paths belong in the server log. The trace ID connects both. | Never. |
| Leave out `GET /reports`. | Issue #6 does not need it. The page may want rows for many IDs at once. | Superseded by issue #7, which added it. |

## 2026-12-13 follow-up questions (issue #21)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Require follow-up questions. | The project owner asked for them on 2026-12-13. A clarification could not be answered with a few words before. | Never. |
| Rewrite a follow-up as one complete question, instead of giving the planner the conversation. | Every later check compares the plan with the question text. A complete question keeps them valid and can be shown to the user. It costs one more model call, only for follow-ups. | Follow-ups need results that no question can express. |
| Let the client send the earlier turns, and store nothing. | No sessions, expiry or cleanup, and a restart loses nothing. | Conversations must survive closing the page. |
| Refuse a rewrite that loses or invents a state, report, date or figure, or turns a comparison around. | An exact answer to another question is the worst outcome. Other losses, such as the event type, cannot be detected, so the answer returns the complete question. | Evaluation shows refused correct follow-ups. |
| Use at most five turns and 1,500 characters of each answer. | This fits the context of the local 7B model. A longer list is cut, so "the 40th one" is not understood. | A larger model is the default. |

## 2026-12-13 asking back (issue #23)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Ask the user if a follow-up is unclear, instead of guessing or failing. | The project owner asked for it. A dropped "tornado" gives a correct number for another question. | Evaluation shows needless questions. |
| Let code find a dropped event type, state or period. | A model that loses a limit does not know it. Code compares with the filters that the last answer shows. It cannot find a lost measure or damage category. | Those losses show up in the evaluation. |
| Do not ask if the model left the message unchanged. | Then it was a complete question, and asking would annoy. "How many deaths were there?" is therefore answered for all reports. | Users expect limits to stay. |
| Return the user's own message as `question` when asking back. | The next reply is read with the whole conversation, so nothing is settled before the user decides. | Never. |

## 2026-12-13 web page (issue #7)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Add `GET /reports` with a short row for every report. | The table needs up to 300 rows. One reply of 80 kB replaces 300 requests, and needs no filters or pages. | The data grows beyond a few thousand reports. |
| Show all reports before the first question, and after an answer without matches of its own. | The user sees what the data covers and can read reports without a model. The heading says which set is shown. | Users take them for the answer. |
| Put the reports that the answer uses first, with a filled dot in the table and on the map. | "Highest wind speed" matches 300 reports and uses one, which would be lost on page 9. | Never. |
| Show `Unclear` next to `Not reported`. | "Not reported" would be wrong where the text may give a value that extraction could not settle. | Extraction settles every field. |
| Put the question field below the conversation, not above. | Follow-ups read from top to bottom. On a wide screen the conversation scrolls in its own area, so that the field, map and table stay in place. | Users miss the field. |
| Open the report beside the page on a wide screen, and over it on a narrow one. | The answer stays visible next to its evidence. | Never. |
| Mark every occurrence of a quote. | The API sends no positions. The words are the same each time. | A short quote marks too much. |
| Use one CSS file and Leaflet, and no other library. | One page does not need a component or styling library. | More pages are added. |

## 2026-12-13 map and request limit (issue #26)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Draw countries and US states instead of the grid. | The project owner could not tell where the reports are. The assignment restricts event facts and weather data, and "no outlines" was a stricter reading of our own. No answer, filter or export uses the outlines. | The assessor objects to the outlines. |
| Install the outlines with the page, and load nothing from a map service. | The map works offline, needs no key, and sends no position away. It adds 0.8 MB to the page and shows no roads or towns. Parts that cross the date line are drawn on both edges. | Users need more detail than states. |
| Say when a used-up request limit ends. | "Try again when the model is available" hid that waiting a few hours is the fix. The time comes from OpenRouter and is rounded up to a full minute. A time more than a week away is ignored as malformed. | Never. |

## 2026-12-13 paid credits (issue #28)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Ask before using paid credits, only when the free limit is used up. | The project owner asked for it. The app still needs no paid service: waiting or Ollama works too. | The assessor reads the free-tools rule as forbidding the option. |
| Keep the consent in the page until it is turned off or reloaded, and send it with each question. | One click per question would be tiresome, and a stored setting could spend money unnoticed. The server keeps no consent. | Several people share one server and key. |
| Try the free model first for every request, and cap the price of each paid one. | Credits stop by themselves when the free requests are back. The cap is a little above the list price, so a price rise refuses the request instead of costing more. | OpenRouter raises the price. |
| Use the paid version of the same model. | The answers keep the tested behavior, and no second model must be set up. | The paid version is withdrawn. |
| Stop paying when the connection closes. | `Turn off` and `New conversation` must end the spending of a running question. A request that is already sent cannot be taken back, so the page says that it can still cost something. | Never. |
| Show only costs that OpenRouter reports, also for failed questions, and say if one is missing. | An estimate could be wrong in both directions. | Never. |
| Show the cost of each answer, and set no total limit. | A question cost $0.0003 to $0.0005 in tests. A spending limit can be set for the key at OpenRouter. | Costs become noticeable. |

## 2026-12-13 paid Claude model without a question (issue #30)

These replace the decisions of issue #28 about the question, the notice and the paid version of the same model.

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Pay by itself at the free limit, and show nothing on the page. | The project owner asked for it. Anyone who runs the app with a funded key spends money without seeing it on the page, so the README says it in bold and the log holds each cost. | Others run the app with their own key. |
| Allow only Claude Haiku and Sonnet as the paid model, with Haiku 5.5 by default. | The project owner named these two and excluded Opus and Fable. Haiku 5.5 answered ten test questions in 1 to 6 seconds for about $0.0005 each. Sonnet 5.5 costs 20 times as much. | The evaluation shows that Haiku understands too few questions. |
| Keep the free model for free requests. | OpenRouter has no free Claude model. Answers can therefore come from two models on one day. | Every question should use Claude. |
| Pay for the embedding of a question with the same embedding model. | Anthropic has no embedding model, and vectors of two models cannot be compared. One costs $0.0000001. | Never. |
| Never pay for extraction. Replaced by the decisions of issue #38. | Records must come from one model, and 300 reports are more than one question. | The export is made again. |
| Offer `PAID_MODEL=none`. | The assignment asks for free tools, so the app must also work without payment. | Never. |
| Pay only when OpenRouter names its own free limit in the refusal. | A busy provider also answers 429. That is not a used-up free limit, and it clears by itself. A request that was accepted and failed later is not sent again for money. | OpenRouter changes the refusal. Then the app does not pay, and says that the model is unavailable. |
| Name an empty account only in the log. | The project owner wants nothing about payment on the page. | Never. |

## 2026-12-13 evaluation (issue #8)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Let models B and C label and read everything without seeing each other, instead of C checking B's answers. | A checker tends to accept what it is shown. Two separate results that agree are stronger evidence. It costs twice the requests. | The free limit is too low for it. |
| Label all 300 reports, not a sample of 20 to 50. | A question about all reports has no reference if only some are labelled. | The data grows. |
| Use Claude Sonnet 5.5 as B and Claude Haiku 4.5 as C. | The project owner allows only paid Claude Haiku and Sonnet models, and the free requests were used up. Trials with Meta's `muse-ember` and Google's `gemma-4-31b-it` were stopped for that reason. Both models are from one developer, and so is the model that answers at the free limit, so they may share mistakes that their agreement cannot show. | Independent models are allowed. |
| Run the evaluation with paid credits, up to a limit given with `--credits`. | The project owner approved up to $4 for it on 2026-12-13. Without the option nothing is paid. Free models can still be set. | Never. |
| Calculate references in `evaluation/reference.py`, without the app's normalization or SQL. | One mistake cannot hide on both sides. The conversions are written twice. | Never. |
| Leave out a question whose result depends on a disputed label. | Its expected number would be a guess. Questions over all reports are affected most. | People check the disputed labels. |
| Leave out "did not damage" and shares of damage by group. | The labels do not record that a report denies damage, only that it names none. | Such questions matter. |
| Leave out calculations that match no report. | Two wrong readings also agree on "nothing". Tests cover empty results. | Never. |
| Drop a question only if a disputed label changes its result. | The models dispute 46 event types, often between neighbors such as High Wind and Strong Wind. Dropping every question that looks at the event type left no combined question. Changed before the app answered anything. | Never. |
| Send the input type with every embedding request. | The free endpoint treats each text as a query and the paid one does not. Recall of the search by meaning was 0.177 instead of 0.885 while credits were used. Embedding the reports as documents instead gave no better ranking (0.875), so the stored vectors stay valid. | Another embedding model is used. |
| Publish the first run next to the run after the fixes. | Only the first one is blind. | Never. |
| Keep the benchmark and answers in `data/evaluation/`, outside Git, and publish the numbers. | They contain words of the supplied reports. | The supplier allows publication. |

## 2026-12-13 one-command start (issue #9)

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| Start with `python -m backend` instead of a shell script or Docker. | It runs the same on every system and needs nothing new. | A hosted version is wanted. |
| Let Uvicorn serve the built page. | One process and one address. The development server stays for work on the page. | The page is hosted elsewhere. |
| Run `npm install` and the build on every start. | Both take a few seconds if nothing changed, and an old page is never shown. | The start gets slow. |
| Stop if the search by meaning cannot be prepared, and name the setting. | Starting without it would hide a weaker search until somebody rebuilds the data. | Never. |
| Let the start compute embeddings if `EMBED_MODEL` is set. | The setting is off by default, and the README says that report texts are sent. A separate command would break the single start. | The reports may not be shared. |
| Follow a chosen design reference, with its own name and mark (issue #34). | The project owner chose it. It is calm and puts the question first. Two of its grays were too weak for text and field borders and were made darker. | The look is no longer wanted. |
| Install the font Inter with the page. | The reference suggests it, and the page still loads nothing from another address. | Superseded on 2026-12-16: the page uses the computer's own font. |
| Keep the CSV and `records.jsonl` out of the public repository. | The right to publish the supplied text is not confirmed, and the records quote it. They are delivered with the submission. | The assessor allows or asks for it. |

## 2026-12-13 more accurate extraction (issue #38)

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| A road or bridge that is only flooded, blocked or closed is not damaged. | The project owner decided it for roads. Bridges follow the same rule. The labels of the evaluation follow it too. | The assessor defines it differently. |
| Define every damage category and the confusing event types in the prompt. | 53 of 140 missed damage facts were filed under `other`, and most others were never listed. The event definitions follow the usual meaning of these US storm report categories, such as 58 mph for High Wind. | The categories change. |
| Extract with paid Claude Haiku 5.5 through `EXTRACTION_MODEL`. | The project owner allowed it. With the same prompt, it named the event type right in 93% of the unseen reports and the free model in 85%. All 300 reports cost about $0.55. The free model and Ollama stay available. | The free model gets as good. |
| No spending limit for the extraction. | The project owner did not want one. Naming a paid model is the consent, and the command prints the cost. | Somebody else pays. |
| Read every report twice. | A model finds what is missing more easily next to a finished record. It doubles the requests. [With Claude Haiku 5.5 it changed little](EVALUATION.md#the-final-records), but the whole export still costs only $0.57. | The requests get scarce or expensive. |
| Let word searches ask, but never fill in a value. | The plain word was in the text for 110 of 137 missed facts, but also in 176 cases where nothing was damaged. | Never. |
| Reject "closed", "stuck" or "flooded road" as damage in code. | The model still listed some against the prompt. A rejected entry is asked for again, with other words. | Never. |
| Store each reply with a hash of its request. | With two readings, a reply could otherwise answer another question after a rule change. Old checkpoints are not read anymore. | Never. |
| Improve on every third report and measure on the other 200. | A prompt fits the reports that shaped it. Four event definitions were still corrected after that measurement, so [EVALUATION.md](EVALUATION.md#records) shows both results. | New reports arrive. |
| Keep damage that the second reading leaves out, if its quote shows it. | A second reading should find more. Without this, a record that only lost entries could replace a better one. | Never. |
| Let the project owner check all 300 records by hand, instead of 30 at first. | No person has checked the labels so far. The owner wants every record checked, because everything depends on them. | Never. |

## 2026-12-13 reports left out (issue #41)

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| List the reports that an answer leaves out in a second table, not among the matches. | The project owner wants to see and check them. Mixed into the matches, they would look like part of the result. | Never. |
| Keep matching reports without a value for the requested number in the first table. | They match every filter, so they are already shown there. A second copy would count them twice. | Users look for them below. |

## 2026-12-13 parts of an answer and full tables (issue #43)

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| Give the answer, evidence, filter and limits a title each. | The project owner could not tell them apart. | Never. |
| The page takes the filter out of the answer text. | The text stays complete for the command line, follow-ups and the evaluation. | The wording of `render.scope` changes. A test covers both forms. |
| Show every field in the table, which then scrolls sideways. | The project owner wants all of them. The damaged assets often explain why a report matches. | The table is hard to use on small screens. |

## 2026-12-13 a new question in a conversation (issue #45)

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| Take a whole question about the reports as typed, by a fixed rule and without a model call. | After a question about mobile homes, the model limited "What was the highest reported wind speed?" to those 14 reports. The number looks right and is wrong, and a rule gives the same result every time. | It takes real follow-ups for new questions. |
| Keep the rule strict and leave the rest to the model. | "What was the highest wind speed?" can mean the last reports or all. | Users often need the button. |
| Offer "Ask without the earlier questions" beside the reading of the app. | The user knows which meaning is right. Starting a new conversation would hide the earlier answers. | Never. |

## 2026-12-15 fixes from the larger evaluation (issue #48)

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| A text search uses the event type only for "reports of a type". | "During flooding" became the type Flood and left out a flash flood, and "drought conditions" left out a dust storm caused by drought. The type is a model judgment, so it can split what the user sees as one thing. In two other questions the filter helped, so it stays for "tornado reports". | Text questions about a type lose precision. |
| A road that is only flooded, closed or blocked is not damaged, also in the planner. | The project owner decided this for the records. The planner still turned "roads shut by water" into damaged roads and lost 7 of 9 reports. | Never. |
| Refuse a calculation that, in common phrasings, drops, adds or turns around the event of its question, and count reports that mention an event by its type. | It counted all 300 reports per state for "mention lightning". With the check alone, the planner declined the question instead. Only code can count, so a report of another type whose text mentions lightning is not counted, and the filter line shows this reading. A text search for mentions still searches the text. The check reads fixed patterns, so other phrasings can still pass, and it does not tell the group of a percentage from its share when both name events. Four reviews each found new phrasings, so the work stopped at common question forms, and the filter line under every answer shows the reading for the rest. | A correct plan gets refused, and an unusual phrasing still passes. |
| Say which words of a text question the passages leave open, and call the answer partial. | Half of the incomplete answers left a part open without a word. The words must stand as whole words in what the user typed, since the model's own words, and those of a rewritten follow-up, added facts such as an evacuation, and the sentence says only that the passages above do not answer them. In combined answers the model named the calculated part as missing, so they show none. | Users find the partial label too strict. |
| Leave "the other ones" to the model. | A rule to ask back changed nothing, and after "winter storm reports" it can fairly mean all other reports. | Users get such guesses wrong. |
| Not yet: tornado ratings, single people and event types in the records. | They wait for the manual check of the records, which must not change under the checker. | The check is done. |

## 2026-12-16 paid credits only (issue #50)

These decisions replace the ones above that keep Ollama as the default, offer free OpenRouter models, switch to a paid model only at the free limit, and offer `PAID_MODEL=none`.

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| Pay for every model request from the owner's OpenRouter credit: Claude Haiku 5.5 for questions, and the paid version of the embedding model. | The project owner asked for it, and checked with the company that the free-tools rule of the assignment allows it. Claude Haiku answered better than the free model in the evaluation, and paid requests have no daily limit. A question costs about $0.0005. | The company or the assessor forbids paid tools. |
| Remove Ollama and the free models, instead of keeping them as options. | The owner does not want them. One path is simpler to test, and the free path had its own rules for limits and payment. | Someone must run the app without credit. |
| Repeat a paid request only after a rate limit (429). | Every request now pays. A rate limit refuses a request before it starts. After an outage (5xx) or a dropped connection, the request may have run and cost something, and repeating it could pay up to five times. The free model list is still repeated after an outage. | OpenRouter documents that a 5xx is never charged. |
| The evaluation and the benchmark need `--credits` above 0, and a run stops when the credit is spent. | Every request pays, so a run without credit could only fail. A question that meets the limit before it paid anything is not saved, so a later run asks it again; one that already paid is saved as a failure, so it is never paid twice. After a request whose cost is unknown, the evaluation sends nothing more and stops, since that cost would not count against the limit. Rankings are saved one by one, so a rerun does not pay for them again. Requests that are already running still finish, so a run can pass its limit by a few cents. | The limit must be exact. |
| Known limits of the evaluation's budget, kept: a successful benchmark or judge reply that reports no cost is not counted; a failed request whose cost OpenRouter reported is asked again and counted; batches that already run, or that start while another one fails, still finish; a question embedding for the rankings that fails after it was sent is sent again by a rerun. | OpenRouter reports the cost of each request, so these need a failure of OpenRouter's own accounting. The benchmark runs a few batches at once, so at most a few requests are affected. A request whose cost is unknown after a failure is counted at its highest price, prompt included, and stops the run. | A run passes its `--credits` by more than a few cents. |
| The page and the command line pay without asking, and the evaluation only within `--credits`. | The page is the owner's own app. Test runs have a limit that the owner sets. | Other people run the app with a key that they pay for. |
| Rebuild the search data once with `--from-export`. | The stored vectors carry the name of the free embedding model, so the app would search by words alone until then. It costs about $0.01 and does not change `records.jsonl`. | Never. |

## 2026-12-16 a quieter page

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| Follow a second reference: white, near-black text, thin gray lines and 10 pixel corners. | The project owner chose it. The cream page with many titled parts looked cluttered next to the earlier version. | The look is no longer wanted. |
| Put the question box inside a box with the conversation, and the legend inside the map. | A question box at the top read as a page header, not as the next turn. The two boxes give both halves the same weight. | Users miss the question box. |
| Keep every turn open, and show how the app read a question right under it. | The project owner wants to read the whole conversation, and the reading belongs to the question, not to the end of the answer. | Long conversations get hard to scan. |
| Close the evidence at first, and show one card per report when it opens. | Several quotes from one report each opened the same panel with one mark. One card now opens the panel with every quote marked and labeled. | Users want single quotes back. |
| Show the main table columns first, plus the ones the answer cites. | Twenty columns pushed the cited values out of view. Every column is one click away. | A missing column confuses users. |
| Use the computer's own font and remove Inter. | The new reference uses the system font, and one package less is installed. | The text looks wrong on a common system. |
| Show `Reports left out` as an open section again, not as a closed `Reports that might also match` (issue #53). | The project owner missed the open section. A closed section hides reports that the answer could not check. | The page grows too long. |

## 2026-12-16 the owner's check of all 300 records (issue #38)

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| Correct the 14 wrong values by hand, and do not extract again. | The owner confirmed 2,711 values. A new run could change them. `backend/ingestion/correct.py` checks every quote and keeps the audit in step. | The prompt or the model changes. |
| Keep `records.jsonl` and the correction file out of GitHub. | Both quote the reports. The commit lists the changed fields, not the text. | The assessor allows publishing the reports. |
| Local wind damage without a named cause stays Thunderstorm Wind. Wind over a wide area or for hours without a thunderstorm is High Wind from 58 mph, otherwise Strong Wind. | The prompt already says so. SD-0145 broke it and became High Wind. | Graders expect another reading. |
| One event type per report: the one the report is mainly about. Other events stay in the text that the app searches. | The assignment has one `event_type`. Mudslide after thunderstorm rain is Debris Flow, hail with some wind is Hail. | The assignment allows several types. |
| Keep the three hail conversions of the assignment. A larger size that cannot be converted leaves the field empty. | Mapping "ping pong ball" or "DVD" to a size would be a conversion that the assignment does not give. Confirms D-17. | The assessor allows nearest sizes. |
| "No damage" leaves dollars empty, and costs such as firefighting are not property damage. | A denial is not a measured $0, and zeros would lower every average. The wildfire costs in SD-0075, SD-0175 and SD-0193 follow D-18. | The owner wants $0. |
| Several tornado ratings: the highest for the report's own county. `EF-U` stays empty. | County entries describe their own part of the track (SD-0273: EF0 in Polk County, EF1 elsewhere). The assignment lists EF0 to EF5 only. | Another rule is wanted. |
| Burned land, such as acres of grass, is not damage. | It is no property that an insurer covers, and no damage category fits it. | The owner wants it under `other`. |

## 2026-12-17 final evaluation (issue #47)

| Decision | Reasoning | Revisit if |
| --- | --- | --- |
| Score calculations against the owner's checked records, not the AI labels. | A person confirmed or corrected every value. In 7 of 120 results the app agreed with the checked records but not with the labels of the two models. Agreement with the labels is still reported. | The records change without a new check. |
| Write 210 new questions and keep the 52 old ones as a separate set. | Groups of 3 to 11 questions moved a percentage by up to 33 points. The new groups hold 12 to 48. | Never. |
| Score the filters of each plan, and whether each quoted passage is true to its report. | Section 12.10 asks for both. The plan's filters are collected during the run, since an answer holds them only as text. | Never. |
| Keep the expected status (answerable or partial) and the relevant reports of text questions from the AI models. | The owner checked records, not questions. | A person checks the questions. |
| Send `records.jsonl` with the submission, but not the frozen test files. | The owner's choice on 2026-12-17. The results and their limits are in EVALUATION.md; a reviewer can write and score a new set with the two evaluation commands. | Someone asks to repeat the exact run. |

## Open questions for discussion

| ID | Ambiguity or tension | Working interpretation and confirmation needed |
| --- | --- | --- |
| D-01 | The specification cites `ASSIGNMENT(1).pdf`, and the workspace contains only the specification and CSV among the source materials. | `TBD` direct PDF verification. Use the specification as the planning source and verify grader-sensitive details against the PDF when available. |
| D-02 | Hybrid answers were P1 in §§1.4 and 8.1, but §16.1 listed them in the definition of done. | Resolved by the project owner on 2026-12-13: hybrid answers are required. The specification now says P0 in both sections. The final evaluation must cover them. |
| D-03 | The assignment example gives an array for `damaged`. The grader's empty-array expectation is `TBD`. | Proposed `[]` when no supported asset category is identified. Keep explicit no damage, unknown, and failure distinguishable through internal status. Confirm grader interpretation. |
| D-04 | The specification requires the largest hail diameter and forbids invented conversions. A range can end in an unsupported descriptor. | Resolved provisionally by D-17: export the largest convertible size for review, and use `null` only if no size is convertible or the text itself shows larger hail. Keep the exact residual wording and smaller candidates internally. Confirm grader treatment. |
| D-05 | Storage should retain precision. The grader precision and display rounding policy are unspecified. | Use the wind factor `1.15` exactly in Python, preserve normalized precision, and treat up to two display decimal places with trailing zeros trimmed as provisional. `TBD` storage scale, display rounding mode, and grader tolerance. |
| D-06 | Some narratives include multiple event types, repeated casualty or damage amounts, lower-bound wind phrases, or multiple tornado ratings. | Prefer the primary reported event and explicit totals. Sum only clearly disjoint components under documented rules. Preserve qualifiers and flag any ambiguous required value. `TBD` representative multi-event, component-total, multiple-rating, and lower-bound policies before their fixtures are finalized. |
| D-07 | The response sketch does not fully define request shapes, matching ID semantics, status codes, or expanded evidence transport. | Use the [proposed API contract](api-specification.md). For table and map, matching IDs represent the exact filter cohort for analytics and relevant hits for retrieval. Carry contributors separately. Settled in the issue #6 decisions, without pagination. |
| D-08 | Local hardware fit, backend quota, compatible dependency versions, and the free-tools rule for a paid coding subscription are unverified. | Prefer a local free pilot, with verified free inference as a fallback. `TBD` providers, versions, exact model identities, runtime limits, and any interpretation of the subscription rule. Select distinct A/B/C models or report independent evaluation as incomplete. |
| D-09 | The specification lists percentages without defining every denominator, and warns against dropping ties without specifying every ranking cutoff policy. | Require an explicit denominator. Assess known-value and eligible-cohort questions separately, exposing missing data. Return all tied extrema and use clarification for ambiguous metrics. Settled provisionally in the issue #5 decisions, with the allowed combinations in `METRICS`. Confirm the grader's percentage definition. |
| D-10 | Repository sharing is required for the assessment. Public hosting, distribution regions, publisher/support contact, and asset redistribution rights are unspecified. | Keep delivery at local assessment scope. The [compliance review](system-architecture-document.md#release-compliance-review) is done for that scope. Repeat it before hosting. Open: a contact, a license, and the right to publish the supplied reports. |
| D-11 | Section 1.4 lists the LLM planner and regression evaluation at P1. Sections 8 and 15 use the planner in the proposed baseline, and §16.1 expects a deterministic suite and an independently audited benchmark smoke test. | Use one validated LLM planner as the proposed implementation for the required routes. Keep deterministic verification and plan to run the independent smoke test. Disclose any incomplete independent evaluation if distinct free models are unavailable. Confirm which evaluation evidence gates submission. |

Record confirmed outcomes here with the reasoning and the questions they supersede. Update the affected contracts and flow when decisions materially change.
