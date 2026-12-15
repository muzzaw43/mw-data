"""Self-test: turn the live slim file back into MTGJSON-style atomic cards, rebuild it, and require an exact match.
Also checks the legality rules and the "sets" field (dedupe, order, per face) on a few hand-made cards.
While the live file has no "sets" yet (before the first publish with set codes), "sets" is ignored in the comparison."""
import json
import sys

import build_slim as B


def to_atomic(slim):
    data = {}
    for name, faces in slim.items():
        out = []
        for f in faces:
            a = {k: v for k, v in f.items() if k not in ("commanderLegal", "colorIdentity", "colors", "keywords", "name")}
            a["name"] = name
            a["colorIdentity"] = [x for x in f.get("colorIdentity", "").split(", ") if x]
            a["colors"] = [x for x in f.get("colors", "").split(", ") if x]
            if f.get("keywords"):
                a["keywords"] = f["keywords"].split(", ")
            if "sets" in f:
                a["printings"] = list(f["sets"])
            a["legalities"] = {"commander": "Legal" if f["commanderLegal"] else "Banned"}
            out.append(a)
        data[name] = out
    return {"meta": {"date": "test"}, "data": data}


def main(path):
    old = json.load(open(path, encoding="utf-8"))
    # set_dates=None keeps the source order, so a file that already has "sets" must round-trip exactly
    new = B.build(to_atomic(old))
    has_sets = any("sets" in f for fs in old.values() for f in fs)
    if not has_sets:
        print("live file has no sets field yet: ignoring sets in the comparison")
        for fs in new.values():
            for f in fs:
                f.pop("sets", None)
    bad = [n for n in old if new.get(n) != old[n]]
    print(f"round trip: {len(old)} cards, {len(bad)} differ")
    for n in bad[:5]:
        print(" ", n, "\n   old", old[n], "\n   new", new.get(n))
    # legality rules
    card = lambda lg: {"data": {"X": [{"layout": "normal", "manaValue": 1, "type": "Instant", "legalities": lg}]}}
    cases = [({"commander": "Legal"}, True), ({"commander": "Banned"}, False), ({"commander": "Not Legal"}, False), ({}, False), ({"modern": "Legal"}, False)]
    for lg, want in cases:
        got = B.build(card(lg))["X"][0]["commanderLegal"]
        assert got == want, (lg, got, want)
    print("legality rules ok")
    # sets field: unique, oldest to newest, ties/unknown alphabetical, every face, other fields and key order untouched
    mk = lambda pr: {"data": {"Y": [{"layout": "transform", "faceName": "Y1", "side": "a", "manaValue": 2, "type": "Creature", "printings": pr, "legalities": {"commander": "Legal"}},
                                       {"layout": "transform", "faceName": "Y2", "side": "b", "manaValue": 2, "type": "Land", "printings": pr, "legalities": {"commander": "Legal"}}]}}
    dates = {"AAA": "2000-01-01", "ZZZ": "1993-08-05", "MMM": "2000-01-01"}
    got = B.build(mk(["MMM", "ZZZ", "AAA", "MMM", "QQQ", "BBB"]), dates)["Y"]
    assert [f["sets"] for f in got] == [["ZZZ", "AAA", "MMM", "BBB", "QQQ"]] * 2, [f["sets"] for f in got]
    assert B.build(mk(["MMM", "ZZZ", "AAA"]), {})["Y"][0]["sets"] == ["AAA", "MMM", "ZZZ"]
    assert B.build(mk(["MMM", "ZZZ", "MMM"]))["Y"][0]["sets"] == ["MMM", "ZZZ"]
    assert B.build(mk(None), dates)["Y"][0]["sets"] == []
    assert list(got[0].keys())[-2:] == ["commanderLegal", "sets"], list(got[0].keys())
    print("sets rules ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "mtg_cards_slim.json"))
