# Storm Desk UI and UX wireframes

Status: implemented in `frontend/src/`. Source: [Project specification, §11.2](PROJECT_SPEC.md#112-single-page-dashboard). Target user: an underwriter exploring the supplied reports. The [API result contract](api-specification.md#post-ask) defines matching IDs, evidence, map points, and answer states.

## Visual design

The look follows the [reference that the project owner chose on 2026-12-16](https://styles.refero.design/style/52a007ed-ad1b-46a6-bd44-b76f91df6d0c): white, flat and quiet, with near-black text and thin gray lines. The name, mark and layout are Storm Desk's own. The values are at the top of `frontend/src/styles.css`.

| Part | Rule |
| --- | --- |
| Surfaces | White page, `#f9f9f9` and `#0000000d` for quiet fills and hover, 1 pixel lines `#0000001a`. A shadow only on the question box and the report panel. |
| Text | The computer's own font. 15 pixels for text, 12 to 14 for details, 20 and 24 for titles. Text `#0d0d0d`, secondary text `#5d5d5d`. |
| Teal `#016a71` | Only for evidence that the answer uses, the selection and the focus. Before the first answer, pins are gray. |
| Shapes | 10 pixel corners for buttons and cards, 14 for the boxes around the conversation and the map, a round question box. |

The reference uses `#8f8f8f` for hints. That is too weak to read on white, so hints are `#767676` (4.5:1). Errors have an icon and a dark border instead of a new color.

## Desktop layout

Before the first question, the question box is the center of the page:

```text
+-----------------------------------------------------------------------+
|                             Storm Desk                                |
|              [ Ask a question about the storm reports  (^)]           |
|                > example questions                                    |
| Map                                                                   |
| [ all reports with coordinates                                      ] |
| All supplied reports (300)                                            |
| [ table                                                             ] |
+-----------------------------------------------------------------------+
```

Then the conversation and the map stand side by side, each in its own box:

```text
+-----------------------------------------------------------------------+
| Storm Desk                                        [New conversation]  |
| Conversation                       | Map                              |
| +--------------------------------+ | +------------------------------+ |
| |               ( the question ) | | | Countries and US states      | |
| | How I read it: the filter      | | |                              | |
| | Result with units [Partial]    | | |                              | |
| | (i) Limits of this answer      | | |                              | |
| | > Evidence  6 reports, 10 ...  | | | (o) used  ( ) match          | |
| | [ Ask a follow-up ...      (^)]| | +------------------------------+ |
| +--------------------------------+ |                                  |
| Matching reports (10)                              [8 more columns]   |
| ID  State  County  Date  Event  Rating  Wind  Damaged                 |
| ...                                              Previous 1-25  Next  |
| Reports left out (7)                                                  |
| ...                                                                   |
+-----------------------------------------------------------------------+
```

A source, a report ID in an answer, a row or a pin opens the report viewer. From 1,200 pixels it stands at the right edge and the page makes room. On smaller screens it covers the page as a modal dialog. Pins take no keyboard focus, since up to 300 of them would stand in the way: the table opens the same reports. It shows the record, the original text with marked quotes, and the extracted values. `Escape` closes it and returns the focus. The table first shows the main fields and any field that the answer cites; `N more columns` shows every field. Columns sort, and a page has 25 rows. It scrolls inside its frame, and the titles and report IDs stay in view.

Every question stays open in the conversation. Under it stands how the app read it: `Understood as` for a reworded follow-up, and `How I read it` with the filter. Then comes the answer, with its status as a small label when it is not a full answer, and the limits of the answer in plain view. Evidence is closed at first and says how many reports and pieces it holds. Opened, it shows one card per report, with its ID, county, first quote and the fields it supports (such as `Damaged ×2`); six at once and the rest on request. A card opens the report panel once, with every quote of that report marked and labeled, and the cited record values tagged `Used`. Below the text, each quote stands beside the field it supports, since overlapping marks can hide that. The table names the question it answers. A question back to the user has no evidence.

If a filter could not be checked for some reports, the limits of the answer link to `Reports left out`, an open section below the table. Matching reports without a value for the requested number stay in the first table, with an empty dot. The map shows only matching reports.

On a narrow layout keep the question, answer, sources, and table usable in a single-column flow, with the map below the answer and above the table. Table columns may use horizontal scrolling with clear headers. The source viewer uses the same selected report ID whether the interaction starts from a citation, row or pin. Its placement can adapt to viewport size.

## Main interaction

```mermaid
flowchart TD
    Ready[Question field and suggested questions] --> Asking[Submit and show loading]
    Asking --> Result{Workflow outcome}
    Result -->|answer or partial| Answer[Answer, limitations, and evidence]
    Result -->|unanswerable or needs clarification| Explain[State limitation or ask focused clarification]
    Result -->|operational error| Retry[Show error and allow retry]
    Answer --> Rows[Matching report table]
    Answer --> Pins[Map points with valid coordinates]
    Answer --> Sources[Expandable source list]
    Answer -->|follow-up| Asking
    Rows --> Viewer[Open shared report viewer]
    Pins --> Viewer
    Sources --> Viewer
    Retry --> Ready
    Explain -->|new question or short reply| Ready
```

1. Enter a question or use an example question for an enabled route. Suggested questions cover analytics, text search and a hybrid question.
2. Read the answer, units, dataset scope, and coverage or caveat. The answer should be visible before the table and map compete for attention.
3. Expand sources or open a table row or pin. Show the original narrative and report ID. Highlight the exact quote if present. Label evidence based on a CSV field as metadata. If there is an accompanying narrative excerpt, present it as context for inspection.
4. Ask a follow-up in the same question field, such as `What about Texas?`. Keep the earlier questions and answers visible above it, and send the last five with the request. If the returned `question` differs from what the user typed, show it above the answer. `Ask without the earlier questions` next to it sends the typed question again on its own, if the app linked it to the conversation by mistake. The button also stands below a question of the app. `New conversation` clears the earlier turns. The table and map show the latest answer.
5. Use table controls to inspect results. The underlying exact cohort or ranked match set remains the one returned by the API. Visible page size or sorting does not reduce the map cohort or answer evidence.

## States and example text

| State | UI behavior | Proposed text |
| --- | --- | --- |
| Initial | Show the labeled question field, suggested questions, and all reports on the map and in the table. | `Ask a question about the storm reports` |
| Loading | Keep the question visible and announce that a question is being processed. | `Checking the supplied reports…` |
| Answerable | Show scoped answer, sources, matching table and valid pins. Identify an exact result or a ranked hit list. | `Ranked matches. Other relevant reports may exist.` |
| Partial | Show the supported portion and explain the missing portion with known/eligible coverage where available. | `2 of 4 matching reports state a damage amount.` |
| Exact zero matches | An explicit count of zero may be shown. The table and map have no matches to display. | `No reports match the specified filters.` |
| All relevant values unknown | Explain missing coverage and disclose any extraction failure that affects the result. Keep the matching rows if the API supplies them. Show null values as `Not reported`, or `Unclear` if the text may give a value that extraction could not settle. | `No supported wind speeds are available for the matching reports.` |
| Follow-up answered | Show the complete question that was answered, next to what the user typed. Below the latest one, let the user ask again without the conversation. | `Understood as: What was the highest wind speed in Texas?` `Ask without the earlier questions` |
| Unanswerable | Show the limitation, with any actual evidence available. | `The supplied reports do not contain insurer claim payments.` |
| Needs clarification | Show the question of the app as a question, not as an answer, and keep the input focused. A short reply is enough, since it is sent as a follow-up. | `Should “worst” mean damage, casualties, or wind speed?` |
| Processing or dependency error | Show a safe error message and an available retry action. Maintain access to report detail when the data is ready. | `The question could not be processed. Try again.` |
| Missing coordinates | Show the plotted versus matching count. Retain all matching rows. | `0 of 3 matching reports have coordinates to plot.` |
| Map error | Show an inline fallback where the map would be. Keep the table and report viewer available. | `The map could not be displayed. Open reports from the table.` |

The map has pan and zoom, and shows countries and US states with their names, up to the whole Earth. Pins use only source-provided coordinates. No external basemap tiles or geocoding apply. Use accessible labels, visible focus, adequate contrast, keyboard-operable controls, and status announcements for loading and errors. Provide access to every matching report without requiring map interaction. Verify focus, zoom and screen-reader behavior during UI validation. An optional collapsed technical view may show safe route and timing details if implemented. Do not expose credentials or unrestricted traces.
