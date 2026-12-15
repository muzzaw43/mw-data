# Card database updater

`mtg_cards_slim.json` is the card database the deck tracker app reads (`dbUrl` in the data repo's config).

- **build_slim.py** rebuilds it from MTGJSON AtomicCards (one entry per card, one Commander legality per card).
- **.github/workflows/update-cards.yml** runs it weekly and on demand. It writes `staging/mtg_cards_slim.json` and `staging/SUMMARY.md` and never touches the live file by itself.
- To go live: Actions → *Update card database* → *Run workflow* with **publish** ticked. That copies the staged file over `mtg_cards_slim.json`.
- **watch.txt** lists cards the summary reports on (is it in the new file? in the live file?).
- **test_build_slim.py** turns the live file back into MTGJSON form, rebuilds it and requires an exact match. It also runs in the workflow before each build.

Output format: `{"Card Name": [face, ...]}`, compact JSON, no trailing newline, `commanderLegal` true only when MTGJSON says Legal.

## Set codes (`sets`)

Every face record ends with `"sets": [...]`: the set codes the card was printed in, taken from MTGJSON AtomicCards `printings` (all sets MTGJSON lists, promos and online-only included), with duplicates removed and ordered **oldest to newest** by release date from MTGJSON `SetList.json` (ties and any code missing from SetList sort alphabetically; if SetList cannot be downloaded the build falls back to alphabetical and says so in SUMMARY.md). Double-faced cards carry the same list on each face. It is the last key, so all existing fields, key names and order are unchanged; anything reading the file by key name keeps working.

Example: `Sol Ring` -> `"sets": ["LEA", "LEB", ...]`. To find the Star Trek sets for a card, look for `TRK` / `TRC` in `sets`.

SUMMARY.md reports how many cards have sets, any cards with an empty list, the file size against the live file (and flags it if more than 40% bigger), and spot checks (Kurn, Son of Mogh must list TRC; Cha'DIch Investigator must list TRK; Sol Ring must list many sets). The build refuses to stage if more than 2% of cards have no set codes.

`test_build_slim.py` also checks `sets` (dedupe, ordering, every face). Until the live file has `sets`, the round trip ignores that one field; once it does, the round trip must match exactly, `sets` included.

## Automatic schedule

The workflow runs **every day at 03:17 UTC**. `needs_update.py` decides whether to do anything:
- **Mondays:** always rebuild (weekly refresh).
- **Other days:** rebuild only if a set released in the last 45 days still has cards that are not in the live file (a new set that MTGJSON has not fully registered yet). Once every card is in, the daily runs do nothing until the next Monday or the next set.

A scheduled rebuild goes straight to the live file, but only if the sanity checks pass and fewer than 50 non-"A-" cards would disappear. Nothing is committed when nothing changed.
Manual runs still work as before: run without *publish* to stage a file, with *publish* to put the staged file live.
