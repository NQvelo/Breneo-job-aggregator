# Recommendation outcomes

Run `python manage.py match_metrics --days 28` on the aggregator. The default excludes the last seven days so every card gets its full outcome window. Add `--include-recent` to check ingestion. Recent rates are incomplete. A null rate means no eligible observations.

* Count the first home impression per candidate, job and Georgian calendar day after at least half of the card is visible for one second. Detail views remain an independent learning signal.
* Compare rank against the same returned cards sorted by base percentage, posting date and ID. A smaller rank means promoted. This measures reordering within the delivered set and excludes changes in which cards were selected.
* Credit a save or confirmed application to the latest recorded impression for that candidate and job in the preceding seven days. Exclude previously saved cards from the save denominator. Both actions can count. Later removal or withdrawal leaves the historical event intact.
* Direct and related cards are grouped separately. Daily refresh deletes impression records after 90 calendar days. The report contains aggregate counts only.

Differences in observed conversion rates can reflect position and audience. Estimating causal lift requires randomized comparison. The report does not automatically tune thresholds or weights.
