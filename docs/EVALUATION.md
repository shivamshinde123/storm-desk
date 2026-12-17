# Evaluation

Measured on 2026-12-13 over all 300 supplied reports. The numbers are copied from the reports that
`evaluation.evaluate` wrote. The records were extracted again later that day (issue #38), and the columns and
tables named "new records" show them. The [technical design](technical-design-document.md#evaluation-and-verification)
explains the method.

**How to read this:** two AI models made the expected answers. No person checked them. They are
useful to compare and to find mistakes, but they are not proof of accuracy. Most groups hold 3 to 11
questions, so one question can move a percentage by 9 to 33 points.

## Who did what

| Role | Model | Task |
| --- | --- | --- |
| A, records | `anthropic/claude-haiku-5.5`. The first records came from `nvidia/nemotron-3.5-super-vl:free` | Extracted the 300 records |
| A, answers | `nvidia/nemotron-3.5-super-vl:free`, or `anthropic/claude-haiku-5.5` at the free limit | Answers questions in the app |
| B | `anthropic/claude-sonnet-5.5` | Labels reports and writes questions |
| C | `anthropic/claude-haiku-4.5` | Labels the same reports and reads the same questions on its own, and later judges passages, values and summaries |
| Code | Python | Compares the labels, calculates every expected number, and scores |

The benchmark was frozen at 22:39 UTC, before the app answered any of its questions. The SHA-256 of
`questions.jsonl` starts with `85a64ef1`, and that of `labels.jsonl` with `b225932f`, and with `8c691735` after the change of the road labels [described below](#records). The files stay in
`data/evaluation/`, outside Git, since they quote the supplied reports.

The whole evaluation cost about $3.85 in paid credits, within the $4 that the project owner approved.
The two runs with new records cost another $0.83. Extracting the new records cost $1.53 with all trials, and $0.57 for the
final ones alone.

## The test set

| | |
| --- | --- |
| Reports labelled by both models | 300 of 300 |
| Labels, 21 for each report | 6,300 |
| Labels on which the models differed at first | 189 (3.0%) |
| Still disputed after a second reading, and left out of the scores | 105 (1.7%), of which 46 are event types |
| Questions written and follow-ups | 104 |
| Accepted | 52: 11 calculations, 3 that insist on a complete figure, 5 that combine a calculation with a description, 8 about the texts, 10 unanswerable, 3 ambiguous, 8 clear follow-ups and 4 that need a question back |
| Not used | 52: 37 failed a check and 15 were accepted, but their group was full |

One rule was changed before the freeze. At first, a disputed event type of any report blocked every
question with a condition on the event type, and no combined question was left. Now a question is
dropped only if its result differs between the labels of B and C.

## Questions

Each run asks the same frozen questions. The first one found two mistakes in the app, which were then
fixed, so **the later runs are not blind**. Even the first run only describes this test set: both
models wrote or checked its questions, and what they disputed is not in it. New questions will often be harder.

| | First run, Claude Haiku 5.5 | Final code, Claude Haiku 5.5 | Final code, free Nemotron | New records, Claude Haiku 5.5 |
| --- | --- | --- | --- | --- |
| Failed to answer | 0 of 52 | 0 of 52 | 1 of 52 | 0 of 52 |
| Right kind of answer (route) | 94.2% (49 of 52) | 96.2% (50 of 52) | 92.3% (48 of 52) | 96.2% (50 of 52) |
| Right calculation | 92.6% (25 of 27) | 92.6% (25 of 27) | 96.3% (26 of 27) | 92.6% (25 of 27) |
| On the same reports | 92.6% (25 of 27) | 92.6% (25 of 27) | 96.3% (26 of 27) | 92.6% (25 of 27) |
| **Right result** | **81.5% (22 of 27)** | **81.5% (22 of 27)** | **85.2% (23 of 27)** | **88.9% (24 of 27)** |
| Follow-ups calculated rightly | 7 of 8 | 8 of 8 | 7 of 8 | 7 of 8 |
| **Abstention recall** | **100% (17 of 17)** | **100% (17 of 17)** | **100% (17 of 17)** | **100% (17 of 17)** |
| **Abstention precision** | **94.4% (17 of 18)** | **94.4% (17 of 18)** | **94.4% (17 of 18)** | **100% (17 of 17)** |
| Declined although it could be answered | 3.8% (1 of 26) | 3.8% (1 of 26) | 3.8% (1 of 26) | 0 of 26 |
| Asked back without need | 0 of 26 | 0 of 26 | 0 of 26 | 0 of 26 |
| Asked back when needed | 5 of 7 | 6 of 7 | 4 of 7 | 6 of 7 |
| Text questions answered completely (judge) | 5 of 8 | 8 of 8 | 6 of 8 | 8 of 8 |
| Combined questions answered completely (judge) | 2 of 5 | 3 of 5 | 3 of 5 | 2 of 5 |
| Quotes word for word in the named report | 100% (169 of 169) | 100% (163 of 163) | 100% (130 of 130) | 100% (167 of 167) |
| Quoted passages that help (judge) | 88.5% (46 of 52) | 90.6% (48 of 53) | 90.2% (37 of 41) | 75.0% (42 of 56) |
| Time, median and 95th percentile | 1.8 s and 4.4 s | 1.6 s and 4.0 s | 1.8 s and 5.5 s | 1.9 s and 4.0 s |
| Cost of the app's answers | $0.0320 | $0.0315 | $0 | $0.0315 |

Claude gives slightly different answers each time. A run between the first two, with both fixes and one prompt
sentence less, had 23 of 27 right results, 7 of 8 complete text questions and 72.2% helpful passages. A difference of one or
two questions between columns means nothing. The first three columns use the first records, and the last one the new records.

**The free model is good enough to answer first.** It calculates as well as Claude Haiku and declines questions just
as reliably. It may be weaker in two ways, though the groups are small: it failed one follow-up, and it asked back in only 1 of the 4 unclear follow-ups,
while Claude did so in 3.

- *Right calculation* compares with the same calculation over the app's own records. It shows
  whether the app understood the question. A wrong filter that gives the same number passes, so *on the same
  reports* checks the reports behind it too.
- *Right result* compares with the labels of B and C, so the records must be right too.
- The abstention numbers include questions that ask for a fact that no matching report states.

### Finding reports by text

The mean over the 8 text questions. Ten results cannot hold all relevant reports of one question, so 0.979 is the
highest possible recall.

| Ranking of the 10 best reports | Recall, first run | Recall, after the fixes | First relevant report (MRR), after the fixes |
| --- | --- | --- | --- |
| Words only | 0.802 | 0.802 | 0.618 |
| Meaning only | 0.177 | 0.885 | 0.812 |
| Words and meaning, as the app uses them | 0.781 | 0.958 | 0.875 |

The app itself reached 0.615 and then 0.760 with Claude Haiku, and 0.969 with the free model. Claude is lower than the plain
ranking because it first limits the reports, for example to lightning reports, and answered one question as a calculation.

### Mistakes that this found and that are fixed

1. **Search by meaning did not work while paid credits were used.** The free version of the embedding model treats each
   text as a search query and the paid version does not, so the question could not be compared with the stored
   vectors. Every request now names the input type.
2. **"How many of those were from tornadoes?" after a total of deaths counted reports.** The follow-up prompt now says
   that the measure stays. New examples outside the benchmark were right too.

### Failures of the first records

| Question | Problem | Cause |
| --- | --- | --- |
| Which tornado had the highest rating, and what got damaged? | Names one of two EF5 tornadoes | The record of SD-0214 has no rating |
| Exactly how many people were injured in total in June 2025? | 3 instead of 23, marked as partial | The record of SD-0249 misses 20 injuries |
| Average property damage for tornado reports that damaged businesses? (follow-up) | Says that no amount is stated | The record of SD-0221 does not list businesses |
| Which state has the most flood reports? (alone, and combined with a description) | Often counts flash floods and coastal floods too, which gives Texas and not Kentucky | The word is open, and the model does not always read it in the same way. The answer shows the filter that it used |
| How many of those were from tornadoes? (follow-up) | Free model only: ends with an error | Its plan had a wrong date, twice, so the check of the app refused it. No wrong number is shown, and asking again can help |
| Is that more than the neighboring state? Try it again for the bigger ones. (follow-ups) | Free model only: says that the reports do not answer this | Should have asked back |
| Which of those was the biggest? (follow-up) | Picks the month with the most wildfire reports | Should have asked back. The answer shows how it was understood |
| Did anyone die at a beach or in the ocean, and what were the circumstances? | Lists all 19 reports with deaths, and describes only some | Read as a calculation with a description, not as a search |

With the new records, the first three of these are fixed: the app finds both EF5 tornadoes, counts all 23 injuries
and knows the amount. Three wrong results of 27 remain. Two are about the open word "flood", and one
follow-up was read in another way than before. The judge also found fewer quoted passages helpful, 42 of 56 instead of 48 of 53.
In an earlier run with nearly the same records it was 54 of 58, so this number moves a lot between runs.

## Records

All 300 exported records have a valid form, and every quote stands word for word in its report.

The first evaluation showed that the records rarely invent something but miss facts. Issue #38 therefore changed the extraction:
clear definitions in the prompt, a second reading of each report, word searches that ask for another look, and Claude Haiku 5.5
instead of the free model.

**One rule changed in the labels.** The project owner decided that a road which is only flooded, blocked or closed is
not damaged. The coding agent, Claude Opus 5.5, read the reports with a possible road damage again and set 50 of the 300 road labels by
this rule before it saw the new records of those reports. All numbers here use
the changed labels, also those of the first records. No question of the test set is about roads.

### Reports that did not shape the prompt

The prompt was improved on every third report (100), and then measured once on the other 200:

| 200 reports | First records | New prompt, free Nemotron | New prompt, Claude Haiku 5.5 |
| --- | --- | --- | --- |
| Event type | 82.2% (148 of 180) | 85.0% (153 of 180) | 93.3% (168 of 180) |
| Damage found (recall) | 71.4% (142 of 199) | 88.4% (176 of 199) | 94.0% (187 of 199) |
| Damage that is right (precision) | 79.3% (142 of 179) | 93.6% (176 of 188) | 91.2% (187 of 205) |
| Damage, F1 | 0.751 | 0.910 | 0.926 |

Two steps can be told apart. The new prompt, the second reading and the checks, still with the free model, brought most of
the gain in damage (F1 0.751 to 0.910) but little for the event type (+2.8 points). Claude Haiku 5.5 brought most of the gain in
event types (+8.3 points) and a little more damage (0.926).

This is the fairest comparison. Two things weaken it: the mistakes of the first records were counted over all 300
reports before, and their kinds guided the new prompt.

Afterwards the mistakes in these 200 reports were read too. Four event definitions (Hail, Strong Wind, Dust Storm and
Lightning) and a few checks in the code were corrected, and everything was extracted again.

### The final records

These numbers are **not blind** anymore, for the reason above.

| All 300 reports | First records | New records | Values that the reports state, new | Left out, disputed |
| --- | --- | --- | --- | --- |
| Event type | 81.1% (206 of 254) | 94.9% (241 of 254) | 94.8% (239 of 252) | 46 |
| Deaths | 98.7% (294 of 298) | 99.0% (295 of 298) | 93.5% (29 of 31) | 2 |
| Injuries | 98.7% (294 of 298) | 99.0% (295 of 298) | 90.6% (29 of 32) | 2 |
| Property damage | 99.7% (294 of 295) | 100% (295 of 295) | 100% (11 of 11) | 5 |
| Hail size | 99.3% (290 of 292) | 100% (292 of 292) | 100% (16 of 16) | 8 |
| Wind speed | 98.3% (291 of 296) | 99.7% (295 of 296) | 100% (103 of 103) | 4 |
| Tornado rating | 99.0% (297 of 300) | 99.3% (298 of 300) | 94.9% (37 of 39) | 0 |

| | First records | New records |
| --- | --- | --- |
| Event type, mean F1 of the classes | 0.675 | 0.938 |
| Damaged categories, precision | 76.5% (202 of 264) | 91.5% (292 of 319) |
| Damaged categories, recall | 67.3% (202 of 300) | 97.3% (292 of 300) |
| Damaged categories, F1 | 0.716 | 0.943 |
| Reports without an event type | 21 | 2 |
| Values that their quote supports (judge) | 99.0% (770 of 778) | 98.9% (862 of 872) |
| Summaries without unsupported statements (judge) | 98.3% (295 of 300) | 97.7% (293 of 300) |

What still goes wrong:

- **Event type.** 13 differences, mostly between neighbors such as Flash Flood and Flood.
- **Damaged categories.** 27 entries that the models do not have, 9 of them under `other`. Some name a building whose
  type the report leaves open.
- **Single values.** 9 values differ in all. Examples are two deaths in SD-0072, which the report names one by one, and a
  tornado with several ratings in SD-0225. The app leaves them empty.

The new records come from a Claude model, like the labels. They may therefore agree more easily than two independent models would.

**The second reading changes little with Claude Haiku 5.5.** Over all 300 reports it added 13 damage categories (4 right, 5 wrong,
4 disputed) and removed 7 (2 right, 4 wrong, 1 disputed). It corrected one event type and spoiled another. Its effect with the
free model was not measured on its own.

The project owner checked all 300 records by hand on 2026-12-16. Of 2,738 values, 2,711 were right (99.0%) and 27 wrong, in 23 reports.
After the text was read again, 14 fields in 11 reports were corrected by hand: deaths, injuries, one damage amount, one wind speed, two
tornado ratings, one event type and three damage entries. The other marks were kept: the record matched the text or a rule (see
`docs/decision.md`). The evaluation above ran on the records before this correction.

## Against the proposed targets

The targets come from [section 12.10](PROJECT_SPEC.md#1210-proposed-targets-and-reporting) of the specification.

The new records, with Claude Haiku 5.5:

| Metric | Target | Measured | Met |
| --- | --- | --- | --- |
| Valid records, all IDs, exact quotes | 100% | 100% | Yes |
| Accuracy of a field | 95% | 99.0% to 100%, and event type 94.9% | Nearly, for event type |
| Missing values left empty | 95% | 99.5% or more | Yes |
| Right kind of answer | 90% | 96.2% | Yes |
| Recall of the 10 best reports | 90% | 95.8% for the combined ranking, 78.1% in the app | Partly |
| Right result of calculations | 90% | 88.9% | Nearly |
| Valid citations | 100% | 100% | Yes |
| Passages that help to answer | 95% | 75.0% | No |
| Abstention recall | 95% | 100% | Yes |
| Abstention precision | 90% | 100% | Yes |
| Declined although it could be answered | At most 10% | 0% | Yes |

## What was not measured

- No person checked the labels, the questions or the verdicts. A person checked the records only after the evaluation.
- B, C, the model that extracted the new records and the paid app model are all Claude models from one developer, so they can share mistakes. The free app model
  is from NVIDIA. C also audited the questions before it judged the answers.
- Disputed cases are left out, so the test set is easier than real use.
- RAGAS was not used. The judge with a fixed form covers support and completeness.
- The app does not log the filters of a plan for scoring, so they are only checked through the result.
- The page is not part of the score. Its states, accessibility and two live questions were checked with
  scripts in a real browser when it was built. `npm --prefix frontend test` covers its text functions.

## Run it again

See [the README](../README.md#evaluation). Replies are kept, so an interrupted run continues.
