#!/usr/bin/env python3
"""Rebuild mtg_cards_slim.json from MTGJSON AtomicCards (one entry per card, one legality per card).

Usage:
  python build_slim.py --out staging/mtg_cards_slim.json --summary staging/SUMMARY.md
  python build_slim.py --source AtomicCards.json.gz --existing mtg_cards_slim.json ...

Output format matches the existing file exactly: {"Card Name": [face, ...]}, compact JSON, no trailing newline.
Each face also ends with "sets": [set codes, unique, oldest to newest] taken from MTGJSON "printings" (dates from SetList.json).
"""
import argparse
import gzip
import io
import json
import os
import sys
import time
import urllib.request

SRC = "https://mtgjson.com/api/v5/AtomicCards.json.gz"
META = "https://mtgjson.com/api/v5/Meta.json"
SETLIST = "https://mtgjson.com/api/v5/SetList.json"
UA = "mw-data-updater (github.com/muzzaw43/mw-data)"


def fetch(url, tries=4):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"could not download {url}: {last}")


def load_source(src):
    if src.startswith("http"):
        raw = fetch(src)
    else:
        with open(src, "rb") as f:
            raw = f.read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8"))


def join(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return ", ".join(str(x) for x in v)
    return str(v)


def order_sets(codes, set_dates):
    """Unique set codes, oldest to newest.
    set_dates maps code -> release date (YYYY-MM-DD); ties and unknown codes sort alphabetically (unknown last).
    set_dates=None keeps the source order (used by the round-trip test); {} gives plain alphabetical."""
    uniq = list(dict.fromkeys(str(c) for c in (codes or []) if c))
    if set_dates is None:
        return uniq
    return sorted(uniq, key=lambda c: (c not in set_dates, set_dates.get(c, ""), c))


def load_set_dates(src):
    """SetList.json (URL or file) -> {code: releaseDate}."""
    raw = fetch(src) if src.startswith("http") else open(src, "rb").read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    j = json.loads(raw.decode("utf-8"))
    return {s["code"]: s.get("releaseDate", "") for s in (j["data"] if "data" in j else j)}


def slim_face(f, name, set_dates=None):
    """One MTGJSON atomic face -> one slim face (same keys/order as the existing file, then the added "sets")."""
    out = {"name": name}
    if f.get("faceName"):
        out["faceName"] = f["faceName"]
    if f.get("side"):
        out["side"] = f["side"]
    out["layout"] = f.get("layout", "normal")
    if f.get("manaCost"):
        out["manaCost"] = f["manaCost"]
    out["manaValue"] = float(f.get("manaValue", 0) or 0)
    if f.get("faceManaValue") is not None:
        out["faceManaValue"] = float(f["faceManaValue"])
    ci = ", ".join(sorted(f.get("colorIdentity") or []))
    if ci:
        out["colorIdentity"] = ci
    cs = ", ".join(f.get("colors") or [])
    if cs:
        out["colors"] = cs
    out["type"] = f.get("type", "")
    if f.get("text"):
        out["text"] = f["text"]
    for k in ("power", "toughness", "loyalty", "defense"):
        if f.get(k) not in (None, ""):
            out[k] = str(f[k])
    kw = join(f.get("keywords"))
    if kw:
        out["keywords"] = kw
    # Card-level Commander legality: only the status "Legal" counts (Banned / Not Legal / missing = not legal).
    out["commanderLegal"] = (f.get("legalities") or {}).get("commander") == "Legal"
    # Added field: every set code the card was printed in (MTGJSON "printings"), unique, oldest to newest.
    out["sets"] = order_sets(f.get("printings"), set_dates)
    return out


def build(atomic, set_dates=None):
    data = atomic["data"] if "data" in atomic else atomic
    out = {}
    for name in sorted(data):
        faces = data[name]
        out[name] = [slim_face(f, name, set_dates) for f in faces]
    return out


def dump(d, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))


def is_legal(faces):
    return all(f.get("commanderLegal") is not False for f in faces)


def sets_section(new, old, size_new, size_old, dated):
    """Report on the added "sets" field: coverage, size, spot checks, empties."""
    faces = [f for fs in new.values() for f in fs]
    L = ["", "## Set codes (new `sets` field)"]
    L.append(f"Order: {'oldest to newest (SetList.json release dates)' if dated else 'ALPHABETICAL (SetList.json not available)'}")
    with_sets = sum(1 for fs in new.values() if any(f.get("sets") for f in fs))
    L.append(f"Cards with at least one set code: **{with_sets}** of {len(new)}; faces with sets: {sum(1 for f in faces if f.get('sets'))} of {len(faces)}")
    L.append(f"Distinct set codes used: {len({c for f in faces for c in f.get('sets', [])})}; total codes written: {sum(len(f.get('sets', [])) for f in faces)}")
    empty = sorted(n for n, fs in new.items() if any(not f.get("sets") for f in fs))
    L.append(f"Cards with an empty `sets` on any face: **{len(empty)}**" + (" - first 25: " + ", ".join(empty[:25]) if empty else ""))
    if size_old:
        pct = (size_new - size_old) / size_old * 100
        L.append(f"File size: **{size_new / 1e6:.2f} MB** (live file {size_old / 1e6:.2f} MB, {pct:+.1f}%)" + ("  - MORE THAN 40% BIGGER, see slimming options below" if pct > 40 else ""))
    else:
        L.append(f"File size: {size_new / 1e6:.2f} MB")
    by = {n: max(len(f.get("sets", [])) for f in fs) for n, fs in new.items()}
    L += ["", "Most printings: " + ", ".join(f"{n} ({c})" for n, c in sorted(by.items(), key=lambda x: (-x[1], x[0]))[:10])]
    fold = {n.casefold(): n for n in new}
    checks = [("Kurn, Son of Mogh", "TRC"), ("Cha'DIch Investigator", "TRK")]
    L += ["", "Spot checks:"]
    for nm, code in checks:
        n = fold.get(nm.casefold())
        got = new[n][0].get("sets", []) if n else None
        L.append(f"- {nm}: " + ("NOT IN FILE" if got is None else f"{'OK' if code in got else 'MISSING ' + code} - {', '.join(got)}"))
    n = fold.get("sol ring")
    got = new[n][0].get("sets", []) if n else []
    L.append(f"- Sol Ring: {len(got)} sets" + (" (OK, many)" if len(got) >= 30 else " (FEWER THAN 30 - CHECK)") + (f"; first 5: {', '.join(got[:5])}; last 5: {', '.join(got[-5:])}" if got else ""))
    # slimming candidates: what basics / many-printing cards cost
    def cost(fs):
        return sum(len(json.dumps(f.get("sets", []), separators=(",", ":"))) - 2 for f in fs)
    basics = [n for n in new if n in ("Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes") or n.startswith("Snow-Covered ")]
    L.append(f"- Size of the `sets` data on basic lands ({len(basics)} cards): {sum(cost(new[n]) for n in basics) / 1e3:.1f} KB; on the 100 cards with most printings: {sum(sorted((cost(fs) for fs in new.values()), reverse=True)[:100]) / 1e3:.1f} KB; total `sets` data: {sum(cost(fs) for fs in new.values()) / 1e6:.2f} MB")
    return L


def summary(new, old, meta, watch, size_new=None, size_old=None, dated=True):
    L = ["# Card database update (staged, not live yet)", ""]
    if meta:
        L.append(f"Source: MTGJSON AtomicCards, build {meta.get('date', '?')} (version {meta.get('version', '?')}).")
    L.append(f"Cards in new file: **{len(new)}**" + (f" (live file has {len(old)})" if old is not None else ""))
    if old is not None:
        added = sorted(set(new) - set(old))
        removed = sorted(set(old) - set(new))
        L.append(f"Added: **{len(added)}**, removed: **{len(removed)}**")
        flagged_new = sum(1 for f in new.values() if not is_legal(f))
        flagged_old = sum(1 for f in old.values() if not is_legal(f))
        L.append(f"Flagged not Commander-legal: **{flagged_new}** (live file: {flagged_old})")
        common = [n for n in new if n in old]
        tf = sorted(n for n in common if is_legal(old[n]) and not is_legal(new[n]))
        ft = sorted(n for n in common if not is_legal(old[n]) and is_legal(new[n]))
        L.append(f"Legality changes: {len(ft)} now legal, {len(tf)} now not legal")
        text_changed = sorted(n for n in common if [f.get("text") for f in new[n]] != [f.get("text") for f in old[n]])
        L.append(f"Rules text changed on {len(text_changed)} existing cards")
        L += ["", "## Watch list"]
        for w in watch:
            L.append(f"- {w}: {'in new file' if w in new else 'NOT in new file'}; {'already in live file' if w in old else 'not in live file'}")
        L += ["", "## Added (first 80)"] + [f"- {n}" for n in added[:80]]
        L += ["", "## Removed (first 40)"] + [f"- {n}" for n in removed[:40]]
        L += ["", "## Now legal (first 60)"] + [f"- {n}" for n in ft[:60]]
        L += ["", "## Now NOT legal (first 60)"] + [f"- {n}" for n in tf[:60]]
        L += ["", "## Rules text changed (first 25)"] + [f"- {n}" for n in text_changed[:25]]
    else:
        L += ["", "## Watch list"] + [f"- {w}: {'in new file' if w in new else 'NOT in new file'}" for w in watch]
    if size_new:
        L += sets_section(new, old, size_new, size_old, dated)
    return "\n".join(L) + "\n"


def sanity(new, old):
    problems = []
    if len(new) < 30000:
        problems.append(f"only {len(new)} cards (expected 30,000+)")
    for must in ("Sol Ring", "Lightning Bolt", "Black Lotus"):
        if must not in new:
            problems.append(f"missing {must}")
    if new.get("Sol Ring") and not is_legal(new["Sol Ring"]):
        problems.append("Sol Ring flagged not legal")
    if old is not None and not (0.9 * len(old) <= len(new) <= 1.2 * len(old)):
        problems.append(f"card count {len(new)} is far from the live file's {len(old)}")
    nosets = sum(1 for fs in new.values() if not any(f.get("sets") for f in fs))
    if nosets > 0.02 * len(new):
        problems.append(f"{nosets} cards have no set codes (MTGJSON printings missing?)")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=SRC)
    ap.add_argument("--out", default="staging/mtg_cards_slim.json")
    ap.add_argument("--summary", default="staging/SUMMARY.md")
    ap.add_argument("--existing", default="mtg_cards_slim.json")
    ap.add_argument("--watch", default="watch.txt")
    ap.add_argument("--setlist", default=SETLIST, help="SetList.json (URL or file) for release-date ordering of the set codes")
    ap.add_argument("--force", action="store_true", help="write the output even if the sanity checks fail")
    a = ap.parse_args()

    meta = None
    if a.source.startswith("http"):
        try:
            meta = json.loads(fetch(META).decode("utf-8")).get("meta")
        except Exception as e:  # noqa: BLE001
            print("warning: could not read Meta.json:", e, file=sys.stderr)
    atomic = load_source(a.source)
    if meta is None and isinstance(atomic, dict) and "meta" in atomic:
        meta = atomic["meta"]
    try:
        set_dates = load_set_dates(a.setlist)
    except Exception as e:  # noqa: BLE001
        print("warning: no SetList.json, set codes will be alphabetical:", e, file=sys.stderr)
        set_dates = {}
    new = build(atomic, set_dates)
    old = None
    if a.existing and os.path.exists(a.existing):
        with open(a.existing, encoding="utf-8") as f:
            old = json.load(f)
    watch = []
    if a.watch and os.path.exists(a.watch):
        watch = [l.strip() for l in open(a.watch, encoding="utf-8") if l.strip() and not l.startswith("#")]
    problems = sanity(new, old)
    size_new = len(json.dumps(new, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    size_old = os.path.getsize(a.existing) if a.existing and os.path.exists(a.existing) else None
    text = summary(new, old, meta, watch, size_new, size_old, dated=bool(set_dates))
    if problems:
        text = "# BUILD NOT STAGED\n\n" + "\n".join(f"- {p}" for p in problems) + "\n\n" + text
    os.makedirs(os.path.dirname(os.path.abspath(a.summary)), exist_ok=True)
    with open(a.summary, "w", encoding="utf-8") as f:
        f.write(text)
    if problems and not a.force:
        print("sanity checks failed:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    dump(new, a.out)
    print(f"wrote {a.out}: {len(new)} cards")
    return 0


if __name__ == "__main__":
    sys.exit(main())
