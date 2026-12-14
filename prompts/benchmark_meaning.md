THE DATA
300 storm reports from the United States, dated {first} to {last}. One storm can have several
reports. Each report has an id such as SD-0001, a state, a county, a date, a time and a text. These
facts were taken from the texts: event_type ({events}), deaths, injuries, property_damage_usd,
hail_size_in, wind_speed_mph, tornado_rating (EF0 to EF5) and damaged ({assets}). A text often does
not state a fact, and the fact is then missing, not zero. Everything else that a report tells is
only in its text. States with reports: {states}.

THE MEANING OF A QUESTION
kind:
- calculation: the facts above answer it by counting, adding, averaging, comparing or listing.
- text: someone must read the texts to answer it, for example how people were rescued.
- both: a calculation finds the report or group, and the question also asks what the texts say
  about it.
- unanswerable: no storm report could answer it, such as insurance payments, forecasts, or how many
  separate storms there were.
- ambiguous: it has several meanings with different answers, and nothing tells which one is meant.
  "The worst storm" can mean damage, deaths or wind.

intent, for calculation and both, otherwise null:
- conditions: what a report must meet. All of them apply together. state, county, event_type,
  tornado_rating and damaged take eq or ne. A date is YYYY-MM-DD, and a month is gte its first day
  and lt the first day of the next month. Give a hail size as inches or as "golf ball", and a wind
  speed as "80 mph" or "60 knots", as in the question. "Tornado reports" is event_type eq Tornado.
  "With injuries" is injuries gt 0. "Over" is gt, "at least" is gte.
- operation: count, sum, average, minimum, maximum, percentage or list. "Which reports" is list.
- field: the fact that is added, averaged, compared or listed. Null to count or list reports. With
  list and a field, the list holds only the reports that state it.
- share: for percentage only, the condition whose share is asked. conditions then hold only the
  group of reports. "What percentage of Ohio reports mention injuries over 0" has state eq Ohio in
  conditions and injuries gt 0 in share.
- group_by: for "by state", "per month" or "which state has the most". Otherwise null.
- rank and top: "which state has the most" is rank highest and top 1. "The five reports with the
  highest wind" is list with field wind_speed_mph, rank highest and top 5. Otherwise both null. The
  single highest value is operation maximum, with rank and top null.

insists_on_complete: true only if the question demands the exact or complete figure for every
report, also those that do not state it. Otherwise false.
