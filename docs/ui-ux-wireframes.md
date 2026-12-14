# Storm Desk UI and UX wireframes

Status: implemented in `frontend/src/`. Source: [Project specification, §11.2](PROJECT_SPEC.md#112-single-page-dashboard). Target user: an underwriter exploring the supplied reports. The [API result contract](api-specification.md#post-ask) defines matching IDs, evidence, map points, and answer states.

## Visual design

The look follows the [reference that the project owner chose](https://styles.refero.design/style/e9fff87a-63ce-4c19-840f-98233db62f58): warm, flat and quiet, like paper. The name, mark and layout are Storm Desk's own. The values are at the top of `frontend/src/styles.css`.

| Part | Rule |
| --- | --- |
| Surfaces | Cream canvas `#faf8f5`, white cards and fields, `#e8e6e1` for soft fills, 1 pixel borders `#d1d1cd`. One faint shadow, on the question box, the loading card and the map buttons. |
| Text | Inter, installed with the page. 12, 14 and 16 pixels in weights 400 and 500. Only the name on the start page is larger. |
| Teal `#016a71` | Only for evidence that the answer uses, the selection, the focus and hover on evidence. Before the first answer, pins are gray. |
| Shapes | Round buttons and report IDs, 16 pixel corners for cards, 12 for smaller ones. |

The reference uses `#92918b` for hint text and `#d1d1cd` around fields. Both are too weak to read or see easily, so hints are `#72706b` (4.6:1 or more) and the question box has a `#92918b` border (3:1). Errors have an icon and a dark border instead of a new color.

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

Then the conversation and the map stand side by side:

```text
+-----------------------------------------------------------------------+
| Storm Desk                                                            |
| Questions       [New conversation] | Map       (o) used  ( ) match    |
|                    ( the question )| +------------------------------+ |
| "Understood as"                    | | Countries and US states      | |
| Answer: result with units          | |                              | |
| Evidence: [quote] [quote] (> more) | |                              | |
| Filter: how the question was read  | |                              | |
| Limits of this answer              | |                              | |
| [ Ask a follow-up ...          (^)]| +------------------------------+ |
|                                    | 9 of 10 ... to plot              |
| Matching reports (10)                             (o) used  ( ) match |
| ID  State  County  Date  Time  Event  Rating  Damaged  Wind  Hail ... >
| ...                                              Previous 1-25  Next  |
| Reports left out (7)                                                  |
| [ the same columns                                                  ] |
+-----------------------------------------------------------------------+
```

A source, a report ID in an answer, a row or a pin opens the report viewer. From 1,200 pixels it stands at the right edge and the page makes room. On smaller screens it covers the page as a modal dialog. Pins take no keyboard focus, since up to 300 of them would stand in the way: the table opens the same reports. It shows the record, the original text with marked quotes, and the extracted values. `Escape` closes it and returns the focus. The table shows every field of a report, with sortable columns and 25 rows a page. It scrolls inside its frame, and the titles and report IDs stay in view.

An answer has four parts with a title each: Answer, Evidence, Filter and Limits of this answer. Four pieces of evidence are shown at once and the rest on request. If the answer itself consists of quotes, Evidence only points to them. A question back to the user has no titles.

If a filter could not be checked for some reports, the limits of the answer link to a second table with them. Matching reports without a value for the requested number stay in the first table, with an empty dot. The map shows only matching reports.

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
