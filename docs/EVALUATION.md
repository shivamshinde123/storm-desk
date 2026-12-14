# Evaluation

Measured on 2026-12-13 over all 300 supplied reports. The numbers are copied from the reports that
`evaluation.evaluate` wrote. The [technical design](technical-design-document.md#evaluation-and-verification)
explains the method.

**How to read this:** two AI models made the expected answers. No person checked them. They are
useful to compare and to find mistakes, but they are not proof of accuracy. Most groups hold 3 to 11
questions, so one question can move a percentage by 9 to 33 points.

## Who did what

| Role | Model | Task |
| --- | --- | --- |
| A, records | `nvidia/nemotron-3.5-super-vl:free` | Extracted the 300 records |
| A, answers | `nvidia/nemotron-3.5-super-vl:free`, or `anthropic/claude-haiku-5.5` at the free limit | Answers questions in the app |
| B | `anthropic/claude-sonnet-5.5` | Labels reports and writes questions |
| C | `anthropic/claude-haiku-4.5` | Labels the same reports and reads the same questions on its own, and later judges passages, values and summaries |
| Code | Python | Compares the labels, calculates every expected number, and scores |

The benchmark was frozen at 22:39 UTC, before the app answered any of its questions. The SHA-256 of
`questions.jsonl` starts with `85a64ef1`, and that of `labels.jsonl` with `b225932f`. The files stay in
`data/evaluation/`, outside Git, since they quote the supplied reports.

The whole evaluation cost about $3.85 in paid credits, within the $4 that the project owner approved.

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

| | First run, Claude Haiku 5.5 | Final code, Claude Haiku 5.5 | Final code, free Nemotron |
| --- | --- | --- | --- |
| Failed to answer | 0 of 52 | 0 of 52 | 1 of 52 |
| Right kind of answer (route) | 94.2% (49 of 52) | 96.2% (50 of 52) | 92.3% (48 of 52) |
| Right calculation | 92.6% (25 of 27) | 92.6% (25 of 27) | 96.3% (26 of 27) |
| On the same reports | 92.6% (25 of 27) | 92.6% (25 of 27) | 96.3% (26 of 27) |
| **Right result** | **81.5% (22 of 27)** | **81.5% (22 of 27)** | **85.2% (23 of 27)** |
| Follow-ups calculated rightly | 7 of 8 | 8 of 8 | 7 of 8 |
| **Abstention recall** | **100% (17 of 17)** | **100% (17 of 17)** | **100% (17 of 17)** |
| **Abstention precision** | **94.4% (17 of 18)** | **94.4% (17 of 18)** | **94.4% (17 of 18)** |
| Declined although it could be answered | 3.8% (1 of 26) | 3.8% (1 of 26) | 3.8% (1 of 26) |
| Asked back without need | 0 of 26 | 0 of 26 | 0 of 26 |
| Asked back when needed | 5 of 7 | 6 of 7 | 4 of 7 |
| Text questions answered completely (judge) | 5 of 8 | 8 of 8 | 6 of 8 |
| Combined questions answered completely (judge) | 2 of 5 | 3 of 5 | 3 of 5 |
| Quotes word for word in the named report | 100% (169 of 169) | 100% (163 of 163) | 100% (130 of 130) |
| Quoted passages that help (judge) | 88.5% (46 of 52) | 90.6% (48 of 53) | 90.2% (37 of 41) |
| Time, median and 95th percentile | 1.8 s and 4.4 s | 1.6 s and 4.0 s | 1.8 s and 5.5 s |
| Cost of the app's answers | $0.0320 | $0.0315 | $0 |

Claude gives slightly different answers each time. A run between these two, with both fixes and one prompt
sentence less, had 23 of 27 right results, 7 of 8 complete text questions and 72.2% helpful passages. A difference of one or
two questions between columns means nothing.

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

### Failures that remain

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

## Records

All 300 exported records have a valid form, and every quote stands word for word in its report. The records did not change between the runs.

| Field | All values | Values that the reports state | Missing values left empty | Left out, disputed |
| --- | --- | --- | --- | --- |
| Event type | 81.1% (206 of 254) | 81.0% (204 of 252) | 100% (2 of 2) | 46 |
| Deaths | 98.7% (294 of 298) | 90.3% (28 of 31) | 99.6% (266 of 267) | 2 |
| Injuries | 98.7% (294 of 298) | 87.5% (28 of 32) | 100% (266 of 266) | 2 |
| Property damage | 99.7% (294 of 295) | 90.9% (10 of 11) | 100% (284 of 284) | 5 |
| Hail size | 99.3% (290 of 292) | 87.5% (14 of 16) | 100% (276 of 276) | 8 |
| Wind speed | 98.3% (291 of 296) | 96.1% (99 of 103) | 99.5% (192 of 193) | 4 |
| Tornado rating | 99.0% (297 of 300) | 92.3% (36 of 39) | 100% (261 of 261) | 0 |

| | |
| --- | --- |
| Event type, mean F1 of the classes | 0.675 |
| Damaged categories | Precision 76.9% (203 of 264), recall 59.2% (203 of 343), F1 0.669, 38 disputed |
| Values that their quote supports (judge) | 99.0% (770 of 778) |
| Summaries without unsupported statements (judge) | 98.3% (295 of 300) |

The records rarely invent something, but they miss facts. This is the weakest part:

- **Event type.** Of 48 differences, 15 are records without an event type, such as a rip current and two droughts. Most others are
  neighbors whose border the texts leave open: 9 times the app says Thunderstorm Wind and the models High
  Wind, 5 times Winter Storm and Heavy Snow, 5 times Heat and Excessive Heat. The models also disputed 46 event types between themselves.
- **Damaged categories.** The records miss 45 roads, 26 power lines and 21 homes. A part of that is a question of
  definition, since a flooded or closed road is not always a damaged one. The records use `other` 55 times where
  the models do not.
- **Single values.** Examples are 20 injuries in SD-0249 and the EF5 rating in SD-0214, which have no value in the records.

## Against the proposed targets

The targets come from [section 12.10](PROJECT_SPEC.md#1210-proposed-targets-and-reporting) of the specification.

The final code, with Claude Haiku 5.5. With the free model the verdicts are the same, except that the app itself reaches the target for the recall of the 10 best reports (96.9%):

| Metric | Target | Measured | Met |
| --- | --- | --- | --- |
| Valid records, all IDs, exact quotes | 100% | 100% | Yes |
| Accuracy of a field | 95% | 98.3% to 99.7%, but event type 81.1% | Not for event type |
| Missing values left empty | 95% | 99.5% or more | Yes |
| Right kind of answer | 90% | 96.2% | Yes |
| Recall of the 10 best reports | 90% | 95.8% for the combined ranking, 76.0% in the app | Partly |
| Right result of calculations | 90% | 81.5% | No |
| Valid citations | 100% | 100% | Yes |
| Passages that help to answer | 95% | 90.6% | No |
| Abstention recall | 95% | 100% | Yes |
| Abstention precision | 90% | 94.4% | Yes |
| Declined although it could be answered | At most 10% | 3.8% | Yes |

## What was not measured

- No person checked the labels, the questions or the verdicts.
- B, C and the paid app model are all Claude models from one developer, so they can share mistakes. The free app model
  is from NVIDIA. C also audited the questions before it judged the answers.
- Disputed cases are left out, so the test set is easier than real use.
- RAGAS was not used. The judge with a fixed form covers support and completeness.
- The app does not log the filters of a plan for scoring, so they are only checked through the result.
- The page is not part of the score. Its states, accessibility and two live questions were checked with
  scripts in a real browser when it was built. `npm --prefix frontend test` covers its text functions.

## Run it again

See [the README](../README.md#evaluation). Replies are kept, so an interrupted run continues.
