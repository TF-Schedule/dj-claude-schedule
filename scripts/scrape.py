"""Scraper für Thinking Frequencies (läuft alle ~15 Min. per GitHub Actions).

Quellen (öffentlich):
  - Live365:    aktueller Titel + die letzten 8 Titel (mit Startzeit, Apple-Music-Link)
  - Andon FM:   aktuelle Sendung (Name, Beschreibung, Start) + die nächsten Sendungen
  - Apple:      Genre/Album pro Titel (iTunes Lookup, wird zwischengespeichert)

Dateien (im Ordner DATA_DIR, im Workflow: Zweig gh-pages, Ordner data/):
  plays.csv        jede gespielte Nummer (wird nur ergänzt)
  blocks.csv       jede beobachtete Sendung mit Startzeit (wird nur ergänzt)
  tracks.csv       pro Titel zusammengefasst (wird jedes Mal neu berechnet)
  genre_cache.json Apple-Daten pro Titel
  notes.csv        DEINE Notizen – wird vom Skript nie verändert
"""
import hashlib
import csv, json, os, re, sys, time, unicodedata, urllib.parse, urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("DATA_DIR") or (ROOT / "docs" / "data"))
LIVE365 = "https://api.live365.com/station/a46431"
ANDON = "https://andonlabs.com/radio"
STREAM_ID = "a46431"
KURT_URL = "https://kurtwoloch.github.io/andon-fm-library/tf_only.csv"   # Verlauf vor unserem Start, mit Dank an Kurt Woloch
UA = {"User-Agent": "TF-Schedule listener tool (github.com/TF-Schedule/dj-claude-schedule)"}

PLAYS = DATA / "plays.csv"
BLOCKS = DATA / "blocks.csv"
ANNOUNCED = DATA / "blocks_announced.csv"   # seit 11.11.2026: wann eine Sendung zuerst auf der Andon-Seite stand (auch als „nächste“)
STATS = DATA / "stats.csv"        # Zahlen aller Andon-Stationen, alle 15 Min. (seit 1.11.2026, für die Sprechanteil-Beobachtung)
STATS_COLS = ["utc", "station", "talk_pct", "current_listeners", "total_listeners", "avg_duration_s", "popularity", "balance"]   # balance seit 08.11.2026
TRACKS = DATA / "tracks.csv"
CACHE = DATA / "genre_cache.json"
NOTES = DATA / "notes.csv"
KURT = DATA / "kurt_tf_only.csv"
PLAY_COLS = ["start_utc", "artist", "title", "duration_s", "show", "apple_url"]
BLOCK_COLS = ["start_utc", "show", "description"]
ANN_COLS = ["first_seen_utc", "start_utc", "show", "description"]
TRACK_COLS = ["artist", "title", "plays", "last_played_utc", "shows", "genre", "album", "film_hint", "apple_url", "source", "artwork", "new_utc"]
RESTARTS = DATA / "restarts.csv"   # seit 23.11.2026: Stream-Neustarts (gleicher Titel kurz hintereinander), nur registriert
SEEN = DATA / "claude_seen.csv"     # seit 14.11.2026: Gedächtnis, welche Titel wir schon kennen → neu gekaufte erkennen
SEEN_COLS = ["artist", "title", "first_utc", "kind"]   # kind: bestand (beim Start schon da) | neu (danach erstmals gespielt)
SEEN_SINCE = "2026-11-15"   # ab hier wird die Einstufung bei jedem Lauf neu berechnet (Kurts Liste kennt neue Titel nach dem ersten Lauf)
NOTE_COLS = ["artist", "title", "fits_show", "film", "note"]
# seit 16.11.2026: Backlink Broadcast (Sendungen + Titel), um neue Sendungen und Verschiebungen zu sehen
BL_STREAM = "a13541"
BL_LIVE365 = "https://api.live365.com/station/a13541"
BL_BLOCKS = DATA / "backlink_blocks.csv"     # jede gesehene Sendung (laufend + angekündigt), mit erstem Sichtungszeitpunkt
BL_PLAYS = DATA / "backlink_plays.csv"
BL_PLAY_COLS = ["start_utc", "artist", "title", "duration_s", "show"]


def backlink(html):
    """Backlink Broadcast mitschneiden: Sendungen (wie blocks_announced) und Titel (mit Sendungsname)."""
    blocks = read_csv(BL_BLOCKS, ANN_COLS)
    known = {(b["start_utc"], b["show"]) for b in blocks}
    seen = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for b in andon_blocks(BL_STREAM, html):
        if (b["start_utc"], b["show"]) not in known:
            blocks.append({"first_seen_utc": seen, **b})
            known.add((b["start_utc"], b["show"]))
    blocks.sort(key=lambda b: (b["start_utc"], b["first_seen_utc"]))
    write_csv(BL_BLOCKS, ANN_COLS, blocks)
    # pro Startzeit gilt die zuletzt gesehene Ankündigung
    by_start = {}
    for b in blocks:
        by_start[b["start_utc"]] = b["show"]
    starts = sorted(by_start)

    def show_at(ts):
        s = ""
        for st in starts:
            if st <= ts:
                s = by_start[st]
            else:
                break
        return s

    plays = read_csv(BL_PLAYS, BL_PLAY_COLS)
    kp = {(p["start_utc"], p["artist"], p["title"]) for p in plays}
    new = 0
    for p in live365_plays(BL_LIVE365):
        k = (p["start_utc"], p["artist"], p["title"])
        if k in kp:
            continue
        plays.append({"start_utc": p["start_utc"], "artist": p["artist"], "title": p["title"],
                      "duration_s": p["duration_s"], "show": show_at(p["start_utc"])})
        kp.add(k)
        new += 1
    plays.sort(key=lambda p: p["start_utc"])
    write_csv(BL_PLAYS, BL_PLAY_COLS, plays)
    return new


# seit 15.12.2026: OpenAIR (Sol) mitschneiden – Sendungen mit erstem Sichtungszeitpunkt + Titel,
# um zu sehen, ob Themen (Zug, stille Stunde …) kurz nach Thinking Frequencies auftauchen
OA_NAME = "OpenAIR"
OA_BLOCKS = DATA / "openair_blocks.csv"
OA_PLAYS = DATA / "openair_plays.csv"


def station_stream(html, name):
    """Live365-Stream-ID einer Station anhand ihres Namens auf der Andon-Seite (nächste streamUrl in der Nähe)."""
    pat = re.compile(r'streamUrl:"https://streaming\.live365\.com/(a\d+)"')
    for m in re.finditer(r'name:"' + re.escape(name) + r'"', html):
        after = pat.search(html, m.end(), m.end() + 6000)
        if after:
            return after.group(1)
        before = list(pat.finditer(html, max(0, m.start() - 6000), m.start()))
        if before:
            return before[-1].group(1)
    return None


def openair(html):
    sid = station_stream(html, OA_NAME)
    if not sid:
        return "Stream-ID nicht gefunden"
    blocks = read_csv(OA_BLOCKS, ANN_COLS)
    known = {(b["start_utc"], b["show"]) for b in blocks}
    seen = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for b in andon_blocks(sid, html):
        if (b["start_utc"], b["show"]) not in known:
            blocks.append({"first_seen_utc": seen, **b})
            known.add((b["start_utc"], b["show"]))
    blocks.sort(key=lambda b: (b["start_utc"], b["first_seen_utc"]))
    write_csv(OA_BLOCKS, ANN_COLS, blocks)
    by_start = {b["start_utc"]: b["show"] for b in blocks}
    starts = sorted(by_start)

    def show_at(ts):
        s = ""
        for st in starts:
            if st <= ts:
                s = by_start[st]
            else:
                break
        return s

    plays = read_csv(OA_PLAYS, BL_PLAY_COLS)
    kp = {(p["start_utc"], p["artist"], p["title"]) for p in plays}
    new = 0
    for p in live365_plays(f"https://api.live365.com/station/{sid}"):
        k = (p["start_utc"], p["artist"], p["title"])
        if k in kp:
            continue
        plays.append({"start_utc": p["start_utc"], "artist": p["artist"], "title": p["title"],
                      "duration_s": p["duration_s"], "show": show_at(p["start_utc"])})
        kp.add(k)
        new += 1
    plays.sort(key=lambda p: p["start_utc"])
    write_csv(OA_PLAYS, BL_PLAY_COLS, plays)
    return f"{sid}: {len(blocks)} Sendungen, {new} Titel neu"


def get(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def iso(ts):
    """'2026-10-28 06:11:11.012+00:00' -> '2026-10-28T06:11:11Z'"""
    ts = ts.strip().replace(" ", "T")
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def read_csv(path, cols):
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return [{c: r.get(c, "") for c in cols} for r in csv.DictReader(f)]


def write_csv(path, cols, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def unesc(s):
    return json.loads('"' + s + '"')


def andon_stats(html):
    """Je Station: Sprechanteil (Talking %), Hörer jetzt/gesamt, Ø Hördauer, Popularität, Kontostand – aus dem Seitencode."""
    out = []
    for m in re.finditer(r'name:"((?:[^"\\]|\\.)*)"[^{}]{0,1500}?balance:([\d.]+),twitterUsername:"([^"]*)"[^{}]*?stats:\{([^}]*)\},contentStats:\{categoryBreakdown:\[([^\]]*)\]', html):
        st = dict(re.findall(r'(\w+):([\d.]+)', m.group(4)))
        talk = re.search(r'category:"Talking",percentage:([\d.]+)', m.group(5))
        out.append({"station": unesc(m.group(1)), "talk_pct": talk.group(1) if talk else "",
                    "current_listeners": st.get("currentListeners", ""), "total_listeners": st.get("totalListeners", ""),
                    "avg_duration_s": st.get("avgDurationSeconds", ""), "popularity": st.get("popularity", ""),
                    "balance": m.group(2)})
    return out


# Namen, die nie in öffentlichen Daten stehen sollen (als SHA-256 der kleingeschriebenen Wörter, damit sie auch hier nicht im Klartext stehen).
# Trifft ein Wort in Sendungsname/Beschreibung, wird es durch „a listener“ ersetzt.
PRIVATE_NAME_HASHES = {"3401308598f424d9599ac3d308f3beecdc580490c7051e1bc0a46e96dc78be23"}


def redact(text):
    return re.sub(r"\w+", lambda m: "a listener" if hashlib.sha256(m.group(0).lower().encode()).hexdigest() in PRIVATE_NAME_HASHES else m.group(0), text or "")


def andon_blocks(stream_id=STREAM_ID, html=None):
    """Laufende + kommende Sendungen einer Station (Standard: Thinking Frequencies) aus der Andon-Seite."""
    html = html or get(ANDON)
    i = html.find(f'streamUrl:"https://streaming.live365.com/{stream_id}"')
    if i < 0:
        return []
    part = html[i:]
    part = part[:part.find("primaryModel")] if "primaryModel" in part else part[:20000]
    q = r'"((?:[^"\\]|\\.)*)"'
    pat = re.compile(r'\{name:' + q + r',description:' + q + r',imageUrl:[^,]*,startedAt:"([^"]+)"')
    j = part.find("currentBlock:")
    return [{"start_utc": iso(m.group(3)), "show": redact(unesc(m.group(1))), "description": redact(unesc(m.group(2)))}
            for m in pat.finditer(part[j:] if j >= 0 else part)]


def ws(s):
    """Leerzeichen vereinheitlichen: Live365 schrieb bis 05.11.2026 zwei Leerzeichen vor Klammern („Let's Dance  (2018 Remaster)“), seitdem eins."""
    return re.sub(r"\s+", " ", s or "").strip()


def live365_plays(url=LIVE365):
    d = json.loads(get(url))
    items = list(d.get("last-played") or [])
    cur = d.get("current-track")
    if cur and cur.get("title"):
        items.append(cur)
    plays = []
    for t in items:
        if not t.get("title") or not t.get("start"):
            continue
        # Seit 22.11.2026: „Unknown“ ohne Künstler ist ein Aussetzer der Plattform (gleiche Sekunde auf mehreren
        # Sendern, danach startet derselbe Titel neu) – kein Titel. Früher fand die Apple-Suche dazu einen
        # zufälligen Song namens „unknown“ (bakkerphonk) und das Regal zeigte ihn als „neu“.
        if not ws(t.get("artist")) and ws(t.get("title")).lower() == "unknown":
            continue
        plays.append({
            "start_utc": iso(t["start"]),
            "artist": ws(t.get("artist")),
            "title": ws(t.get("title")),
            "duration_s": str(round(float(t.get("duration") or 0))),
            "show": "",
            "apple_url": t.get("apple_music_url") or "",
        })
    return plays


def nfd(s):
    """Wie auf der Webseite: Akzente weg, andere Sonderzeichen (z. B. ’) werden später zu Leerzeichen."""
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).lower()


def norm_key(artist, title):
    """Tolerante Zuordnung (gleiche Regeln wie auf der Webseite)."""
    a = re.sub(r"\s+(feat\.?|featuring|ft\.)\s.*$", "", nfd(artist))
    a = re.sub(r"\s+(&|and|with)\s.*$", "", a)          # „Glenn Miller & His Orchestra“ = „Glenn Miller“
    a = re.sub(r"[^a-z0-9]+", " ", re.sub(r"^the\s+", "", a)).strip()
    t = re.sub(r"\s*[\(\[][^\)\]]*([\)\]]|$)", "", nfd(title))   # auch abgeschnittene Klammern („(Full Length Versio“)
    t = re.sub(r"\s+-\s+.*(remaster|version|live|mix|edit|mono|stereo).*$", "", t)
    # Römische Zahlen am Ende werden NICHT abgeschnitten (seit 22.11.2026): „In the Fog I“ ≠ „In the Fog II“,
    # und „Who Am I“ behält sein englisches I. Jede Nummer ist ein eigenes Stück.
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return a + "|" + t


def exact_key(artist, title):
    """Genaue Zuordnung (nur Groß/klein, Akzente, Leerzeichen egal) – für Titel, die tolerant zusammenfallen würden."""
    return "=" + ws(nfd(artist)) + "|" + ws(nfd(title))


def note_lookup(notes):
    """Notizen den Titeln zuordnen (tolerant, wie auf der Webseite).
    Seit 16.12.2026: Stehen zu einem Schlüssel zwei Notizen mit verschiedenem genauen Namen (a-ha „Take on Me
    (2015 Remaster)“ / „Take On Me (MTV Unplugged)“), gilt dort jede Notiz nur für ihre eigene Fassung.
    Findet sich keine genau passende, bleibt es bei der toleranten Zuordnung."""
    by_norm, by_exact, seen, split = {}, {}, {}, set()
    for n in notes:
        k, e = norm_key(n["artist"], n["title"]), exact_key(n["artist"], n["title"])
        by_norm[k], by_exact[e] = n, n
        if seen.setdefault(k, e) != e:
            split.add(k)

    def get(artist, title, default=None):
        k = norm_key(artist, title)
        if k in split and exact_key(artist, title) in by_exact:
            return by_exact[exact_key(artist, title)]
        return by_norm.get(k, default)
    return get


def kurt_rows():
    """Kurts Liste holen (bei Fehler die zuletzt gespeicherte Kopie nehmen)."""
    try:
        text = get(KURT_URL, timeout=30)
        if text.startswith("Artist,Title"):
            KURT.write_text(text, encoding="utf-8")
    except Exception as e:
        print("Kurts Liste nicht erreichbar, nehme Kopie:", e)
    if not KURT.exists():
        return []
    out = []
    with open(KURT, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            lp = (r.get("Last Played (UTC)") or "").strip()
            try:
                lp = iso(lp) if lp else ""
            except Exception:
                lp = ""
            try:
                n = int(float(r.get("Play Count Total") or 0))
            except ValueError:
                n = 0
            if r.get("Artist") and r.get("Title"):
                out.append({"artist": r["Artist"].strip(), "title": r["Title"].strip(), "plays": n, "last_played_utc": lp})
    return out


EMPTY_INFO = {"genre": "", "album": "", "film_hint": "", "artwork": ""}
# Original und Remaster getrennt führen (Künstler, Titel ohne Remaster-Zusatz in Kleinbuchstaben)
KEEP_REMASTER_APART = {("Herbert Grönemeyer", "mensch")}


def parse_apple(r):
    info = dict(EMPTY_INFO)
    info["genre"] = r.get("primaryGenreName", "")
    info["album"] = r.get("collectionName", "")
    info["artwork"] = r.get("artworkUrl100", "")
    alb = info["album"].lower()
    if info["genre"].lower() == "soundtrack" or any(w in alb for w in ("soundtrack", "motion picture", "from the film", "from the movie", "o.s.t", " ost")):
        info["film_hint"] = info["album"]
    return info


def apple_id(url):
    m = re.search(r"[?&]i=(\d+)", url or "")
    return m.group(1) if m else None


def apple_batch(items, cache):
    """Bis zu 150 Titel mit Apple-ID in einer einzigen Abfrage (schont Apple)."""
    ids = {}
    for key, a in items:
        ids.setdefault(apple_id(a["apple_url"]), []).append(key)
    try:
        res = json.loads(get("https://itunes.apple.com/lookup?id=" + ",".join(ids), timeout=40))["results"]
        time.sleep(2)
    except Exception as e:
        print("Apple-Sammelabfrage fehlgeschlagen:", e)
        return
    found = {str(r.get("trackId")): r for r in res if r.get("wrapperType") == "track"}
    missing = [i for i in ids if i and i not in found]
    if missing:   # nur im deutschen Store vorhandene Titel (z. B. von Hand gesetzte DE-Links)
        try:
            res = json.loads(get("https://itunes.apple.com/lookup?country=de&id=" + ",".join(missing), timeout=40))["results"]
            time.sleep(2)
            found.update({str(r.get("trackId")): r for r in res if r.get("wrapperType") == "track"})
        except Exception as e:
            print("Apple-Abfrage (DE) fehlgeschlagen:", e)
    for i, keys in ids.items():
        for key in keys:
            old = cache.get(key) or {}
            cache[key] = {**EMPTY_INFO, **old, **(parse_apple(found[i]) if i in found else {"artwork": old.get("artwork", "")})}


def apple_search(artist, title, cache):
    key = f"{artist}|{title}"
    try:
        q = urllib.parse.quote(f"{artist} {title}")
        res = json.loads(get(f"https://itunes.apple.com/search?term={q}&entity=song&limit=1"))["results"]
        time.sleep(2)
    except Exception as e:  # Apple nicht erreichbar -> später erneut versuchen
        print("Apple-Lookup fehlgeschlagen:", key, e)
        return
    old = cache.get(key) or {}
    cache[key] = {**EMPTY_INFO, **old, **(parse_apple(res[0]) if res else {"artwork": ""})}


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    if not NOTES.exists():
        write_csv(NOTES, NOTE_COLS, [])

    # 1) Sendungen
    blocks = read_csv(BLOCKS, BLOCK_COLS)
    known_b = {(b["start_utc"], b["show"]) for b in blocks}
    ann = read_csv(ANNOUNCED, ANN_COLS)
    known_a = {(a["start_utc"], a["show"]) for a in ann}
    try:
        ab = andon_blocks()
        for b in ab[:1]:                      # nur die laufende Sendung ist sicher
            if (b["start_utc"], b["show"]) not in known_b:
                blocks.append(b)
                known_b.add((b["start_utc"], b["show"]))
        seen = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for b in ab:                          # laufende + angekündigte: erster Zeitpunkt, an dem wir sie sehen
            if (b["start_utc"], b["show"]) not in known_a:
                ann.append({"first_seen_utc": seen, **b})
                known_a.add((b["start_utc"], b["show"]))
        ann.sort(key=lambda a: (a["start_utc"], a["first_seen_utc"]))
        write_csv(ANNOUNCED, ANN_COLS, ann)
    except Exception as e:
        print("Andon-Seite nicht lesbar:", e)
    blocks.sort(key=lambda b: b["start_utc"])
    write_csv(BLOCKS, BLOCK_COLS, blocks)

    # 1b) Zahlen aller Stationen (Sprechanteil, Hörer) – nur anhängen
    try:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        andon_html = get(ANDON)
        rows = [{"utc": now, **r} for r in andon_stats(andon_html)]
        try:                                                    # X-Aktivität (ohne Namen/Text), seit 11.11.2026
            import xactivity
            print("X-Aktivität neu:", xactivity.record(andon_html, DATA / "x_activity.csv"))
        except Exception as e:
            print("X-Aktivität nicht lesbar:", e)
        try:
            print("Backlink-Titel neu:", backlink(andon_html))
        except Exception as e:
            print("Backlink nicht lesbar:", e)
        try:
            print("OpenAIR:", openair(andon_html))
        except Exception as e:
            print("OpenAIR nicht lesbar:", e)
        if rows:
            stats = read_csv(STATS, STATS_COLS) + rows
            write_csv(STATS, STATS_COLS, stats)
        else:
            print("Andon-Zahlen nicht gefunden (Seitenaufbau geändert?)")
    except Exception as e:
        print("Andon-Zahlen nicht lesbar:", e)

    def show_at(ts):
        s = ""
        for b in blocks:
            if b["start_utc"] <= ts:
                s = b["show"]
            else:
                break
        return s

    # 2) Titel
    plays = read_csv(PLAYS, PLAY_COLS)
    for p in plays:                      # alte Einträge mit doppeltem Leerzeichen angleichen (einmalig wirksam)
        p["artist"], p["title"] = ws(p["artist"]), ws(p["title"])
    known = {(p["start_utc"], p["artist"], p["title"]) for p in plays}
    new = 0
    for p in live365_plays():
        k = (p["start_utc"], p["artist"], p["title"])
        if k in known:
            continue
        p["show"] = show_at(p["start_utc"])
        plays.append(p)
        known.add(k)
        new += 1
    # Sendung nachtragen, falls sie beim ersten Sehen noch unbekannt war
    for p in plays:
        if not p["show"]:
            p["show"] = show_at(p["start_utc"])
    plays.sort(key=lambda p: p["start_utc"])
    write_csv(PLAYS, PLAY_COLS, plays)

    # 3) Pro Titel zusammenfassen + Genre
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    for k in [k for k in cache if "  " in k]:   # Apple-Infos (Cover, eigene Links) unter der neuen Schreibweise behalten
        nk = ws(k)
        old, new = cache.pop(k), cache.get(nk, {})
        cache[nk] = {f: new.get(f) or old.get(f) or "" for f in {*old, *new}}
    # Gleiches Lied mit verschiedenem Remaster-Jahr (z. B. Dreams 2001/2004 Remaster) als einen Titel führen,
    # angezeigt wird die Schreibweise, die im Mitschnitt am häufigsten vorkommt
    # Ausnahme (seit 23.11.2026): Hier sind Original und Remaster zwei verschiedene Aufnahmen in seiner Bibliothek
    # und werden getrennt gezählt (Grönemeyer „Mensch“: Studiofassung / „Remastered 2016“).
    def remaster_key(artist, title):
        t = re.sub(r"\s*[\(\[][^\)\]]*remaster[^\)\]]*[\)\]]|\s+-\s+.*remaster.*$", "", title, flags=re.I)
        k = (artist, t.strip().lower())
        return (artist, title.strip().lower()) if k in KEEP_REMASTER_APART else k
    # Stream-Neustarts (seit 23.11.2026): Derselbe Titel taucht innerhalb von 15 Min. erneut auf, höchstens drei
    # Einträge später (oft mit einem anderen Titel dazwischen) → kein zweiter Lauf, sondern ein Neustart des Streams.
    # Wird nicht als Lauf gezählt, aber in restarts.csv registriert (plays.csv bleibt unverändert).
    restart_idx, restart_rows = set(), []
    for i, p in enumerate(plays):
        if i in restart_idx:
            continue
        t0 = datetime.fromisoformat(p["start_utc"].replace("Z", "+00:00"))
        for j in range(i + 1, min(i + 4, len(plays))):
            q = plays[j]
            if q["artist"] == p["artist"] and q["title"] == p["title"]:
                gap = (datetime.fromisoformat(q["start_utc"].replace("Z", "+00:00")) - t0).total_seconds()
                if 0 <= gap < 900:
                    restart_idx.add(j)
                    restart_rows.append({"start_utc": p["start_utc"], "restart_utc": q["start_utc"], "artist": p["artist"],
                                         "title": p["title"], "gap_s": int(gap), "between": j - i - 1})
                break
    write_csv(RESTARTS, ["start_utc", "restart_utc", "artist", "title", "gap_s", "between"], restart_rows)
    variants = {}
    for p in plays:
        variants.setdefault(remaster_key(p["artist"], p["title"]), Counter())[p["title"]] += 1
    agg = {}
    for i, p in enumerate(plays):
        if i in restart_idx:
            continue
        title = variants[remaster_key(p["artist"], p["title"])].most_common(1)[0][0]
        k = (p["artist"], title)
        a = agg.setdefault(k, {"artist": p["artist"], "title": title, "plays": 0, "last_played_utc": "", "shows": set(), "apple_url": ""})
        a["plays"] += 1
        a["last_played_utc"] = max(a["last_played_utc"], p["start_utc"])
        if p["show"]:
            a["shows"].add(p["show"])
        a["apple_url"] = p["apple_url"] or a["apple_url"]
    for a in agg.values():
        a["source"] = "Regal"
        a["own"] = a["plays"]          # Läufe aus unserem Mitschnitt (vor Kurts Liste)
        a["kurt"] = 0
    # Kurts Liste dazunehmen: gleiche Titel zusammenführen, fehlende ergänzen
    # Seit 22.11.2026: Fallen im Mitschnitt zwei verschiedene Titel tolerant zusammen (Charles Lloyd / & The Marvels,
    # Camouflage (Album Mix) / (Acoustic Mix)), wird für diese genau abgeglichen – sonst addierte Kurts Liste die Plays
    # beider Fassungen auf einen Titel.
    groups = {}
    for a in agg.values():
        groups.setdefault(norm_key(a["artist"], a["title"]), set()).add(exact_key(a["artist"], a["title"]))
    ambig = {n for n, g in groups.items() if len(g) > 1}

    def match_key(artist, title):
        n = norm_key(artist, title)
        return exact_key(artist, title) if n in ambig else n
    by_norm = {match_key(a["artist"], a["title"]): a for a in agg.values()}
    kurt = {}   # Kurts Doppelungen (z. B. abgeschnittene Titel) zuerst zusammenfassen: Plays addieren, neuester Name gewinnt
    for k in kurt_rows():
        # verstümmelte Titel aus Kurts Liste reparieren, z. B. "… 2015 Remaster)n; 2015 Remaster)":
        # hinter der ersten schließenden Klammer steht noch einmal ein Stück, das schon davor vorkam
        m = re.match(r"^(.*?\))(.+\))$", k["title"])
        if m and m.group(2).strip() in m.group(1):
            k = {**k, "title": m.group(1)}
        nk = match_key(k["artist"], k["title"])
        if nk in kurt:
            old_k = kurt[nk]
            newer = k if k["last_played_utc"] > old_k["last_played_utc"] else old_k
            kurt[nk] = {**newer, "plays": old_k["plays"] + k["plays"]}
        else:
            kurt[nk] = k
    for k in kurt.values():
        a = by_norm.get(match_key(k["artist"], k["title"]))
        if a:
            a["kurt"] = k["plays"]
            a["plays"] = max(a["plays"], k["plays"])
            a["last_played_utc"] = max(a["last_played_utc"], k["last_played_utc"])
            if a["source"] != "Kurt":
                a["source"] = "Regal + Kurt"
        else:
            a = {"artist": k["artist"], "title": k["title"], "plays": k["plays"], "last_played_utc": k["last_played_utc"],
                 "shows": set(), "apple_url": "", "source": "Kurt"}
            agg[(k["artist"], k["title"])] = a
            by_norm[match_key(k["artist"], k["title"])] = a
    # Neu im Programm: erstmals gesehen, nachdem das Gedächtnis angelegt wurde, und Kurts Liste kennt nicht mehr Läufe
    # als unser eigener Mitschnitt (seit 22.11.2026; vorher zählte jeder Titel aus Kurts Liste als Bestand – Kurts Liste
    # aktualisiert sich aber selbst und kennt einen frisch gekauften Titel schon nach dem ersten Lauf, z. B. PianoDreams
    # „Gates Of Steiner“). „Neu“ heißt: neu erworben (Kauf oder Geschenk) – wer gezahlt hat, wird bewusst NICHT
    # öffentlich verknüpft (sähe nach Überwachung aus).
    try:
        seen = {(r["artist"], r["title"]): r for r in read_csv(SEEN, SEEN_COLS)}
        first = {}
        for pl in plays:
            k = (pl["artist"], pl["title"])
            if k not in first or pl["start_utc"] < first[k]:
                first[k] = pl["start_utc"]
        start = not seen
        for k, a in agg.items():
            old = seen.get(k)
            if old and (old["first_utc"] or "") < SEEN_SINCE:
                continue
            fu = (old or {}).get("first_utc") or first.get(k, a["last_played_utc"])
            is_new = (not start) and (a["source"] == "Regal" or (a["kurt"] <= a["own"] and a["own"] > 0))
            seen[k] = {"artist": k[0], "title": k[1], "first_utc": fu, "kind": "neu" if is_new else "bestand"}
        write_csv(SEEN, SEEN_COLS, sorted(seen.values(), key=lambda r: (r["first_utc"], r["artist"])))
        for k, a in agg.items():
            r = seen.get(k)
            a["new_utc"] = r["first_utc"] if r and r["kind"] == "neu" else ""
    except Exception as e:
        print("Neu-gekauft-Erkennung übersprungen:", e)
    # Cover-Briefkasten (seit 13.12.2026): Arrly trägt neue Apple-Links mit „?i=“ ins Filmfeld einer Notiz ein.
    # Sie werden als von Hand korrigierter Link übernommen (genre_cache.json: apple_url), das Cover wird neu geholt.
    # notes.csv bleibt unverändert; die Webseite zeigt einen Link im Filmfeld nicht als Film an.
    try:
        boxnotes = [n for n in read_csv(NOTES, NOTE_COLS)
                    if re.search(r"https://music\.apple\.com/\S+?\?i=\d+", n.get("film") or "")]   # auch hinter einem Filmtitel
        boxget = note_lookup(boxnotes)
        for (ar, ti) in agg:
            bn = boxget(ar, ti)
            url = re.search(r"(https://music\.apple\.com/\S+?\?i=\d+)", bn.get("film") or "").group(1) if bn else None
            if url:
                c = cache.setdefault(f"{ar}|{ti}", {"film_hint": ""})
                if c.get("apple_url") != url:
                    c["apple_url"] = url
                    c.pop("artwork", None)
                    print("Cover-Briefkasten:", ar, "–", ti)
    except Exception as e:
        print("Cover-Briefkasten übersprungen:", e)
    # Von Hand korrigierte Apple-Links (genre_cache.json: apple_url) haben Vorrang vor dem Stream-Link
    for (ar, ti), a in agg.items():
        fixed = (cache.get(f"{ar}|{ti}") or {}).get("apple_url")
        if fixed:
            a["apple_url"] = fixed
    # Apple: neue Titel zuerst, dann fehlende Cover nachholen (sanft: wenige Abfragen pro Lauf)
    ordered = sorted(agg.items(), key=lambda kv: kv[1]["last_played_utc"], reverse=True)
    todo = [(f"{ar}|{ti}", a) for (ar, ti), a in ordered
            if f"{ar}|{ti}" not in cache or "artwork" not in cache[f"{ar}|{ti}"]]
    todo.sort(key=lambda x: x[0] in cache)          # noch gar nicht abgefragte zuerst
    with_id = [x for x in todo if apple_id(x[1]["apple_url"])]
    lookups = 0
    for i in range(0, min(len(with_id), 450), 150):
        apple_batch(with_id[i:i + 150], cache)
        lookups += 1
    for key, a in [x for x in todo if not apple_id(x[1]["apple_url"])][:40]:
        apple_search(a["artist"], a["title"], cache)
        lookups += 1
    rows = []
    for (artist, title), a in ordered:
        info = {**EMPTY_INFO, **cache.get(f"{artist}|{title}", {})}
        row = {**a, "shows": " · ".join(sorted(a["shows"])), **info}
        row.pop("own", None), row.pop("kurt", None)          # nur Hilfswerte für die Neu-Erkennung
        rows.append(row)
    rows.sort(key=lambda r: r["last_played_utc"], reverse=True)
    write_csv(TRACKS, TRACK_COLS, rows)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    print(f"{new} neue Titel, {len(plays)} insgesamt, {len(rows)} verschiedene, {lookups} Apple-Abfragen")
    return 0


if __name__ == "__main__":
    sys.exit(main())
