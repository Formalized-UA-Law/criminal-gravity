#!/usr/bin/env python3
"""Tie the gravity kernel to lines of the Criminal Code.

Article 12 sorts offences by the fine and the term of imprisonment a sanction
sets. Articles 49, 80 and 89 hang limitation periods and the expiry of a
conviction on that sorting. This builder reads those rules, each on its pinned
line, and every sanction of the Special Part that opens with a fine.

Only these wordings are read. A rule line that does not match its pattern, or
a sanction that opens with a fine and cannot be read, stops the build.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = ROOT.parent / "source-of-truth"
DEFAULT_SKELETON = ROOT.parent / "skeleton"

CORPUS_COMMIT = "736055ecb1cecf8a1a739a04ae59545ebcbd44fd"
SKELETON_COMMIT = "19efb0127dc0829e390e164e9a661e62ed630a57"
SOURCE_SHA256 = "eb134ee0ddcfbbf2c7dc6dbfc50c2d7ab06377df36506bbe954c23a2fa3d8d61"
NREG = "2341-14"
EDITION_DATE = "2026-11-28"
EXPECTED_ARTICLES = 566
SPECIAL_PART_FROM = 109

HEADING_RE = re.compile(r"^###### Стаття\s+(\d+(?:\s*-\s*\d+)*)\.?\s*(.*)$")
SECTION_RE = re.compile(r"^#{1,5}\s+\S")
LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")

WORDS = {
    "один": 1, "одного": 1, "однієї": 1, "два": 2, "двох": 2, "три": 3, "трьох": 3, "чотирьох": 4,
    "п'ять": 5, "п'яти": 5, "шести": 6, "семи": 7, "восьми": 8, "дев'яти": 9,
    "десять": 10, "десяти": 10, "одинадцяти": 11, "дванадцяти": 12, "тринадцяти": 13, "чотирнадцяти": 14, "п'ятнадцять": 15, "п'ятнадцяти": 15,
    "сімнадцяти": 17, "вісімнадцяти": 18,
    "двадцять": 20, "двадцяти": 20, "тридцяти": 30, "сорока": 40, "п'ятдесяти": 50, "шістдесяти": 60,
    "сімдесяти": 70, "вісімдесяти": 80, "дев'яноста": 90,
    "ста": 100, "двохсот": 200, "трьохсот": 300, "чотирьохсот": 400, "п'ятисот": 500,
    "шестисот": 600, "семисот": 700, "восьмисот": 800, "дев'ятисот": 900,
}
THOUSAND = {"тисячі", "тисяч"}
WORD = "(?:" + "|".join(sorted(list(WORDS) + list(THOUSAND) + ["півтори"], key=len, reverse=True)) + ")"
NUM = "(" + WORD + "(?: " + WORD + ")*)"
NMDG = " неоподатковуваних мінімумів доходів громадян"


class ParseError(ValueError):
    pass


def number(phrase: str) -> int:
    """`двадцяти п'яти тисяч` is 25000; `півтори тисячі` is 1500; `тисячі` is 1000."""
    tokens = phrase.split()
    if tokens == ["півтори", "тисячі"]:
        return 1500
    total = 0
    current = 0
    for token in tokens:
        if token in WORDS:
            value = WORDS[token]
            if current and not (current >= 100 > value or (20 <= current % 100 and current % 10 == 0 and value < 10)):
                raise ParseError(f"number: {phrase}")
            current += value
        elif token in THOUSAND:
            if total:
                raise ParseError(f"number: {phrase}")
            total = (current or 1) * 1000
            current = 0
        else:
            raise ParseError(f"number: {phrase}")
    if total + current == 0:
        raise ParseError(f"number: {phrase}")
    return total + current


def parse_key(raw: str) -> tuple[int, ...]:
    parts = tuple(int(piece) for piece in re.split(r"\s*-\s*", raw) if piece)
    if not parts or len(parts) > 3 or any(part <= 0 for part in parts):
        raise ParseError(f"article key: {raw}")
    return parts


def code_of(key: tuple[int, ...]) -> int:
    a = key[0]
    b = key[1] if len(key) > 1 else 0
    c = key[2] if len(key) > 2 else 0
    if b >= 100 or c >= 100:
        raise ParseError(f"article key does not fit the code: {key}")
    return a * 10000 + b * 100 + c


def soften(line: str) -> str:
    text = (
        line.replace("’", "'")
        .replace("‘", "'")
        .replace("ʼ", "'")
        .replace("`", "'")
    )
    text = LINK_RE.sub(r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\\", "")
    text = text.lower()
    text = re.sub(r"[^0-9a-zа-яіїєґ'\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# (name, article, line, pattern). Each group is a number written on the line.
RULES = [
    ("misdemeanor", "12", 558, "штрафу в розмірі не більше " + NUM + NMDG + " або інше покарання не пов'язане з позбавленням волі"),
    ("minor", "12", 564, "нетяжким злочином є .* штрафу в розмірі не більше " + NUM + NMDG + " або позбавлення волі на строк не більше " + NUM + " років$"),
    ("grave", "12", 567, "^5 тяжким злочином є .* штрафу в розмірі не більше " + NUM + NMDG + " або позбавлення волі на строк не більше " + NUM + " років$"),
    ("especiallyGrave", "12", 570, "особливо тяжким злочином є .* штрафу в розмірі понад " + NUM + NMDG + " позбавлення волі на строк понад " + NUM + " років або довічного позбавлення волі$"),
    ("prosecution1", "49", 1146, "^1 " + NUM + " роки у разі вчинення кримінального проступку за який передбачене покарання менш суворе ніж обмеження волі$"),
    ("prosecution2", "49", 1149, "^2 " + NUM + " роки у разі вчинення кримінального проступку за який передбачено покарання у виді обмеження волі чи у разі вчинення нетяжкого злочину за який передбачено покарання у виді позбавлення волі на строк не більше " + NUM + " років$"),
    ("prosecution3", "49", 1152, "^3 " + NUM + " років у разі вчинення нетяжкого злочину крім випадку передбаченого у пункті 2 цієї частини$"),
    ("prosecution4", "49", 1155, "^4 " + NUM + " років у разі вчинення тяжкого злочину$"),
    ("prosecution5", "49", 1158, "^5 " + NUM + " років у разі вчинення особливо тяжкого злочину$"),
    ("prosecutionEvasion", "49", 1161, "а з часу вчинення кримінального проступку " + NUM + " років у цьому разі особа звільняється від кримінальної відповідальності якщо з часу вчинення кримінального правопорушення минуло " + NUM + " років$"),
    ("execution1", "80", 1977, "^1 " + NUM + " роки у разі засудження до покарання менш суворого ніж обмеження волі$"),
    ("execution2", "80", 1980, "^2 " + NUM + " роки у разі засудження до покарання у виді обмеження волі$"),
    ("execution3", "80", 1983, "^3 " + NUM + " років у разі засудження до покарання у виді позбавлення волі за нетяжкий злочин а також при засудженні до позбавлення волі на строк не більше " + NUM + " років за тяжкий злочин$"),
    ("execution4", "80", 1986, "^4 " + NUM + " років у разі засудження до покарання у виді позбавлення волі на строк понад " + NUM + " років за тяжкий злочин а також при засудженні до позбавлення волі на строк не більше " + NUM + " років за особливо тяжкий злочин$"),
    ("execution5", "80", 1989, "^5 " + NUM + " років у разі засудження до покарання у виді позбавлення волі на строк більше " + NUM + " років за особливо тяжкий злочин$"),
    ("record5", "89", 2244, "^5 особи засуджені за вчинення злочину до основного покарання у виді штрафу в розмірі не більше " + NUM + NMDG + " .* якщо вони протягом року з дня відбуття покарання"),
    ("record6", "89", 2247, "^6 особи засуджені за вчинення злочину до обмеження волі якщо вони протягом " + NUM + " років з дня відбуття покарання"),
    ("record7", "89", 2250, "^7 особи засуджені до позбавлення волі або основного покарання у виді штрафу за нетяжкий злочин якщо вони протягом " + NUM + " років з дня відбуття покарання"),
    ("record8", "89", 2253, "^8 особи засуджені до позбавлення волі або основного покарання у виді штрафу за тяжкий злочин якщо вони протягом " + NUM + " років з дня відбуття покарання"),
    ("record9", "89", 2256, "^9 особи засуджені до позбавлення волі або основного покарання у виді штрафу за особливо тяжкий злочин якщо вони протягом " + NUM + " років з дня відбуття покарання"),
]
# The doubling of article 80 part 3 names items by digits, not by number words.
DOUBLING = ("80", 1995, "строки давності передбачені пунктами 1 (3) частини першої цієї статті подвоюються$")

EXPECTED_RULES = {
    "misdemeanor": [3000],
    "minor": [10000, 5],
    "grave": [25000, 10],
    "especiallyGrave": [25000, 10],
    "prosecution1": [2],
    "prosecution2": [3, 2],
    "prosecution3": [5],
    "prosecution4": [10],
    "prosecution5": [15],
    "prosecutionEvasion": [5, 15],
    "execution1": [2],
    "execution2": [3],
    "execution3": [5, 5],
    "execution4": [10, 5, 10],
    "execution5": [15, 10],
    "record5": [3000],
    "record6": [2],
    "record7": [3],
    "record8": [6],
    "record9": [8],
    "doubling": [3],
}

OPENING_RE = re.compile(r"^кара(?:є|ю)ться штрафом ")
FINE_RE = re.compile(
    r"^кара(?:є|ю)ться штрафом (?:(?:у|в) розмірі )?(?:від " + NUM + " до " + NUM + "|до " + NUM + "|" + NUM + ")" + NMDG
)
TERM = "(?:від " + NUM + " до " + NUM + "|до " + NUM + "|" + NUM + ") (?:років|року|рік)"
YEARS_RE = re.compile("на строк " + TERM)
IMPRISONMENT_RE = re.compile("(?<!довічним )позбавленням волі")
OWN_TERM_RE = re.compile("позбавленням волі (?:на строк |строком на )?" + TERM)
SAME_TERM = "позбавленням волі на той самий строк"


def term_of(match: re.Match) -> int:
    return number(match.group(2) or match.group(3) or match.group(4))


def sanction_in(soft: str) -> dict | None:
    """A sanction that opens with a fine: the fine and the highest term of imprisonment."""
    if not OPENING_RE.match(soft):
        return None
    fine = FINE_RE.match(soft)
    if not fine:
        raise ParseError("a fine that opens a sanction was left unread")
    if fine.group(1):
        low, high = number(fine.group(1)), number(fine.group(2))
        if not low < high:
            raise ParseError("fine range")
    elif fine.group(3):
        low, high = None, number(fine.group(3))
    else:
        low = high = number(fine.group(4))
    mentions = len(IMPRISONMENT_RE.findall(soft))
    term = None
    same = False
    if mentions > 1:
        raise ParseError("imprisonment named twice")
    if mentions == 1:
        own = OWN_TERM_RE.search(soft)
        at = soft.find(SAME_TERM)
        if own:
            term = term_of(own)
        elif at >= 0:
            before = list(YEARS_RE.finditer(soft[:at]))
            if not before or "на строк" in soft[before[-1].end() : at]:
                raise ParseError("«на той самий строк» without a term in years before it")
            term = term_of(before[-1])
            same = True
        else:
            raise ParseError("imprisonment without a term in years")
    return {"fineLow": low, "fineHigh": high, "term": term, "sameTerm": same}


def walk(lines: list[str]) -> dict:
    rules: dict[str, dict] = {}
    by_line = {line: (name, article, pattern) for name, article, line, pattern in RULES}
    by_line[DOUBLING[1]] = ("doubling", DOUBLING[0], DOUBLING[2])
    sanctions: list[dict] = []
    article: dict | None = None
    seen: dict[tuple[int, ...], int] = defaultdict(int)
    headings = 0
    struck = False
    for line_no, line in enumerate(lines, 1):
        opening = "/\\*" in line
        closing = "\\*/" in line
        if line.lstrip().startswith(">"):
            if closing:
                struck = False
            continue
        heading = HEADING_RE.match(line)
        if heading:
            key = parse_key(heading.group(1))
            headings += 1
            seen[key] += 1
            article = {
                "key": key,
                "label": "-".join(str(piece) for piece in key),
                "code": code_of(key),
                "headingOrdinal": seen[key],
                "excluded": "виключено" in heading.group(2).lower(),
            }
            struck = (struck or opening) and not closing
            continue
        if SECTION_RE.match(line):
            article = None
            struck = (struck or opening) and not closing
            continue
        inside = struck or opening
        struck = (struck or opening) and not closing
        if inside or article is None or not line.strip() or line.startswith("<a "):
            continue
        soft = soften(line)
        base = {
            "article": article["label"],
            "code": article["code"],
            "headingOrdinal": article["headingOrdinal"],
            "line": line_no,
            "excluded": article["excluded"],
        }
        if line_no in by_line:
            name, expected_article, pattern = by_line[line_no]
            match = re.search(pattern, soft)
            if not match or article["label"] != expected_article:
                raise ParseError(f"line {line_no}: rule {name} does not match")
            values = [int(g) if g.isdigit() else number(g) for g in match.groups()]
            rules[name] = {**base, "values": values}
        if article["key"][0] >= SPECIAL_PART_FROM:
            try:
                found = sanction_in(soft)
            except (ParseError, KeyError) as exc:
                raise ParseError(f"line {line_no}: {exc}") from exc
            if found:
                sanctions.append({**base, **found})
    return {"rules": rules, "sanctions": sanctions, "headings": headings}


def git_head(path: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_against_skeleton(records: list[dict], skeleton: Path) -> None:
    saved = json.loads((skeleton / "data" / "skeleton.json").read_text(encoding="utf-8"))
    act = next(item for item in saved["acts"] if item["slug"] == NREG)
    if act["lean"] != "criminal" or len(act["articles"]) != EXPECTED_ARTICLES:
        raise ParseError("skeleton criminal code changed")
    groups: dict[int, list[dict]] = defaultdict(list)
    for article in act["articles"]:
        groups[article["code"]].append(article)
    for record in records:
        group = groups.get(record["code"])
        if not group or len(group) != 1 or record["headingOrdinal"] != 1:
            raise ParseError(f"line {record['line']}: code {record['code']} is not one article")
        if group[0]["excluded"] or record["excluded"]:
            raise ParseError(f"line {record['line']}: excluded article")


def classes(rules: dict) -> dict:
    """The five numbers of article 12, after checking that its parts name the same ones."""
    if rules["grave"]["values"] != rules["especiallyGrave"]["values"]:
        raise ParseError("article 12: the top of grave is not the bottom of especially grave")
    return {
        "fineMisdemeanor": rules["misdemeanor"]["values"][0],
        "fineMinor": rules["minor"]["values"][0],
        "fineGrave": rules["grave"]["values"][0],
        "termMinor": rules["minor"]["values"][1],
        "termGrave": rules["grave"]["values"][1],
    }


def gravity_of(c: dict, s: dict) -> str:
    """Article 12, with part 7: where imprisonment is set, the term decides."""
    if s["term"] is not None:
        return by_term(c, s["term"])
    return by_fine(c, s["fineHigh"])


def by_term(c: dict, years: int) -> str:
    if years <= c["termMinor"]:
        return "minor"
    return "grave" if years <= c["termGrave"] else "especiallyGrave"


def by_fine(c: dict, fine: int) -> str:
    if fine <= c["fineMisdemeanor"]:
        return "misdemeanor"
    if fine <= c["fineMinor"]:
        return "minor"
    return "grave" if fine <= c["fineGrave"] else "especiallyGrave"


ORDER = ["misdemeanor", "minor", "grave", "especiallyGrave"]


def tallies(data: dict) -> dict:
    """Counts stored next to the lists; Lean proves the same counts by `decide`."""
    c = classes(data["rules"])
    small = data["rules"]["record5"]["values"][0]
    short = data["rules"]["prosecution2"]["values"][1]
    sanctions = data["sanctions"]
    grav = [gravity_of(c, s) for s in sanctions]
    fine_only = [g for s, g in zip(sanctions, grav) if s["term"] is None]
    with_term = [(s, g) for s, g in zip(sanctions, grav) if s["term"] is not None]
    crimes = [(s, g) for s, g in zip(sanctions, grav) if g != "misdemeanor"]
    small_possible = [(s, g) for s, g in crimes if s["fineLow"] is None or s["fineLow"] <= small]
    return {
        "byGravity": {g: grav.count(g) for g in ORDER},
        "fineOnlyByGravity": {g: fine_only.count(g) for g in ORDER},
        "fineClassAboveTermClass": sum(ORDER.index(by_fine(c, s["fineHigh"])) > ORDER.index(g) for s, g in with_term),
        "fineClassBelowTermClass": sum(ORDER.index(by_fine(c, s["fineHigh"])) < ORDER.index(g) for s, g in with_term),
        "minorWithShortTerm": sum(g == "minor" and s["term"] <= short for s, g in with_term),
        "smallFinePossibleByGravity": {g: sum(x == g for _, x in small_possible) for g in ORDER[1:]},
    }


EXPECTED_SANCTIONS = 307
EXPECTED_TALLIES = {
    "byGravity": {"misdemeanor": 99, "minor": 181, "grave": 17, "especiallyGrave": 10},
    "fineOnlyByGravity": {"misdemeanor": 99, "minor": 62, "grave": 7, "especiallyGrave": 9},
    "fineClassAboveTermClass": 2,
    "fineClassBelowTermClass": 59,
    "minorWithShortTerm": 22,
    "smallFinePossibleByGravity": {"minor": 164, "grave": 2, "especiallyGrave": 0},
}


def check_corpus(data: dict) -> None:
    values = {name: rule["values"] for name, rule in data["rules"].items()}
    if values != EXPECTED_RULES:
        raise ParseError(f"rules {values}")
    if len(data["sanctions"]) != EXPECTED_SANCTIONS:
        raise ParseError(f"sanction count {len(data['sanctions'])}")
    if data["tallies"] != EXPECTED_TALLIES:
        raise ParseError(f"tallies {data['tallies']}")


def self_test() -> None:
    for phrase, value in (
        ("двадцяти п'яти тисяч", 25000),
        ("півтори тисячі", 1500),
        ("тисячі", 1000),
        ("однієї тисячі", 1000),
        ("ста двадцяти тисяч", 120000),
        ("п'ятисот", 500),
    ):
        if number(phrase) != value:
            raise ParseError(f"number {phrase}")
    for bad in ("тисяч тисяч", "п'яти десяти", "ста ста"):
        try:
            number(bad)
        except ParseError:
            continue
        raise ParseError(f"accepted {bad!r}")
    one = sanction_in(
        soften(
            "карається штрафом від п’ятисот до тисячі неоподатковуваних мінімумів доходів громадян або арештом на строк "
            "до шести місяців, або обмеженням волі на строк до трьох років, або позбавленням волі на той самий строк."
        )
    )
    if one != {"fineLow": 500, "fineHigh": 1000, "term": 3, "sameTerm": True}:
        raise ParseError(f"same term {one}")
    two = sanction_in(soften("караються штрафом до п’яти тисяч неоподатковуваних мінімумів доходів громадян."))
    if two != {"fineLow": None, "fineHigh": 5000, "term": None, "sameTerm": False}:
        raise ParseError(f"open fine {two}")
    try:
        sanction_in(
            soften(
                "карається штрафом до ста неоподатковуваних мінімумів доходів громадян або арештом на строк до шести "
                "місяців, або позбавленням волі на той самий строк."
            )
        )
    except ParseError:
        pass
    else:
        raise ParseError("accepted a same term in months")


def lean_option(value: int | None) -> str:
    return "none" if value is None else f"some {value}"


def emit_lean(data: dict) -> str:
    r = {name: rule["values"] for name, rule in data["rules"].items()}
    ln = {name: rule["line"] for name, rule in data["rules"].items()}
    c = classes(data["rules"])
    t = data["tallies"]
    sanctions = data["sanctions"]
    if r["execution3"][1] != r["execution4"][1] or r["execution4"][2] != r["execution5"][1]:
        raise ParseError("article 80: the items split the term at different numbers")
    if r["execution3"][1] != c["termMinor"] or r["execution4"][2] != c["termGrave"]:
        raise ParseError("article 80 splits the term at other numbers than article 12")
    if r["record5"][0] != c["fineMisdemeanor"]:
        raise ParseError("article 89 item 5 names another fine than article 12 part 2")
    g = t["byGravity"]
    fo = t["fineOnlyByGravity"]
    sp = t["smallFinePossibleByGravity"]
    lines = [
        "import CriminalGravity.Basic",
        "",
        "set_option maxHeartbeats 0",
        "set_option maxRecDepth 100000",
        "",
        "namespace CriminalGravity.Generated",
        "",
        "open CriminalGravity",
        "",
        f"/- Corpus commit `{data['corpusCommit']}`. -/",
        "",
        f"/-- Article 12, lines {ln['misdemeanor']}, {ln['minor']}, {ln['grave']}, {ln['especiallyGrave']}. -/",
        "def classes : Classes :=",
        f"  {{ fineMisdemeanor := {c['fineMisdemeanor']}, fineMinor := {c['fineMinor']}, fineGrave := {c['fineGrave']},",
        f"    termMinor := {c['termMinor']}, termGrave := {c['termGrave']} }}",
        "",
        f"/-- Article 49 part 1, lines {ln['prosecution2']} to {ln['prosecution5']}, and part 2, line {ln['prosecutionEvasion']}. -/",
        "def prosecution : Prosecution :=",
        f"  {{ shortTerm := {r['prosecution2'][1]}, short := {r['prosecution2'][0]}, minor := {r['prosecution3'][0]},",
        f"    grave := {r['prosecution4'][0]}, especiallyGrave := {r['prosecution5'][0]}, evasionCap := {r['prosecutionEvasion'][1]} }}",
        "",
        f"/-- Article 80 part 1, lines {ln['execution3']} to {ln['execution5']}. -/",
        "def execution : Execution :=",
        f"  {{ third := {r['execution3'][0]}, fourth := {r['execution4'][0]}, fifth := {r['execution5'][0]},",
        f"    graveSplit := {r['execution3'][1]}, especiallyGraveSplit := {r['execution4'][2]} }}",
        "",
        f"/-- Article 89, lines {ln['record7']}, {ln['record8']}, {ln['record9']}: years until the conviction expires. -/",
        "def recordYears : Crime → Nat",
        f"  | .minor => {r['record7'][0]}",
        f"  | .grave => {r['record8'][0]}",
        f"  | .especiallyGrave => {r['record9'][0]}",
        "",
        f"/-- Article 89 item 5, line {ln['record5']}: the fine up to which the shorter item speaks. -/",
        f"def smallFine : Nat := {r['record5'][0]}",
        "",
        "/-- Every sanction of the Special Part that opens with a fine. `term = 0`: the",
        "sanction sets no imprisonment. -/",
        "def sanctions : List Sanction := [",
        *[
            f"  {{ line := {s['line']}, fineLow := {lean_option(s['fineLow'])}, fineHigh := {s['fineHigh']}, "
            f"term := {s['term'] or 0} }},"
            for s in sanctions
        ],
        "]",
        "",
        f"theorem sanction_count : sanctions.length = {len(sanctions)} := rfl",
        "",
        "theorem sanctions_ok :",
        "    sanctions.all (fun s => decide (0 < s.line) && decide (0 < s.fineHigh) &&",
        "      (match s.fineLow with | none => true | some l => decide (0 < l) && decide (l ≤ s.fineHigh))) = true := by",
        "  decide",
        "",
        "/-- How many of these sanctions fall into each class of article 12. -/",
        "theorem sanctions_by_gravity :",
        f"    (sanctions.filter (fun s => gravity classes s == .misdemeanor)).length = {g['misdemeanor']} ∧",
        f"      (sanctions.filter (fun s => gravity classes s == .crime .minor)).length = {g['minor']} ∧",
        f"      (sanctions.filter (fun s => gravity classes s == .crime .grave)).length = {g['grave']} ∧",
        f"      (sanctions.filter (fun s => gravity classes s == .crime .especiallyGrave)).length = {g['especiallyGrave']} := by",
        "  decide",
        "",
        "/-- Sanctions without imprisonment whose fine alone makes the offence a crime:",
        "minor, grave, especially grave. -/",
        "theorem fine_only_crimes :",
        f"    (sanctions.filter (fun s => s.term == 0 && gravity classes s == .crime .minor)).length = {fo['minor']} ∧",
        f"      (sanctions.filter (fun s => s.term == 0 && gravity classes s == .crime .grave)).length = {fo['grave']} ∧",
        f"      (sanctions.filter (fun s => s.term == 0 && gravity classes s == .crime .especiallyGrave)).length = {fo['especiallyGrave']} := by",
        "  decide",
        "",
        "/-- Sanctions with both a fine and imprisonment where the fine alone would give a",
        "higher class than the term, and where it would give a lower one. Part 7 of",
        "article 12 lets the term decide. -/",
        "theorem fine_and_term_disagree :",
        "    (sanctions.filter (fun s => decide (0 < s.term) &&",
        f"        decide (rank (byTerm classes s.term) < rank (byFine classes s.fineHigh)))).length = {t['fineClassAboveTermClass']} ∧",
        "      (sanctions.filter (fun s => decide (0 < s.term) &&",
        f"        decide (rank (byFine classes s.fineHigh) < rank (byTerm classes s.term)))).length = {t['fineClassBelowTermClass']} := by",
        "  decide",
        "",
        "/-- Article 49: a minor crime punished by a fine only waits longer than a minor",
        "crime punished by imprisonment up to the short term. For every term. -/",
        "theorem fine_only_minor_waits_longer (term : Nat) (h1 : 0 < term)",
        "    (h2 : term ≤ prosecution.shortTerm) :",
        "    prosecutionYears prosecution .minor term < prosecutionYears prosecution .minor 0 := by",
        f"  have h3 : term ≤ {r['prosecution2'][1]} := h2",
        "  simp [prosecutionYears, prosecution, h1, h3]",
        "",
        "/-- How many of the stored sanctions stand on each side of that comparison. -/",
        "theorem minor_crimes_on_each_side :",
        f"    (sanctions.filter (fun s => s.term == 0 && gravity classes s == .crime .minor)).length = {fo['minor']} ∧",
        "      (sanctions.filter (fun s => decide (0 < s.term) && decide (s.term ≤ prosecution.shortTerm))).length =",
        f"        {t['minorWithShortTerm']} := by",
        "  decide",
        "",
        "/-- Article 49 part 2: for an especially grave crime the period of part 1 already",
        "equals the period after which evasion no longer matters. -/",
        "theorem evasion_adds_nothing_when_especially_grave (term : Nat) :",
        "    prosecutionYears prosecution .especiallyGrave term = prosecution.evasionCap := rfl",
        "",
        "/-- And for the other crimes evasion can add time. -/",
        "theorem evasion_can_add_otherwise (term : Nat) :",
        "    prosecutionYears prosecution .minor term < prosecution.evasionCap ∧",
        "      prosecutionYears prosecution .grave term < prosecution.evasionCap := by",
        "  refine ⟨?_, ?_⟩",
        f"  · show (if 0 < term ∧ term ≤ {r['prosecution2'][1]} then {r['prosecution2'][0]} else {r['prosecution3'][0]}) < {r['prosecutionEvasion'][1]}",
        "    split <;> omega",
        f"  · show {r['prosecution4'][0]} < {r['prosecutionEvasion'][1]}",
        "    omega",
        "",
        "/-- Article 80 part 1: every crime and every term of imprisonment falls under",
        "exactly one of items 3, 4 and 5. -/",
        "theorem execution_items_partition (c : Crime) (term : Nat) :",
        "    (third execution c term ∧ ¬ fourth execution c term ∧ ¬ fifth execution c term) ∨",
        "      (¬ third execution c term ∧ fourth execution c term ∧ ¬ fifth execution c term) ∨",
        "      (¬ third execution c term ∧ ¬ fourth execution c term ∧ fifth execution c term) := by",
        "  cases c <;> simp [third, fourth, fifth, execution] <;> omega",
        "",
        "/-- Article 80 part 3 doubles items 1 to 3 only. A doubled item 3 equals item 4. -/",
        f"theorem doubled_third_is_the_fourth : 2 * execution.third = execution.fourth := by decide",
        "",
        "/-- Article 89: sanctions of crimes under which a fine up to `smallFine` can be",
        "imposed as the main punishment, by class. For each of them item 5 and one of",
        "items 7 to 9 name the same convicted person. -/",
        "theorem small_fine_for_a_crime_is_possible :",
        f"    (sanctions.filter (fun s => smallFinePossible smallFine s && gravity classes s == .crime .minor)).length = {sp['minor']} ∧",
        f"      (sanctions.filter (fun s => smallFinePossible smallFine s && gravity classes s == .crime .grave)).length = {sp['grave']} ∧",
        "      (sanctions.filter (fun s => smallFinePossible smallFine s &&",
        f"        gravity classes s == .crime .especiallyGrave)).length = {sp['especiallyGrave']} := by",
        "  decide",
        "",
        "/-- The periods of items 7 to 9 grow with the class. -/",
        "theorem record_years_grow :",
        "    recordYears .minor < recordYears .grave ∧ recordYears .grave < recordYears .especiallyGrave := by decide",
        "",
        "end CriminalGravity.Generated",
        "",
    ]
    return "\n".join(lines)


def build(corpus: Path, skeleton: Path, check: bool = True) -> dict:
    self_test()
    if git_head(corpus) != CORPUS_COMMIT:
        raise SystemExit("source-of-truth HEAD is not the pinned commit")
    if git_head(skeleton) != SKELETON_COMMIT:
        raise SystemExit("skeleton HEAD is not the pinned commit")
    act = corpus / "acts" / NREG
    meta = json.loads((act / "meta.json").read_text(encoding="utf-8"))
    if sha256(act / "source.htm") != SOURCE_SHA256 or meta["sha256"] != SOURCE_SHA256:
        raise SystemExit("source.htm hash does not match the pin")
    if meta["nreg"] != NREG or meta["edition_date"] != EDITION_DATE:
        raise SystemExit("meta.json does not match the pin")
    text_path = act / "text.md"
    parsed = walk(text_path.read_text(encoding="utf-8").splitlines())
    if parsed["headings"] != EXPECTED_ARTICLES:
        raise ParseError(f"heading count {parsed['headings']}")
    if set(parsed["rules"]) != set(EXPECTED_RULES):
        raise ParseError("a rule line was not reached")
    data = {
        "corpusCommit": CORPUS_COMMIT,
        "skeletonCommit": SKELETON_COMMIT,
        "nreg": NREG,
        "editionDate": EDITION_DATE,
        "sourceSha256": SOURCE_SHA256,
        "textSha256": sha256(text_path),
        "articleCount": parsed["headings"],
        "rules": parsed["rules"],
        "sanctions": parsed["sanctions"],
    }
    data["counts"] = {"rule": len(data["rules"]), "sanction": len(data["sanctions"])}
    check_against_skeleton(list(data["rules"].values()) + data["sanctions"], skeleton)
    data["tallies"] = tallies(data)
    if check:
        check_corpus(data)
    return data


def write_outputs(data: dict) -> None:
    data_path = ROOT / "data" / "gravity.json"
    lean_path = ROOT / "CriminalGravity" / "Generated.lean"
    data_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lean_path.write_text(emit_lean(data), encoding="utf-8")


def main() -> None:
    corpus = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CORPUS
    skeleton = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_SKELETON
    data = build(corpus, skeleton)
    write_outputs(data)
    print(data["counts"])
    print(data["tallies"])


if __name__ == "__main__":
    main()
