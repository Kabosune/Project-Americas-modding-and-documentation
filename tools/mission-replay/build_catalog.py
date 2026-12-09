#!/usr/bin/env python3
"""Build docs/mission-replay/{missions,checkpoints}.csv from the text dumps.

Inputs (all produced by the other tools in this folder):
  --text      text_dump TSV of data.rpf american_final.rpf (text_data_lang0.tsv)
  --labels    label_resolve TSV (labels_resolved*.tsv)
  --objlabels table_map objective_labels.tsv (optional, hard ID->table links)
  --extra-ids extra confirmed IDs, one per line (optional)
  --saves     save_headers TSV from `saves` subcommand (optional, flow order evidence)

Mission IDs come from the global text table (898): a label X is a mission if
PROG_X_DESC_REPLAY exists (the in-game replay/progress description), or if X
and X_DESC / X_DESC_PM exist and X's prefix is a known strand prefix.
Launch variants are other labels X_<SUFFIX> in 898 carrying the same title.
Objective tables are matched by (a) objective labels X_<WORD> found by
table_map.py, (b) the title string appearing in the table, (c) shared proper
nouns (IDF-weighted) between the mission's descriptions and the table.

  python tools/mission-replay/build_catalog.py catalog --text ... --labels ... --out docs/mission-replay
  python tools/mission-replay/build_catalog.py saves [--larp-dir D:/Games/Larp] --out D:/GTA6-work/mission-replay
"""
from __future__ import annotations

import argparse
import collections
import csv
import glob
import math
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import gta6_paths  # noqa: E402
from id_bruteforce import feed, fin  # noqa: E402

GLOBAL_TABLE = "898"
MATCH_BONUS = 4.0  # DP reward per aligned pair (favours filling consecutive table slots)

# prefix -> (category, strand/character notes). Category/strand are Hypothesis
# derived from the titles and descriptions of their members.
STRANDS = [
    ("INT_", "story", "Prologue / Act 1 intro (Jason & Lucia, Brian, Donnie)"),
    ("COM_KBOS_", "story", "Brian Heder (Keys boss) jobs, Act 1"),
    ("COM_SFH_", "story", "Safehouse / home missions (Jason & Lucia, Cal)"),
    ("SFH_", "story", "Safehouse flashback (Lucia)"),
    ("MTL_", "story", "Port Gellhorn motel arc (Jason wounded; Lucia, Vicki, Dunk)"),
    ("ROB_", "story", "Raul Bautista robberies"),
    ("BAN_", "heist", "Sinfrontera National Bank heist (Raul's crew)"),
    ("AIR_", "heist", "Airport / VCIA heist (Kordell's crew; Raul)"),
    ("ANT_", "story", "Antique statue / Halifax"),
    ("CLB_", "story", "Dre'Quan / Jack of Hearts / Real Dimez (Vice City)"),
    ("MNY_", "story", "Megamundo / Valentina / Andres de Leon"),
    ("COA_", "heist", "Giorgio / Coast Guard cocaine job"),
    ("BIL_", "story", "Giorgio / Mattia endgame arc"),
    ("FIN_", "story", "Post-finale continue"),
    ("COM_CBO_", "story", "Boobie"),
    ("COM_DEAL_", "story", "Tyrone (Kitty Litter)"),
    ("COM_DLR_", "story", "Tyrone (Kitty Litter)"),
    ("AO_DEAL_", "story", "Tyrone (Kitty Litter)"),
    ("COM_MECH_", "story", "Moses Watkins (mechanic)"),
    ("CTI_MECH_", "side-job", "Moses Watkins car thefts"),
    ("COM_SHOW_", "story", "Randy (showroom exports)"),
    ("AO_SHOW_", "story", "Randy (showroom exports)"),
    ("CTI_SHOW_", "side-job", "Randy car thefts"),
    ("COM_ROB_", "story", "Raul's crew side jobs"),
    ("CTI_ROB_", "side-job", "Raul test job"),
    ("COM_UP_", "story", "Kordell's gym (Ajax)"),
    ("COM_PIL_", "side-job", "Donnie's drug drops (Pelican Valley)"),
    ("CTI_PIL_", "side-job", "Donnie's drug drops"),
    ("COM_SMGLR_", "side-job", "Pilot Pete smuggling"),
    ("FT_", "feature-tutorial", "Feature tutorials (gun store, mod shop, motel)"),
    ("UP_", "feature-tutorial", "Motel rent"),
    ("HO_PAR_", "hangout", "Jason & Lucia hangouts"),
    ("CSC_DIG_", "story", "Abe Gonzalez (lawyer)"),
    ("CSC_MOM_", "side-character", "Mia (Lucia's mom)"),
    ("CSC_DRT_", "side-character", "Billy (Thrillbilly dirt-bike crew)"),
    ("CSC_ECO_", "side-character", "Dodos Rising eco activists"),
    ("CSC_MLM_", "side-character", "Cellerica (Cecilia / Andy)"),
    ("CSC_SRS_", "side-character", "Yago (street racer)"),
    ("CSC_STU_", "side-character", "Papa Audacity (stuntman / AudaCity)"),
    ("CSC_TRH_", "side-character", "Kenton (treasure hunter)"),
    ("CSS_", "stranger", "Stranger side stories (skunk ape, UFO, missing tourists, farm, prepper)"),
    ("CMP_", "compound", "Gang compounds / strongholds (repeatable)"),
    ("CON_", "contact", "Contacts"),
]

STOP = set("""a an the and or of to in on at by for with from into onto as is are was be been it its his her
their they them he she you your yours this that these those but so if then than when while after before
help get go find make take meet work back up out down now some any all more most new old one two first
last next own over off way through about who what where why how there here time job jobs place""".split())


def strand_of(mid: str):
    best = ("", "other", "")
    for pre, cat, note in STRANDS:
        if mid.startswith(pre) and len(pre) > len(best[0]):
            best = (pre, cat, note)
    return best


def load_text(path):
    tables = collections.defaultdict(dict)
    with open(path, encoding="utf-8") as f:
        next(f)
        for line in f:
            t, off, kh, txt = line.rstrip("\n").split("\t", 3)
            tables[t][kh] = txt
    return tables


def load_labels(path):
    lab = {}
    with open(path, encoding="utf-8") as f:
        next(f)
        for line in f:
            kh, name, t, txt = line.rstrip("\n").split("\t", 3)
            if t == GLOBAL_TABLE:
                lab[name] = (kh, txt)
    return lab


OBJ = re.compile(r"~[oebgyrcp]~|^(Go|Get|Drive|Follow|Return|Lose|Escape|Take out|Kill|Collect|Wait|Find|Steal|"
                 r"Deliver|Enter|Leave|Search|Defend|Protect|Chase|Pick up|Fly|Swim|Climb|Hide|Reach|Talk|Speak|"
                 r"Meet|Destroy|Plant|Hack|Rob|Break|Grab|Examine|Investigate|Photograph|Use|Board|Park)\b")
MARK = re.compile(r"~[oe]~")  # objective highlight colours used by mission objective text
FAIL = re.compile(r"(died|destroyed|was killed|were killed|got away|abandoned|spooked|escaped|blew|stuck|"
                  r"was spotted|failed|lost|left behind|alerted)\.?$", re.I)


def words(text):
    text = re.sub(r"~[^~]*~", " ", text)
    out = []
    for i, w in enumerate(re.findall(r"[A-Za-z][A-Za-z'\-]+", text)):
        w2 = w.strip("'").replace("'s", "")
        if w2.lower() in STOP or len(w2) < 3:
            continue
        if w2[0].isupper():
            out.append(w2.lower())
    return out


def cmd_catalog(a) -> int:
    out = a.out
    os.makedirs(out, exist_ok=True)
    tables = load_text(a.text)
    lab = load_labels(a.labels)
    for extra in a.extra_ids or []:
        for ln in open(extra, encoding="utf-8"):
            p = ln.strip().split("\t")
            if not p or not p[0] or p[0].startswith("#"):
                continue
            for n in (p[0], p[0] + "_DESC", p[0] + "_DESC_PM", f"PROG_{p[0]}_DESC_REPLAY"):
                h = f"0x{fin(feed(0, n)):08X}"
                txt = tables[GLOBAL_TABLE].get(h)
                if txt is not None and n not in lab:
                    lab[n] = (h, txt)

    # ---- mission IDs
    ids = set()
    for n in lab:
        m = re.match(r"^PROG_(.+)_DESC_REPLAY$", n)
        if m and m.group(1) in lab:
            ids.add(m.group(1))
        elif m:
            ids.add(m.group(1))
    for n in list(lab):
        for suf in ("_DESC_PM", "_DESC"):
            if n.endswith(suf) and not n.startswith("PROG_"):
                b = n[: -len(suf)]
                if b in lab and strand_of(b)[0]:
                    ids.add(b)
    for extra in a.extra_ids or []:
        for ln in open(extra, encoding="utf-8"):
            b = ln.strip().split("\t")[0]
            if b and not b.startswith("#") and b in lab:
                ids.add(b)
    for b in a.include or []:
        if b in lab:
            ids.add(b)
    # sub-IDs that are only launch variants of a parent with the same title stay variants
    def title(mid):
        if mid in lab:
            return lab[mid]
        if "PROG_" + mid in lab:
            return lab["PROG_" + mid]
        return ("", "")

    # X_J / X_L style IDs whose shorter parent label X carries the same title:
    # promote X to the mission and keep the longer IDs as launch variants
    for mid in list(ids):
        if "_" in mid:
            par = mid.rsplit("_", 1)[0]
            if par in lab and lab[par][1] == title(mid)[1] and par not in ids and strand_of(par)[0]:
                ids.add(par)
    parents = {}
    for mid in sorted(ids, key=len):
        for p in sorted(ids, key=len):
            if p != mid and mid.startswith(p + "_") and title(p)[1] == title(mid)[1] and title(p)[1]:
                parents[mid] = p
                break
    variants = collections.defaultdict(list)
    for n, (kh, txt) in lab.items():
        if n in ids or n.startswith("PROG_") or re.search(r"_DESC(_PM|_REPLAY)?$", n):
            continue
        for mid in ids:
            if n.startswith(mid + "_") and txt == title(mid)[1]:
                variants[mid].append((n, kh))
    for mid, p in parents.items():
        variants[p].append((mid, title(mid)[0]))

    # ---- objective tables
    cand_tables = {t: d for t, d in tables.items()
                   if t != GLOBAL_TABLE and 2 <= len(d) <= 1300
                   and sum(1 for x in d.values() if MARK.search(x)) >= min(2, len(d))}
    df = collections.Counter()
    tw = {}
    for t, d in cand_tables.items():
        s = set()
        for x in d.values():
            s.update(words(x))
        tw[t] = s
        df.update(s)
    N = len(cand_tables)
    hard = collections.defaultdict(collections.Counter)
    if a.objlabels and os.path.exists(a.objlabels):
        with open(a.objlabels, encoding="utf-8") as f:
            next(f)
            for line in f:
                mid, label, t, kh, txt = line.rstrip("\n").split("\t", 4)
                if t in cand_tables:
                    hard[mid][t] += 1
    # title -> tables containing it
    title_tables = collections.defaultdict(set)
    for t, d in cand_tables.items():
        for x in d.values():
            title_tables[x].add(t)

    saves = {}
    if a.saves and os.path.exists(a.saves):
        with open(a.saves, encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                nm = r["save_name"].replace("(Autosave) ", "")
                saves.setdefault(nm, set()).add(int(r["progress_b"]) // 4)

    # score every (mission, table) pair, then assign greedily one-to-one:
    # pairs backed by objective labels / title string first, then by score.
    allscores = {}
    for mid in ids:
        if mid in parents:
            continue
        ttxt = title(mid)[1]
        desc = " ".join(lab.get(mid + s_, ("", ""))[1] for s_ in ("_DESC", "_DESC_PM"))
        rep = lab.get(f"PROG_{mid}_DESC_REPLAY", ("", ""))[1]
        kids = " ".join(x for n_, (_k, x) in lab.items()
                        if (n_.startswith(mid + "_") or n_.startswith("PROG_" + mid + "_"))
                        and re.search(r"_DESC(_PM|_REPLAY)?$", n_))
        doc = set(words(" ".join([ttxt, desc, rep, kids])))
        sc_list = []
        for t, s_ in tw.items():
            sc = sum(math.log(N / df[w]) for w in doc & s_)
            strong = 0
            if ttxt and t in title_tables.get(ttxt, ()):
                sc += 8.0
                strong += 1
            if hard[mid][t]:
                sc += 6.0 * hard[mid][t]
                strong += hard[mid][t]
            if sc > 0:
                sc_list.append((sc, t, strong))
        sc_list.sort(reverse=True)
        allscores[mid] = sc_list
    # Text tables are stored in lower-case alphabetical order of their block
    # name, which matches the mission ID (verified by the label-anchored pairs).
    # Align sorted IDs to ascending table indices with a monotone DP that
    # maximises the summed match score (IDs and tables may be skipped).
    order = sorted((m for m in allscores), key=lambda m: m.lower())
    tlist = sorted(cand_tables, key=int)
    tpos = {t: i for i, t in enumerate(tlist)}
    sc_of = {m: {t: (sc, st) for sc, t, st in allscores[m]} for m in order}
    n, k = len(order), len(tlist)
    dp = [[0.0] * (k + 1) for _ in range(n + 1)]
    bt = [[0] * (k + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        m = order[i - 1]
        row, prev = dp[i], dp[i - 1]
        for j in range(1, k + 1):
            best_v, best_b = prev[j], 1          # skip ID
            if row[j - 1] > best_v:
                best_v, best_b = row[j - 1], 2   # skip table
            v = sc_of[m].get(tlist[j - 1])
            if v and prev[j - 1] + v[0] + MATCH_BONUS > best_v:
                best_v, best_b = prev[j - 1] + v[0] + MATCH_BONUS, 3
            row[j] = best_v
            bt[i][j] = best_b
    assigned, i, j = {}, n, k
    while i > 0 and j > 0:
        b = bt[i][j]
        if b == 3:
            m, t = order[i - 1], tlist[j - 1]
            assigned[m] = (sc_of[m][t][0], t, sc_of[m][t][1])
            i, j = i - 1, j - 1
        elif b == 1:
            i -= 1
        else:
            j -= 1
    # an assignment is "run-backed" when its alphabetical neighbours sit in the
    # neighbouring tables (consecutive IDs -> consecutive table slots)
    runback = {}
    al = [m for m in order if m in assigned]
    for idx, m in enumerate(al):
        tp = tpos[assigned[m][1]]
        nb = 0
        for d in (-1, 1):
            if 0 <= idx + d < len(al):
                tp2 = tpos[assigned[al[idx + d]][1]]
                if abs(tp2 - tp) == 1:
                    nb += 1
        runback[m] = nb

    rows = []
    cps = []
    for mid in sorted(ids):
        if mid in parents:
            continue
        pre, cat, note = strand_of(mid)
        tkh, ttxt = title(mid)
        desc = " ".join(lab.get(mid + s_, ("", ""))[1] for s_ in ("_DESC", "_DESC_PM"))
        rep = lab.get(f"PROG_{mid}_DESC_REPLAY", ("", ""))[1]
        if not rep:
            rep = next((x for n_, (_k, x) in sorted(lab.items())
                        if n_.startswith(f"PROG_{mid}_") and n_.endswith("_DESC_REPLAY")), "")
        scores = [(sc, t) for sc, t, _st in allscores.get(mid, [])]
        if mid in assigned:
            sc0, t0, _ = assigned[mid]
            scores = [(sc0, t0)] + [x for x in scores if x[1] != t0]
        else:
            scores = []
        best = scores[0] if scores else (0.0, "")
        second = scores[1][0] if len(scores) > 1 else 0.0
        how = []
        if hard[mid][best[1]]:
            how.append(f"{hard[mid][best[1]]} {mid}_* objective labels")
        if ttxt and best[1] in title_tables.get(ttxt, ()):
            how.append("title string in table")
        nh = hard[mid][best[1]]
        tit = bool(ttxt and best[1] in title_tables.get(ttxt, ()))
        noun = best[0] - (8.0 if tit else 0.0) - 6.0 * nh
        if nh >= 2 or (nh and tit) or (tit and len(ttxt) >= 10 and noun >= 6):
            tconf = "high"
        elif nh or tit:
            tconf = "medium"
        elif runback.get(mid, 0) >= 2 and best[0] >= 3:
            tconf = "medium"
            how.append("alphabetical run")
        elif best[0] >= 6 and best[0] >= 1.5 * second:
            tconf = "medium"
        elif best[0] > 0:
            tconf = "low"
        else:
            tconf = "none"
        table = best[1] if tconf != "none" else ""
        objs = []
        if table and tconf in ("high", "medium") or (table and a.all_tables):
            for kh, x in tables[table].items():
                if OBJ.search(x) and not FAIL.search(x) and len(x) < 160:
                    objs.append((kh, x))
        flow = ""
        if ttxt in saves:
            flow = "/".join(str(v) for v in sorted(saves[ttxt]))
        var = sorted(set(variants.get(mid, [])))
        conf_m = "high" if rep else ("medium" if desc.strip() else "low")
        notes = []
        if not rep:
            notes.append("no PROG_*_DESC_REPLAY entry (may not be in the replay list)")
        if var:
            notes.append("launch variants: " + ",".join(v for v, _ in var))
        if table:
            notes.append(f"objective table {table} ({tconf}{'; ' + '; '.join(how) if how else ''}; score {best[0]:.1f} vs {second:.1f})")
        rows.append({
            "script_name": mid.lower(),
            "script_hash": f"0x{fin(feed(0, mid.lower())):08X}",
            "mission_id": mid,
            "title_label": f"{mid} ({tkh})",
            "title_en": ttxt,
            "category": cat,
            "strand_or_character": note,
            "flow_order": flow,
            "checkpoint_count": len(var) + len(objs),
            "confidence": conf_m,
            "replay_desc_en": rep,
            "desc_en": lab.get(mid + "_DESC", ("", ""))[1],
            "objective_table": table,
            "objective_table_confidence": tconf,
            "notes": "; ".join(notes),
        })
        i = 0
        for v, kh in var:
            cps.append({"script_name": mid.lower(), "index": i, "kind": "launch_variant",
                        "stage_name_or_id": v, "objective_label": kh, "objective_en": title(v)[1] or ttxt,
                        "confidence": "medium"})
            i += 1
        for kh, x in objs:
            cps.append({"script_name": mid.lower(), "index": i, "kind": "objective_text",
                        "stage_name_or_id": "", "objective_label": kh, "objective_en": x,
                        "confidence": "low" if tconf != "high" else "medium"})
            i += 1

    def order_key(r):
        try:
            f = min(int(x) for x in r["flow_order"].split("/")) if r["flow_order"] else 999
        except ValueError:
            f = 999
        return (r["category"], f, r["mission_id"])

    rows.sort(key=order_key)
    mf = os.path.join(out, "missions.csv")
    with open(mf, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    cf = os.path.join(out, "checkpoints.csv")
    with open(cf, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(cps[0].keys()))
        w.writeheader()
        w.writerows(cps)
    c = collections.Counter(r["category"] for r in rows)
    tc = collections.Counter(r["objective_table_confidence"] for r in rows)
    print(f"{len(rows)} missions {dict(c)}; objective tables {dict(tc)}; {len(cps)} checkpoint rows")
    print(f"replay-listed: {sum(1 for r in rows if r['replay_desc_en'])}")
    return 0


def cmd_saves(a) -> int:
    """Read Larp save headers (file '1' next to each SARC slot), read-only."""
    out = gta6_paths.ensure_out_dir(a.out, a.game_dir)
    rows = []
    for fn in sorted(glob.glob(os.path.join(a.larp_dir, "data", "*", "*", "*", "*", "SARC*", "v*", "1"))):
        b = open(fn, "rb").read()
        if len(b) < 0x40:
            continue
        name = b[0x24:0x124].decode("utf-16le", "replace").split("\0")[0]
        p = b[0x18:0x1C]
        rows.append((os.path.relpath(fn, a.larp_dir), name, p[1], p[2], p[3]))
    fn = os.path.join(out, "save_headers.tsv")
    with open(fn, "w", encoding="utf-8", newline="\n") as o:
        o.write("file\tsave_name\tprogress_a\tprogress_b\tprogress_c\n")
        for r in rows:
            o.write("\t".join(str(x) for x in r) + "\n")
    for r in sorted(set(r[1:] for r in rows), key=lambda x: x[2]):
        print(f"b={r[2]:3d} (b/4={r[2] // 4:2d}) a={r[1]:3d} c={r[3]:3d}  {r[0]}")
    print(f"{len(rows)} save headers -> {fn}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("catalog")
    c.add_argument("--text", required=True)
    c.add_argument("--labels", required=True)
    c.add_argument("--objlabels", default="")
    c.add_argument("--extra-ids", action="append")
    c.add_argument("--include", action="append", help="force-include a resolved title label as a mission")
    c.add_argument("--saves", default="")
    c.add_argument("--all-tables", action="store_true", help="emit objectives for low-confidence tables too")
    c.add_argument("--out", required=True)
    c.set_defaults(fn=cmd_catalog)
    s = sub.add_parser("saves", help="read Larp save headers (title + progress bytes)")
    gta6_paths.add_path_args(s, "mission-replay")
    s.add_argument("--larp-dir", default=r"D:\Games\Larp")
    s.set_defaults(fn=cmd_saves)
    a = p.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
