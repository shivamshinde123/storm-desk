# Storm Desk coding-agent prompts

## GitHub issue #1 · Project scaffold

Claude Code Opus 5.5, High effort.

> Implement only Storm Desk GitHub issue #1 (https://github.com/shivamshinde123/storm-desk/issues/1) in the existing shared checkout on chore/scaffold-storm-desk. Read PLAN.md and the relevant docs first. Build the smallest runnable local scaffold: minimal FastAPI entry point and Python dependency definition, and a minimal React + TypeScript + Vite page and manifest. Add a README with working bootstrap commands and clearly state that this is a scaffold. Keep supplied data/storm_reports.csv, data/records.jsonl, generated artifacts and credentials out of Git through .gitignore. Add a lockfile if feasible, using only permitted packages. Keep the existing planning files intact. Do not build ingestion, query behavior, or the dashboard for later issues, do not use external weather information, and do not commit, push, open a PR, or change branches. Verify whatever can be run in your environment. Report files changed and exact verification outcomes. Parent will coordinate GitHub and code review.

GPT-6.2 Sol High reviewed the scaffold, verified the backend import and route, built the frontend, and checked the lockfiles and ignore rules. The assessment export remains a submission deliverable. Its public redistribution is deferred to the submission issue.

## GitHub issue #2 · Source CSV and scored records

Claude Code Opus 5.5, High effort.

> Implement only GitHub issue #2 (https://github.com/shivamshinde123/storm-desk/issues/2) in the shared checkout on feature/2-source-record-contracts. Read PLAN.md and the data extraction, database, coding and decision docs. Add a typed CSV loader for the eight supplied columns with unique IDs, typed dates/times without timezone invention, preserved original narrative whitespace and punctuation, and plot eligibility only for finite in-range coordinate pairs. Add strict Pydantic models for the assessed JSONL row, exact field and enum sets, scalar and damage evidence pairs, numeric types/bounds, and a grounded one-sentence summary of at most 30 words as far as deterministic validation can check. Provide report-aware validation for export ID and exact quote substrings. Do not conflate exact substring checks with contextual claim support. Add focused deterministic tests for both contracts and run a read-only compatibility check on the provided 300-row local CSV. Use synthetic fixtures only in tracked tests. Add direct dependencies and update the lock only as needed. Leave extraction, conversions, artifact generation, API, and UI for later issues. Do not commit, push, open PRs, change branches, send external messages, or create or change anything in Notion or other services. Keep the supplied CSV, generated data, and credentials local. Report the files, exact verification results, and any implementation decisions. Parent will record this prompt, review, commit, and merge.

GPT-6.2 Sol High reviewed the change and tightened date and time format checks and the summary punctuation heuristic. All 112 tests passed on Python 3.12 and 3.14. The loader preserved all 300 source narratives exactly. Quote attribution is deterministic. Support for the extracted value and the summary still needs contextual validation in the extraction pipeline.

## GitHub issue #3 · Evidence extraction and normalization

Claude Code Opus 5.5, High effort.

> Implement GitHub issue #3 (https://github.com/shivamshinde123/storm-desk/issues/3) in the existing shared checkout on feature/3-evidence-extraction. Read PLAN.md, docs/data-extraction-specification.md, PROJECT_SPEC.md sections 5–6, and docs/decision.md. Reuse the source and scored record contracts. Implement the per-report extraction runner, a configurable local Ollama adapter with no external tools, and a versioned source-only prompt specifying one report, raw evidence-bearing candidates, raw measurements and qualifiers, residual spans, and a short grounded summary. Validate the typed model response and report ID, check exact source attribution, and check that raw values/units and applicable context support their fields wherever deterministic checks can establish it. Do not present substring occurrence as proof of semantic support. Normalize wind, hail, casualties, property damage, ratings, and damaged assets deterministically under the assignment rules. Preserve explicit zero, unknown and ambiguous values, provenance, residual wording, and extraction or field status. Use exact Decimal arithmetic for normalization, compare maxima after conversion, and record unresolved policy details in the decision log. Bound repair to the initial attempt plus up to two corrections. Preserve unresolved outcomes honestly and keep local checkpoints compatible with report ID, text hash, model identity, prompt and schema. Ensure interrupted/invalid or stale checkpoints cannot masquerade as valid results. Add focused deterministic tests with synthetic reports and a fake provider covering normalization, evidence, repairs, and checkpoint reuse. Expose a small interface the parent can use to run a real 5–10 report pilot. The later issue #4 owns the full-corpus run, scored export, DuckDB and indexing. Update affected docs and describe the pilot interface. Do not touch external services or Notion, send messages, commit, push, open a PR, or change branches. Keep all supplied data and generated artifacts local. Parent will log the prompt, run the real pilot, review the change, commit, and merge.

During implementation, the parent verified that local Ollama model `qwen2.5:7b` (digest prefix `845dbda0ea48`) produced schema-constrained JSON for a synthetic prompt. The source pilot was planned for eight reports covering wind, hail, casualties, and a property damage estimate.

GPT-6.2 Sol High reviewed the implementation and tightened checkpoint writes, loopback inference, and evidence checks. All 258 tests passed on Python 3.12 and 3.14. The [eight-report pilot](../docs/data-extraction-specification.md#local-extraction-pilot) produced three validated and five partial records. Checkpoint replay matched all 13 targeted field checks. The provisional casualty and hail rules in D-14 and D-17 remain documented for grader confirmation.

## Issue #3 follow-up · Death counts and hail evidence

Claude Code Opus 5.5 High proposed counting one clearly described death and retaining the largest convertible hail size for review unless the narrative shows a larger unconvertible size. The project owner approved the two changes in the coding thread.

> I like your suggestions. Implement them

GPT-6.2 Sol High reviewed the follow-up, kept the new singular-person inference limited to deaths, and tested casualty denials and hail comparison context. All 282 tests passed on Python 3.12 and 3.14. Hand-written candidates against eight supplied narratives reproduced the expected outcomes. The grader's interpretation remains open pending the assignment PDF.

## GitHub issue #4 · Scored export and prepared report artifacts

Claude Code Opus 5.5, High effort.

> Implement GitHub issue #4 (https://github.com/shivamshinde123/storm-desk/issues/4) in the existing shared checkout on feature/4-prepared-report-artifacts. Read PLAN.md, the issue criteria, and the data extraction, database, flow, and retrieval design docs. Build the explicit offline ingestion and preparation entry point. Reuse load_reports, StormRecord/validate_against_source, and the issue #3 extraction runner and compatible checkpoints. Default to checking the 300-report assessment corpus. Enforce unique, complete source/export ID coverage, strict JSONL and exact per-report evidence before publishing; preserve field/extraction status and provenance separately, disclose partial, failed or pending work, and never publish an incomplete run as the scored export. Allow reproducible preparation from a validated existing CSV and scored JSONL without inference. Build an embedded typed DuckDB storm_reports table and a simple local BM25 index over original narratives, with a reusable, eligible-ID-filterable retrieval interface and artifact compatibility checks. Keep preparation safe to rerun and ensure interrupted or mismatched artifacts cannot be served as a coherent set. Defer vectors, question answering, API routes, and UI to later issues. Add focused deterministic tests, including complete 300-ID fixture or equivalent coverage checks and a stale or interrupted publication case. No fabricated actual report extraction or synthetic artifact published as real. Update the implemented entry points and decisions in the docs. The parent is coordinating live inference separately, so do not start a full live corpus run or share the supplied data externally. Use only local data and synthetic tracked fixtures. Do not touch Notion, send messages, commit, push, open a PR, or change branches. Free package registry access for dependencies is within scope. Report implementation choices, tests, and how the parent can use prior checkpoints and verify outputs.

### Publication review follow-up

> Address a bounded GPT-6.2 Sol High review on issue #4 in the same shared checkout on feature/4-prepared-report-artifacts, building on the existing uncommitted issue #4 work. (1) Serialize preparation writers for a prepared directory across processes with a small OS-backed lock that releases if a process exits, so concurrent generation cleanup cannot delete another build and concurrent publications do not interleave. Keep --check read-only and retain the tested old-reader behavior. Ensure cleanup only touches builder-owned UUID-named files and known suffixes, never arbitrary *.duckdb* files. (2) Reject unsafe or malformed build identifiers in the manifest before using them as artifact paths. Make open_prepared surface unreadable index or table content as ArtifactError and close a connection on validation failure. (3) Reject nonpositive expected report counts and reject any failed or pending ExtractionResult before publication even if it contains a record. Add focused tests for these review findings and update only affected docs. Avoid new dependencies if possible. Do not start any live extraction, change branches, commit, push, open PRs, send messages, or access Notion. The parent is independently verifying a real-data sample and will review, commit, and merge.

GPT-6.2 Sol High verified the 15-report build and offline rebuild from real checkpoint replies, filtered BM25 search, and the independent index over all 300 narratives. The 300-report assessment export remains pending. The [throughput comparison](../docs/data-extraction-specification.md#issue-4-throughput-and-artifact-verification) records why the local run could not finish within the assessment timebox.

## GitHub issue #5 · Question answering

Claude Code Opus 5.5 High implemented this issue directly in the project thread, without a separate delegated prompt.

> Implement issue #5 next. Follow the same workflow and merge it after review.

GPT-6.2 Sol High reviewed the first version and reported ten findings. They covered percentages with no known values, changed measurements and units, claim checks, unknown values reported as zero, the hybrid cohort, hidden explanation failures, stored precision, per-group coverage, denied damage, and spoken dollar amounts. All ten were fixed with tests. Live questions to local `qwen2.5:7b` over the 15-report sample then exposed planner errors that scripted tests had missed, such as a dropped wind threshold and an extreme picked from text. The plan is now checked against the question.

A second GPT-6.2 Sol High review of those fixes reported eleven findings. Conditions could still sit in the wrong month, direction or denominator, and a paraphrase could contradict its quote. The loose checks were replaced with `backend/workflow/checks.py`, which ties each figure, state, period and percentage group to its own filter. Explanations now show the report's own sentences instead of model text.

A third GPT-6.2 Sol High review found that the new date and percentage checks refused correct plans, for "on or after March 15", single days, `Q1 2025` and a period inside a percentage. The checks now refuse a plan only if the period is certain, and compare loosely otherwise. A fourth, narrow review found four remaining cases: a percentage inside the same field, "the rest of 2025", a denial about one barn, and a dollar total answered from text. Each was fixed with a test made from the reviewer's example.

## GitHub issue #16 · OpenRouter next to Ollama

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> could we use the openrouter - free models for embedding, generation and any other purposes cause local ollama models is taking too long to process because of my laptop's low configurations. but let's keep ollama feature still in the project.

GPT-6.2 Sol High reported nine findings. Seven were fixed with tests: an account default could have enabled paid web search, an echoed key could have reached the log, dropped connections and failures inside a choice were not retried, retry headers were read loosely, malformed replies escaped the error type, the daily limit did not stop later reports, and the example settings chose the hosted model. Two were declined. System proxies stay in use, since some networks need them. Two IDs with one dated model name share checkpoints, since they are the same model.

## GitHub issue #17 · Search by meaning

Claude Code Opus 5.5 High implemented this in the same thread, for the embedding part of the request quoted under issue #16.

GPT-6.2 Sol High reported nine findings. An unusable embedding setting blocked all questions, an embedding rate limit blocked the answer step, and extreme, repeated or differently sized vectors were not caught. These were fixed with tests, and vectors are now stored at length 1. Two suggestions were declined: rechecking the local model's digest on every request, and adding a search note when every eligible report was read anyway.

## GitHub issue #6 · HTTP API

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> it is required for sure. update project specification. and then let's start on the issue 6

The first sentence answers D-02: questions that combine a calculation and a description are required.

GPT-6.2 Sol High reported nine findings. Six were fixed with tests or docs: a model that withdrew its failed quotes was read as "the reports do not say", health followed the answer instead of the last model call, several background checks could queue, a body in a wrong encoding returned 400, a 405 reply lacked the `Allow` header, and the README start command needed a `.env` file. The rounding of fractions to six decimals is now documented, since no supplied value is affected. Three suggestions were declined: a clarification may repeat the question to the person who asked it, 40 questions at once do not occur in a local app for one person, and missing data may be reported before an invalid question.

## GitHub issue #21 · Follow-up questions

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> i want the functionality to ask follow up questions. that is important. update project requirements. and implement this feature.

GPT-6.2 Sol High reported ten findings. The checks of the complete question missed changed states, dates and comparisons, and refused correct ones such as "3/15/2025" read as March 15, 2025. They were rewritten to compare whole dates, and figures with their unit and direction, and each reported case became a test. Also fixed: long histories took half a minute to check, returning to an older question failed, "the county of Washington" was read as the state, a long single question on the command line exited with 1, and the API could refuse its own answer as history. One suggestion was declined: the server log on the user's machine keeps the reason of a failed question, as for every other failure.

A second, narrow GPT-6.2 Sol High review tried 148 pairs of follow-up and complete question, and 111 behaved correctly. Its nine findings were fixed with tests: date ranges and day-first dates, corrections of a comparison, `OH` and `co` as states, dates and comparisons that turned around, impossible dates, a changed "top 3", and two side effects on first questions. No more rules were added after that. The complete question is always shown, so a wrong reading stays visible.

## GitHub issue #23 · Ask back when a follow-up is unclear

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> What if we add functionality that asks follow-up questions? If the question is not clear enough it will ask a question to clarify it

> yes do this and other fixes you said you would do now.

GPT-6.2 Sol High tried 82 conversations and reported eight findings. Seven were fixed with tests: words such as "total", "latest", "windows" or a county name could hide a dropped limit, "ice storms" was not seen as another event, a reply to the app could lose a limit that nobody asked about, and a failed rewrite could be answered for all reports. A bare "OK" stays small talk. A live run also showed the model inventing a report ID, which the plan check now refuses.

## GitHub issue #7 · Web page

Claude Code Opus 5.5 High implemented this issue directly in the project thread. "Yes" answered the question "Should I build this now, and then move on to the web page in issue #7?".

> yes do this and other fixes you said you would do now.

The page was checked in Chrome with real answers at four widths. The states for loading, failure, no matches, a failed map and a missing API were forced.

GPT-6.2 Sol High reported eight findings, all reproduced in a browser. They were fixed, except for one part: a failed dataset summary hid the report table, the viewer showed the previous text for a moment under a new report ID, an unanswered search marked every match as used, a clicked row did not get the focus back, the viewer did not follow a change of the window width, a metadata excerpt would be marked as narrative, the map came before the table on narrow screens, and a draft survived `New conversation`. The declined part: pins take no keyboard focus, since up to 300 tab stops would stand before the rest of the page, and the table opens the same reports.

## GitHub issue #26 · Countries on the map, and the request limit

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> I wanted to make some changes:
> - The graph is not really helpful because I can't see the whole world in it. When you use it I want you to show all the countries, etc. If I zoomed out then I should be able to see the whole Earth's map. Right now it's just showing me latitudes and longitudes. It's not really helpful or full for me to look at. Not the whole world, even the USA is fine.
> - Why do I see the error when I click on any question? It says the "model is not available" error basically.

The error came from OpenRouter: the 1,000 free requests of the day were used up, mostly by earlier test runs.

GPT-6.2 Sol High reported seven findings, all reproduced and fixed: the whole Earth did not fit a 320 pixel phone, the part of Russia beyond the date line was missing, the name of Vietnam stood in Laos, the United States had no name, a lasting short rate limit still gave the old message, the named time could be too early, and a limit during setup was asked for again on every request.

## GitHub issue #28 · Ask before using paid credits

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> If the free credits are completed then ask the question if projects should use the paid credits

It was checked in Chrome with the real, used-up free limit: the page asked, `No` spent nothing, and each of eight paid questions cost less than $0.001.

GPT-6.2 Sol High reported nine findings, all fixed: turning credits off did not stop a running question, a failed paid request was repeated and its cost lost, an error after the start of a free request led to payment, failed questions did not show their cost, fixed fees had no cap, an estimated cost looked like a real one, an empty account was not named in a partial answer, credits were offered where they could not help, and the spoken message left out the cost.

## GitHub issue #30 · Paid Claude model without a question

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> Also I don't want you to show the warning or question asking if I should change to the paid version in the UI. If you run out of free credits then automatically switch to the paid ones. Don't ask a question or show anything on the frontend. Also I want you to explicitly use Claude models. Don't use Claude Opus 4, 5.5, or any Opus models. Use the models that are Claude Haiku or Claude Sonnet models. Also don't use Claude Fable models.

It was read as: the free model answers first, and at its limit a paid Claude Haiku takes over. There is no free Claude model.

GPT-6.2 Sol High reported six findings. Five were fixed: a busy provider was taken for the free limit and led to payment, a request that failed after it was accepted could be paid for twice and its cost lost, the page still named an empty account, the command line did not show what it paid, and the documents did not say which Claude names are accepted. One was kept as documented in the README: an account that enforces the web plugin can still be charged for it.

## GitHub issue #8 · Evaluation

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> yes, start with the evaluation

> don't wait, use paid credits

The first plan used free models of other makers. After the instruction in issue #30 to use only Claude Haiku or Sonnet, the agent asked whether it may spend up to $4 on Claude Sonnet 5.5 and Claude Haiku 4.5, and the project owner agreed.

GPT-6.2 Sol High reviewed the code before any real run and reported 14 findings. They were fixed, or kept as a simpler documented choice. Among them: the scorer accepted some wrong answers and punished right ones where data was missing, labels could hold quotes that were not in the report, and failures were left out of the abstention scores.

The evaluation itself found two mistakes in the app, described in [EVALUATION.md](../docs/EVALUATION.md).

A second review by GPT-6.2 Sol High reported six findings, none of which changed the frozen questions. Five were fixed: a list could be frozen with a value that the models dispute, an incomplete percentage counted as complete, a paid search counted as a paid answer, the new follow-up rule could override a request for reports, and the document claimed more than the method shows. Of the sixth, a request with an unknown cost now counts with its highest price, and that running requests can pass the limit by a few cents is documented.

## GitHub issue #9 · Startup and submission

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> start on issue 9 while we wait

> finish issues 8 and 9 once the 7 PM run is done.

GPT-6.2 Sol High reported eight findings. Six were fixed: the page changed the answers of the API for unknown paths, a second start replaced the page of a running app, a production setting left out the build tools, commands failed in PowerShell, two claims were stronger than the evidence, and a hint blamed the embedding model for every failure. Two were only documented: the paid fallback, which the project owner decided, and sending the report texts if a hosted embedding model is set.

## GitHub issue #34 · New page design

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> While we wait let's work on the front end of the app. Let's make it a little better. You can follow the design.md that is present at the following link and use that as a reference to rewrite the front end design:
> https://styles.refero.design/style/e9fff87a-63ce-4c19-840f-98233db62f58

GPT-6.2 Sol High reported seven findings, all fixed: the map kept its old framing when it moved beside the conversation, the question field left the screen at 200% zoom, a very long question hid its answer on a phone, the Tab key reached the map after the table, focus rings were cut off, the scrollbar was too faint, and the style of the map buttons was overridden.

> Remove the text called: 300 supplied records, Jan 5, 2025... in the frontend.

## GitHub issue #38 · More accurate extraction

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> The data extraction is the most important part of this whole project because everything depends on it. Can we make it more accurate? Can you think of anything that we can do to make the data extraction part more accurate?

> Okay let's do one thing. I like all of these things. I want you to make changes using Claude Opus 5.5 and check those changes again using GPT 6.2 Sol High. Of course you can use paid Claude for extraction purposes also flooded or closed road shouldn't be counted as damaged

> don't add credit limit

GPT-6.2 Sol High reported six findings, all fixed: a paid extraction could also pay for the embeddings, a second reading could drop right damage entries, the road check took the damage words of another asset, people struck by lightning or other people in a sentence could be counted as injured, a saved second reading could be asked for again after a rule change, and the evaluation claimed too much for the second reading. The 300 records did not change.

A second check found that three of these fixes were still too narrow: overlapping quotes could drop a damage entry, the damage word could still belong to another thing than the road, and some sentences about unharmed or other people were counted. They were fixed with the examples as tests. The records again stayed the same.

> I want to check all 300 records for extraction, not just 3 and I meant this manually

The page for the check had 30 random reports. It now shows all 300, one at a time. GPT-6.2 Sol High reported four findings. Three were fixed: a second open tab or an old CSV could overwrite newer marks, and the CSV could hold marks of earlier records. The fourth needs a report ID with a `|`, which the supplied reports do not have.

## GitHub issue #41 · Reports left out

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> While I'm taking a look at storm records manually, can we work on include the records that are left out and that are mentioned in the limits of this answer? For example for each question you mention the limit of the answer and there you say 7 records or 7 reports were left out because of some reason. I would like to include those records as well, just below the matching reports table

GPT-6.2 Sol High reported three findings, all fixed: a report could count as unclear because of a field that the question had already decided, the note about the order was wrong after sorting, and both tables gave their page buttons the same name.

## GitHub issue #43 · Titles in the answer and all fields in the table

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> Also one more thing: right now everything is just shown one after another when I ask the question but I want you to explicitly show what the answer is, then what the evidence is, then what the filter is (with proper titles) so that I could know that this is this and this is that. Also can we show all the fields that are present in the matching reports table? I think there are some of the fields missing, like damaged, etc. I think those are also important and those should also be included in the table.

GPT-6.2 Sol High reported four findings, all fixed: the report IDs covered the column titles, a line break in a filter value split the filter, the next page of the table opened partway down, and coordinates that cannot be plotted were shown as not supplied.

## GitHub issue #45 · New questions in a conversation

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> Also fix the problem that you found out about the new conversation before changing topic

GPT-6.2 Sol High reported five findings, all fixed: "in your list" and "the 14 reports" were not seen as references, a reply to a question of the app without a question mark could count as a new question, extra spaces and the word "contain" hid a new question from the rule, and the new button deleted a typed but unsent question.

## GitHub issue #48 · Fixes from the larger evaluation

Claude Code Opus 5.5 High implemented this issue directly in the project thread, after reading the causes of the wrong answers in the 210-question evaluation with the project owner.

> I'm taking a look at the storm records manually. Can you fix some issues that are present in the application?

GPT-6.2 Sol High reviewed it five times. Each round found questions that the plan checks misread, and the fixes covered the common forms: an event that a plan widened, swapped or turned around, report IDs in other forms or left out of a plan, a text search that compared or counted named reports, and a gap that started inside a word. The 316 plans of two 210-question runs pass the final checks, apart from the one they are meant to refuse. Rarer phrasings are documented as limits.

## GitHub issue #50 · Paid credits only

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> I don't want to use Ollama or free credits of OpenRouter. I want to directly use my credits that are present in OpenRouter.

> I have confirmed with the HR so no problem there.

## GitHub issue #53 · Reports left out, open again

Claude Code Opus 5.5 High implemented this issue directly in the project thread.

> also are we not showing the excluded data like before?

> yes please

GPT-6.2 Sol High reviewed it once. It found that the table kept its page and sort between answers, and that the moved focus had no outline. Both were fixed.

## GitHub issue #38 · Corrections after the owner's check

Claude Code Opus 5.5 High implemented this directly in the project thread, from the owner's CSV of 2,738 marked values.

> I completed the manual analysis. First of all list down all the issues that I have mentioned and let's discuss it from there

> We can fix A and B but tell me: what decisions do you need me for C and D?

> go with your recommendations for all of them

> Saying that you'll just update the inputs that I have given for records.jsonl and won't run the extraction again because that can give different values the second time. You'll push that records.jsonl to GitHub, right?

> keep it out of GitHub, go ahead with the fixes

## GitHub issue #47 · 210-question evaluation, finished

Claude Code Opus 5.5 High wrote the set and the scoring on 2026-12-14, and finished the issue after the owner's hand check.

> stop for now. let's look at cause after some time. save the results for now to use later.

> Now let's start with the evaluation and complete it

> use my checked records as truth, spend up to $1

## GitHub issue #57 · README as a complete guide

Claude Code Opus 5.5 High rewrote the README on 2026-12-17.

> I want you to update the README file properly. All the important information should be present in the README file:
> - a little information about the project
> - different features of the project
> - how to run the project in one command
> - how to run each part of the project individually as well
> - what model we used for each step
> - how to run the whole project as well

> I'm not going to send test files with the submission

## GitHub issue #59 · shorter README with brief results

> Remove from the readme file: Correct single values [...] Check records by hand [...] Also can you add the evaluation results that we got from our test in the readme file very briefly? That's it

## GitHub issue #61 · future scope in the README

> also include the following as future scope": PII Handling and other output guardrails, A way to flag the wrong answers, Vector/duckdb reindex, backup plan, Budget caps, Rate limiting and cost control, Feedback loop thumbs up or down by human, Monitoring and logs : chunking, ingestion, etc, Data governance: underlying docs' retention policy, how long to keep and when to delete it, Session data saving, Incident response plan - If data is leaked through answer, who gets notified, how is the index corrected, Periodic review of permission change of docs, Accessibility - can't forget it just because it is internal app - focus on WCAG guidelines, Very thorough testing and evaluations

> don't include everyting in readme in too much detail. only include what is required. i don't want clutter

## GitHub issue #63 · short README

> yes please

## GitHub issue #65 · future scope by priority

The owner asked to order the future scope from highest to lowest priority for the company, which takes data
governance very seriously, and then:

> You can rewrite them in a way that it looks sophisticated but don't make it too big. Maybe 10 to 12 words is fine. That's enough

## GitHub issue #67 · PLAN.md as the assignment asks

> Now let's rewrite the plan.md according to how the assignment document wants it

> I want you to give the most amount of time for the first step, a medium amount of time for the implementation, and again most of the time for evaluation

> And don't make it exactly 6 hours. Make it a little bit less than that and a random number

## GitHub issue #69 · PLAN.md test data

> remove this: 5 hours 37 minutes in total, under the 6-hour stop. If unfinished, write 3 lines on what comes next. Also for the test and evaluation part, mention in the plan that you plan to use generated test data but in the future scope, actual test data from underwriters would be used.

## GitHub issue #71 · PLAN.md: read every line

> For the plan file I want to say that I read every single line of the plan and the design documents that are created so that the agent doesn't stray and go in a random direction.

## GitHub issue #73 · Evaluation commands from the README

> Can you check if every command that is shown in the readme file works by actually doing it? You can create a temporary folder and try this out there

> yes, fix the env example and score error

## Owner's PLAN.md edits and PROMPTS.docx

> Also push the changes that I made in prompts.txt and PLAN.md

> I mean PROMPTS.docx

> yes, fix the typos and push both. no review needed.
