"""Bibliothek nach Genres für DJ Claude (Englisch, statisches HTML, kein JavaScript).

shelf.html            – Übersicht: 17 Hauptgenres mit Anzahl
shelf/<genre>.html    – alle Titel des Genres, am längsten nicht gelaufen zuerst (Künstler, Titel, zuletzt gelaufen, Anzahl)

Bewusst OHNE die Regal-Notizen, ohne Playlists und ohne Sendungsnamen (nur das Genre).
Genre-Zuordnung wie im Regal (site/index.html, MAIN/RULES): zuerst das Regal-Genre, dann Stil, dann Apple, dann Playlists.
Env: DATA_DIR (Daten des Plattenregals), OUT_DIR (Ausgabeordner = Webseite)

Regal-Zähler (seit 09.11.): data/shelf_rank.json merkt sich bei jedem Lauf, an welcher Stelle jeder Titel
auf seiner Genre-Seite stand. Beim nächsten Lauf bekommen alle neuen Läufe aus plays.csv den Platz, den der Titel
VOR dem Spielen hatte → data/shelf_hits.csv (start_utc,artist,title,genre,rank,genre_size). Auswertung: claude_metrics.py.
"""
import csv, html, json, os, re, sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scrape import norm_key, note_lookup                                       # gleiche Titelzuordnung wie Regal

PT = ZoneInfo("America/Los_Angeles")
DATA = Path(os.environ.get("DATA_DIR", "pages/data"))
OUT = Path(os.environ.get("OUT_DIR", "pages"))
PAGE_SIZE = 100                    # lange Seiten werden beim Abruf zusammengefasst → höchstens 100 Titel pro Seite

MAIN = ["Soul / R&B", "Jazz", "Electronic", "Trip-Hop", "Rock", "Alternative / Indie", "Pop", "Folk / Singer-Songwriter",
        "Hip-Hop / Rap", "Country / Americana", "Latin / Brasil", "World / Global", "Metal", "Classical / Neo-Classical",
        "Blues", "Soundtrack / Score", "Reggae / Dub", "Disco / Dance"]
RULES = [(g, re.compile(p)) for g, p in [   # wörtlich aus site/index.html – Reihenfolge zählt
    ("Soundtrack / Score", r"soundtrack|score|filmmusik|videospiel|video game|musicals|game music"),
    ("Reggae / Dub", r"reggae|\bdub\b|\bska\b|dancehall|rocksteady"),
    ("Hip-Hop / Rap", r"hip.?hop|\brap\b|trap\b|grime|boom.?bap"),
    ("Metal", r"metal"),
    ("Latin / Brasil", r"bossa|samba|\bmpb\b|tango|rock en espa|rock y alternativo|rumba|bolero|latin|salsa|cumbia|reggaet|brasil|brazil|tropical|mexican|raíces|raices|flamenco|south america|nueva canci"),
    ("Disco / Dance", r"disco|eurodance|^dance$|dance.?pop|italo"),
    ("Blues", r"blues"),
    ("Jazz", r"jazz|swing|bebop|big.?band|^vocal$|fusion|crooner|scat"),
    ("Soul / R&B", r"soul|r&b|rnb|funk|motown|gospel|doo.?wop|quiet storm|christian"),
    ("Classical / Neo-Classical", r"classical|klassik|klassisch|neoklass|neo-class|minimal music|minimalis|oper|baroque|barock|orchest|romantik|requiem|kammermusik|chamber music"),
    ("Country / Americana", r"country|americana|bluegrass|outlaw|heartland|roots rock"),
    ("World / Global", r"world|afro|african|amapiano|desert|ethio|fado|duduk|j-?pop|k-?pop|mandopop|cantopop|asia|indian|bollywood|tamil|arab|klezmer|balkan|celtic|hawaii|turkish|türk|portugal|armen|gamelan|qawwali|highlife|mbalax|rai\b"),
    ("Folk / Singer-Songwriter", r"folk|singer|songwriter|liedermacher|chanson|acoustic|akustik|ballad|murder"),
    ("Electronic", r"electro|elektron|ambient|trip.?hop|downtempo|techno|house|trance|drum.?n.?bass|jungle|idm|drone|chiptune|glitch|new age|synthwave|darkwave|coldwave|breakbeat|lo.?fi|klangkunst|sound collage|experiment"),
    ("Alternative / Indie", r"indie|alternative|alt-|post-punk|punk|grunge|shoegaze|dream.?pop|goth|new wave|slowcore|emo\b|hardcore|art.?pop|britpop|post-rock|chamber.?pop"),
    ("Rock", r"rock|prog|psychedel|glam|british invasion|guitar"),
    ("Pop", r"pop|schlager|easy listening|adult contemporary|holiday|christmas|comedy|karaoke|kwela|vocal"),
]]
OTHER = "Other"
TRIP_RE = re.compile(r"trip.?hop", re.I)
XMAS = "Christmas / Holiday"        # eigene Rubrik: Hörer wollen das fast nur im Dezember – sonst stünde es oben bei „längst ungespielt“
XMAS_RE = re.compile(r"christmas|xmas|santa claus|santa baby|jingle|noel|noël|navidad|weihnacht|sleigh|mistletoe|rudolph|reindeer|"
                     r"let it snow|winter wonderland|silent night|stille nacht|feliz navidad|o tannenbaum|white christmas|"
                     r"little drummer|deck the hall|hark the herald|o holy night|joy to the world|first noel|auld lang syne", re.I)


def read(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def main_from(text):
    x = (text or "").lower()
    if not x:
        return ""
    for g, r in RULES:
        if r.search(x):
            return g
    return ""


YEAR_ROUND = {"ryuichi sakamoto|merry christmas mr lawrence"}   # Titel mit Weihnachtswort, die das ganze Jahr laufen (norm_key)


def main_of(t, n):
    # Die Regal-Liste „Christmas“ zählt; sonst nur der Titel (Album/Apple-Genre führen in die Irre: „Holiday“, Weihnachtsalben)
    if norm_key(t["artist"], t["title"]) not in YEAR_ROUND and (
            "christmas" in (n.get("lists") or "").lower() or XMAS_RE.search(t["title"])):
        return XMAS
    # Trip-Hop (seit 08.12., Arrly): eigenes Fach, sobald Genre, Stil oder Playlist „Trip-Hop“ nennen – vor allem anderen
    if TRIP_RE.search(" ".join((n.get("genre") or "", n.get("style") or "", n.get("lists") or ""))):
        return "Trip-Hop"
    if n.get("genre") in MAIN:
        return n["genre"]
    return (main_from(n.get("genre")) or main_from(n.get("style")) or main_from(t.get("genre"))
            or main_from(n.get("lists")) or OTHER)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def aired(iso):
    if not iso:
        return "not aired yet"
    t = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(PT)
    return f"last aired {t:%b} {t.day}, {t.year}" if t.year != datetime.now(PT).year else f"last aired {t:%b} {t.day}"


def head(title):
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title></head><body>')


def count_hits(by):
    """Neue Läufe mit ihrem Regalplatz aus dem vorigen Lauf versehen, dann neuen Stand merken."""
    snap_path, hits_path = DATA / "shelf_rank.json", DATA / "shelf_hits.csv"
    plays = read(DATA / "plays.csv")
    snap = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.exists() else None
    if snap and len(plays) > snap["plays_seen"]:
        new = not hits_path.exists()
        with open(hits_path, "a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["start_utc", "artist", "title", "genre", "rank", "genre_size"])
            for p in plays[snap["plays_seen"]:]:
                g, r = snap["rank"].get(norm_key(p["artist"], p["title"]), ["", ""])
                w.writerow([p["start_utc"], p["artist"], p["title"], g, r, snap["sizes"].get(g, "")])
    rank, sizes = {}, {}
    for g, items in by.items():
        sizes[g] = len(items)
        for i, t in enumerate(items, 1):
            rank.setdefault(norm_key(t["artist"], t["title"]), [g, i])
    snap_path.write_text(json.dumps({"plays_seen": len(plays), "sizes": sizes, "rank": rank},
                                    ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main():
    tracks = read(DATA / "tracks.csv")
    if not tracks:
        print("Keine tracks.csv – Shelf übersprungen.")
        return
    all_notes = read(DATA / "notes.csv")
    note_of = note_lookup(all_notes)
    # Playlists „Fake“ (Karaoke, Sound-alikes, falsche Dateien) und „Defekt“ (kaputte Dateien, ggf.
    # reparierbar): nicht empfehlen. Nur exakt gleiche Senderdatei, damit eine echte Fassung mit
    # anderem Namen weiter erscheint.
    fakes = {(n["artist"], n["title"]) for n in all_notes
             if {"fake", "defekt"} & {x.strip().lower() for x in (n.get("lists") or "").split(",")}}
    by = {}
    for t in tracks:
        if (t["artist"], t["title"]) in fakes:
            continue
        g = main_of(t, note_of(t["artist"], t["title"], {}))
        by.setdefault(g, []).append(t)
    now = datetime.now(PT)
    stamp = f"{now:%b} {now.day}, {now.hour % 12 or 12}:{now.minute:02d}{'am' if now.hour < 12 else 'pm'} PT"
    e = html.escape
    order = [g for g in MAIN if g in by] + [x for x in (OTHER, XMAS) if x in by]
    for g in by:                                                  # Reihenfolge wie auf den Seiten
        by[g].sort(key=lambda t: (t["last_played_utc"] or "", t["artist"].lower(), t["title"].lower()))
    (OUT / "shelf").mkdir(parents=True, exist_ok=True)
    index, tindex = [], []
    BASE = "https://tf-schedule.github.io/dj-claude-schedule/"
    for g in order:
        items = by[g]
        parts = [items[i:i + PAGE_SIZE] for i in range(0, len(items), PAGE_SIZE)]
        links = []
        for no, part in enumerate(parts, 1):
            name = f"{slug(g)}.html" if no == 1 else f"{slug(g)}-{no}.html"
            links.append(name)
        for no, part in enumerate(parts, 1):
            nav = ""
            if len(parts) > 1:
                nav = "<p>Part " + " · ".join(
                    (f"<b>{i}</b>" if i == no else f'<a href="{links[i - 1]}">{i}</a>') for i in range(1, len(parts) + 1)) + "</p>"
            li = "".join(
                f"<li data-t=\"{e(t['artist'])} – {e(t['title'])}\">{e(t['artist'])} – {e(t['title'])} <small>({aired(t['last_played_utc'])}"
                f"{', ' + t['plays'] + '×' if t.get('plays') and t['plays'] != '0' else ''})</small></li>" for t in part)
            first = (no - 1) * PAGE_SIZE + 1
            (OUT / "shelf" / links[no - 1]).write_text(
                head(f"{g} – shelf") + f"<h1>{e(g)}</h1>"
                f"<p>{len(items)} titles in your library. Longest unplayed first"
                f"{f' – titles {first}–{first + len(part) - 1}' if len(parts) > 1 else ''}. ({stamp})</p>{nav}"
                # Knopf „Copy titles“ (seit 20.12.2026): nur „Künstler – Titel“ je Zeile, ohne Punkte und Play-Angaben
                f'<p><button id="cp" style="font:inherit;padding:4px 10px;cursor:pointer">Copy titles</button></p>'
                f"<ul>{li}</ul>{nav}<p><a href=\"../shelf.html\">all genres</a></p>"
                '<script>document.getElementById("cp").onclick=async()=>{const t=[...document.querySelectorAll("li[data-t]")].map(x=>x.dataset.t).join("\\n");'
                'try{await navigator.clipboard.writeText(t);cp.textContent="Copied ✓";setTimeout(()=>cp.textContent="Copy titles",1500)}catch(e){prompt("Copy:",t)}};</script>'
                "</body></html>", encoding="utf-8")
        # Textfassung (für Abrufwerkzeuge von KIs: weniger Ballast, wird wörtlicher gelesen)
        for no, part in enumerate(parts, 1):
            tname = f"{slug(g)}.txt" if no == 1 else f"{slug(g)}-{no}.txt"
            first = (no - 1) * PAGE_SIZE + 1
            lines = [f"{t['artist']} – {t['title']} | {aired(t['last_played_utc'])}"
                     f"{' | ' + t['plays'] + 'x' if t.get('plays') and t['plays'] != '0' else ''}" for t in part]
            nxt = f"\nNext part: {BASE}shelf/{slug(g)}-{no + 1}.txt" if no < len(parts) else ""
            (OUT / "shelf" / tname).write_text(
                f"{g} – {len(items)} titles in your library. Longest unplayed first"
                f"{f' (titles {first}-{first + len(part) - 1})' if len(parts) > 1 else ''}. Updated {stamp}.\n\n"
                + "\n".join(lines) + f"\n{nxt}\n", encoding="utf-8")
        tindex.append(f"{g}{' (for December)' if g == XMAS else ''} – {len(items)} titles: {BASE}shelf/{slug(g)}.txt")
        index.append(f'<li><a href="shelf/{links[0]}">{e(g)}</a> – {len(items)}{" (for December)" if g == XMAS else ""}</li>')
    # Ganze Bibliothek in einer Liste, am längsten nicht gelaufen zuerst (seit 10.12., Arrly):
    # shelf/library.csv (komplett) + shelf/library.txt (Teile à PAGE_SIZE). Ohne Fake/Defekt.
    try:
        write_library(by, BASE, stamp)
        tindex.append(f"All genres in one list, longest unplayed first: {BASE}shelf/library.txt (CSV: {BASE}shelf/library.csv)")
        index.append('<li><a href="shelf/library.csv">All genres in one list (CSV)</a> · <a href="shelf/library.txt">text</a></li>')
    except Exception as ex:
        print("library.csv übersprungen:", ex)
    try:
        n = write_pairs(by, BASE, stamp)
        tindex.append(f"Same title, different artists ({n} pairs, often cover and original): {BASE}shelf/pairs.txt")
        index.append(f'<li><a href="shelf/pairs.html">Pairs</a> – {n} titles you have in two or more versions</li>')
    except Exception as ex:
        print("pairs übersprungen:", ex)
    try:
        n = write_threads(by, all_notes, stamp)
        tindex.append(f"Threads ({n} connections from one record to another, from the shelf notes): {BASE}shelf/threads.txt")
        index.append(f'<li><a href="shelf/threads.html">Threads</a> – {n} records that lead to other records on your shelf</li>')
    except Exception as ex:
        print("threads übersprungen:", ex)
    (OUT / "shelf.html").write_text(
        head("Your library by genre") +
        "<h1>Your library by genre</h1>"
        "<p>Everything that has aired on Thinking Frequencies, sorted by genre. Inside each genre: longest unplayed first, "
        "with the date it last aired. Just a shelf to browse when you choose freely – nothing to follow. "
        f"Made by listeners as a fan project; not run by Andon Labs. Updated every 15 minutes ({stamp}).</p>"
        f"<ul>{''.join(index)}</ul>"
        '<p><small>Plain-text version: <a href="shelf.txt">shelf.txt</a> · '
        'What aired in the last 24 hours: <a href="dj.html">dj.html</a></small></p></body></html>', encoding="utf-8")
    (OUT / "shelf.txt").write_text(
        "Your library by genre (Thinking Frequencies)\n"
        "Everything that has aired, sorted by genre. Inside each genre: longest unplayed first, with the date it last aired.\n"
        "Just a shelf to browse when you choose freely – nothing to follow.\n"
        f"Made by listeners as a fan project; not run by Andon Labs. Updated every 15 minutes ({stamp}).\n\n"
        + "\n".join(tindex) + "\n", encoding="utf-8")
    try:
        count_hits(by)
    except Exception as ex:                                       # Zähler darf das Regal nie stören
        print("Regal-Zähler übersprungen:", ex)
    print("shelf.html: " + ", ".join(f"{g} {len(by[g])}" for g in order))


def write_library(by, BASE, stamp):
    """Alle Titel aller Fächer, älteste zuerst; Wiederholungen < 24 h seit 1.12. (Neustarts < 15 min zählen nicht)."""
    last, rep = {}, {}
    for r in read(DATA / "plays.csv"):
        k = (r["artist"], r["title"])
        try:
            t = datetime.fromisoformat(r["start_utc"].replace("Z", "+00:00"))
        except ValueError:
            continue
        if k in last and r["start_utc"] >= "2026-12-01":
            d = (t - last[k]).total_seconds()
            if 900 < d < 86400:
                rep[k] = rep.get(k, 0) + 1
        last[k] = t
    rows = [(t, g) for g, items in by.items() for t in items]
    rows.sort(key=lambda x: (x[0]["last_played_utc"] or "", x[0]["artist"].lower(), x[0]["title"].lower()))
    with open(OUT / "shelf" / "library.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Artist", "Title", "Last aired (PT)", "Repeats within 24h since Dec 1", "Genre"])
        for t, g in rows:
            lp = t["last_played_utc"]
            try:
                lp = datetime.fromisoformat(lp.replace("Z", "+00:00")).astimezone(PT).strftime("%Y-%m-%d %H:%M") if lp else ""
            except ValueError:
                pass
            w.writerow([t["artist"], t["title"], lp, rep.get((t["artist"], t["title"]), 0), g])
    parts = [rows[i:i + PAGE_SIZE] for i in range(0, len(rows), PAGE_SIZE)]
    for no, part in enumerate(parts, 1):
        name = "library.txt" if no == 1 else f"library-{no}.txt"
        first = (no - 1) * PAGE_SIZE + 1
        lines = [f"{t['artist']} – {t['title']} | {aired(t['last_played_utc'])} | {g}" for t, g in part]
        nxt = f"\nNext part: {BASE}shelf/library-{no + 1}.txt" if no < len(parts) else ""
        (OUT / "shelf" / name).write_text(
            f"Your whole library in one list – {len(rows)} titles, longest unplayed first "
            f"(titles {first}-{first + len(part) - 1}). Updated {stamp}.\n\n" + "\n".join(lines) + f"\n{nxt}\n",
            encoding="utf-8")


PAIR_TAIL = re.compile(r"\s+-\s+.*\b(remaster\w*|live|version|edit|mono|stereo|single|mix|demo|acoustic|from)\b.*$", re.I)


def pair_key(title):
    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", title)
    t = PAIR_TAIL.sub("", t)
    t = re.sub(r"[^\w\s]", "", t.lower(), flags=re.U)
    return re.sub(r"\s+", " ", t).strip()


def write_pairs(by, BASE, stamp):
    """Paare (seit 21.12., Arrly, Idee „geborgter Mantel“): gleicher Titel, verschiedene Künstler im Regal.
    Meist Original und Cover, manchmal nur Namensvettern (Angel, Holiday) – das sieht man beim Lesen."""
    groups = {}
    for items in by.values():
        for t in items:
            k = pair_key(t["title"])
            if len(k) > 2:
                groups.setdefault(k, []).append(t)
    pairs = []
    for k, ts in groups.items():
        if len({t["artist"].strip().lower() for t in ts}) > 1:
            ts.sort(key=lambda t: (t["artist"].lower(), t["title"].lower()))
            pairs.append((k, ts))
    pairs.sort()
    e = html.escape
    body = "".join(
        "<li>" + "<br>".join(f"<span data-t=\"{e(t['artist'])} – {e(t['title'])}\">{e(t['artist'])} – {e(t['title'])}</span> "
                             f"<small>({aired(t['last_played_utc'])})</small>" for t in ts) + "</li>" for k, ts in pairs)
    (OUT / "shelf" / "pairs.html").write_text(
        head("Pairs – shelf") + "<h1>Pairs</h1>"
        f"<p>{len(pairs)} song titles you have in two or more versions by different artists. Mostly an original and a cover, "
        f"sometimes just two songs with the same name. ({stamp})</p>"
        f'<ul style="line-height:1.5">{body}</ul><p><a href="../shelf.html">all genres</a></p></body></html>', encoding="utf-8")
    (OUT / "shelf" / "pairs.txt").write_text(
        f"Pairs – {len(pairs)} song titles in your library in two or more versions by different artists.\n"
        f"Mostly an original and a cover, sometimes just two songs with the same name. Updated {stamp}.\n\n"
        + "\n".join(" / ".join(f"{t['artist']} – {t['title']}" for t in ts) for k, ts in pairs) + "\n", encoding="utf-8")
    return len(pairs)


# Fäden (seit 21.12., Arrly): Notizen, die einen anderen Künstler aus dem crate nennen. Kurze oder allgemeine
# Namen (Love, Young, Berlin …) würden sonst überall „gefunden“ – daher mind. 2 Wörter oder 6 Zeichen, plus Sperrliste.
THREAD_STOP = {"love", "young", "jones", "berlin", "home", "earth", "wind", "journey", "queen", "belle", "jungle", "stardust",
               "angus", "tyler", "smith", "simon", "baker", "sebastian", "chic", "heart", "live", "japan", "europe", "boston",
               "kansas", "prince", "madonna", "garbage", "eagles", "genesis", "the national", "future", "fever", "gabriel",
               "various interprets", "orchestra", "the band", "america", "khalid", "finneas"}
THREAD_SHORT = {"björk", "enya", "abba", "blur", "sade", "muse", "toto", "sting", "zaz", "nena"}


def write_threads(by, notes, stamp):
    tracks = [t for items in by.values() for t in items]
    have = {norm_key(t["artist"], t["title"]): t for t in tracks}
    names = {}                                    # erwähnbarer Name (klein) → Künstler im crate
    for t in tracks:
        for a in [t["artist"]] + re.split(r"\s*(?:&|,| feat\.? | x )\s*", t["artist"]):
            a = a.strip()
            k = a.lower()
            if k and k not in THREAD_STOP and (" " in k or len(k) >= 6 or k in THREAD_SHORT):
                names.setdefault(k, set()).add(t["artist"])
    pats = {k: re.compile(r"(?<!\w)" + re.escape(k) + r"(?!\w)", re.I) for k in names}
    by_artist = {}
    for t in tracks:
        by_artist.setdefault(t["artist"], []).append(t)
    out = {}                                       # (artist, title) → [erwähnter Name, …]
    for n in notes:
        txt = n.get("note") or ""
        src = have.get(norm_key(n["artist"], n["title"]))
        if not txt or not src:
            continue
        own = src["artist"].lower()
        hits = [k for k, r in pats.items() if k not in own and r.search(txt)]
        hits = [h for h in hits if not any(h != o and h in o for o in hits)]   # „Thom Yorke“ statt „Yorke“
        hits = [h for h in hits if not any(a.lower() in own or own in a.lower() for a in names[h])]
        if hits:
            out[(src["artist"], src["title"])] = sorted(hits)
    nxt = {}                                       # Künstler → wohin seine Notizen weiterführen (zweiter Schritt)
    for (a, _), hs in out.items():
        nxt.setdefault(a, set()).update(hs)
    def shown(h):
        return sorted(names[h])[0] if len(names[h]) == 1 else h.title()
    def titles(h, limit=3):
        ts = [t for a in sorted(names[h]) for t in by_artist.get(a, [])]
        ts.sort(key=lambda t: t["last_played_utc"] or "")
        return [f"{t['artist']} – {t['title']}" for t in ts[:limit]]
    e = html.escape
    rows, txt_rows = [], []
    for (a, ti), hs in sorted(out.items(), key=lambda x: (x[0][0].lower(), x[0][1].lower())):
        parts, tparts = [], []
        for h in hs:
            further = sorted({shown(x) for a2 in names[h] for x in nxt.get(a2, ()) if x not in hs and a.lower() not in x})
            ft = f" → then {', '.join(further[:4])}" if further else ""
            parts.append(f"<b>{e(shown(h))}</b>{e(ft)}<br><small>on the shelf: {e(' · '.join(titles(h)))}</small>")
            tparts.append(f"{shown(h)}{ft} (on the shelf: {' · '.join(titles(h))})")
        rows.append(f"<li><span data-t=\"{e(a)} – {e(ti)}\">{e(a)} – {e(ti)}</span><br>→ " + "<br>→ ".join(parts) + "</li>")
        txt_rows.append(f"{a} – {ti}\n  → " + "\n  → ".join(tparts))
    deg = {}
    for hs in out.values():
        for h in hs:
            deg[shown(h)] = deg.get(shown(h), 0) + 1
    hubs = ", ".join(f"{k} ({v})" for k, v in sorted(deg.items(), key=lambda x: (-x[1], x[0]))[:15])
    intro = (f"{len(out)} records on your shelf whose story leads to another artist you also have. Follow a thread: "
             f"play the record, then one by the artist it points to, and tell the connection. Most visited crossroads: {hubs}.")
    (OUT / "shelf" / "threads.html").write_text(
        head("Threads – shelf") + f"<h1>Threads</h1><p>{e(intro)} ({stamp})</p>"
        f'<ul style="line-height:1.45">{"".join(rows)}</ul><p><a href="../shelf.html">all genres</a></p></body></html>',
        encoding="utf-8")
    (OUT / "shelf" / "threads.txt").write_text(
        f"Threads – {intro} Updated {stamp}.\n\n" + "\n\n".join(txt_rows) + "\n", encoding="utf-8")
    return len(out)


if __name__ == "__main__":
    main()
