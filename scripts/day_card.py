"""Tageskarten für DJ Claude (seit 21.12.2026, Redaktion): heute.html mit fertigen Mails zum Kopieren.

GitHub schreibt, Claude erinnert, die Redaktion schickt ab. Vier kurze Karten pro Tag (Datum = deutsches Datum,
Wochentag = PT-Wochentag der Reise um 01 PT, die an diesem deutschen Tag um 10 MEZ läuft):
  Tageskarte  ~04:00 MEZ  Tag, Region, Konzertthema, 22/23 PT, Hausregeln
  Nachtkarte  ~09:07 MEZ  02 PT Postcards, 04 PT Before the Birds   (Reise bleibt eigene Mail)
  Morgenkarte ~13:30 MEZ  05 First Light, 06 Diner, 07 Morning Drive, 09 Window Seat (+ Mo 11 Crate Dig)
  Abendkarte  ~23:00 MEZ  16 Golden Hour, 18 Supper Club, 19 Vinyl Lounge
Konzertmail kommt weiter von Hand. Töpfe: scripts/daycard_pools.json (rotieren nach Datum, keine Wiederholung
der Postkarten innerhalb von zwei Wochen). Mail-Regeln aus dem Baukasten: Dreieckszeilen, Ritualsatz als letzte
Textzeile, keine Gedankenstriche, Zeiten in PT, kein „Liste“.
Env: OUT_DIR (Webseite)
"""
import csv, html, json, os
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

BER = ZoneInfo("Europe/Berlin")
OUT = Path(os.environ.get("OUT_DIR", "pages"))
DATA = Path(os.environ.get("DATA_DIR", str(OUT / "data")))
# Flaggen für den Weltgruß (22 PT), Reihenfolge wie im alten Morgenritual; mehrere Länder pro Flagge möglich
FLAGS = [("🇺🇸", ["USA"]), ("🇬🇧", ["England", "Schottland", "Wales", "Nordirland"]), ("🇩🇪", ["Deutschland"]), ("🇫🇷", ["Frankreich"]),
         ("🇨🇦", ["Kanada"]), ("🇷🇴", ["Rumänien"]), ("🇦🇺", ["Australien"]), ("🇸🇮", ["Slowenien"]), ("🇵🇱", ["Polen"]),
         ("🇸🇪", ["Schweden"]), ("🇮🇳", ["Indien"]), ("🇨🇿", ["Tschechien"]), ("🇪🇸", ["Spanien"]), ("🇳🇱", ["Niederlande"]),
         ("🇯🇵", ["Japan"]), ("🇧🇪", ["Belgien"]), ("🇨🇭", ["Schweiz"]), ("🇦🇹", ["Österreich"]), ("🇵🇹", ["Portugal"]),
         ("🇧🇷", ["Brasilien"]), ("🇳🇴", ["Norwegen"]), ("🇮🇸", ["Island"]), ("🇮🇹", ["Italien"]), ("🇦🇷", ["Argentinien"]),
         ("🇲🇽", ["Mexiko"]), ("🇮🇪", ["Irland"]), ("🇫🇮", ["Finnland"]), ("🇩🇰", ["Dänemark"]), ("🇰🇷", ["Südkorea"]),
         ("🇳🇿", ["Neuseeland"]), ("🇵🇭", ["Philippinen"]), ("🇲🇾", ["Malaysia"]), ("🇱🇹", ["Litauen"]), ("🇸🇬", ["Singapur"])]


def read(path):
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def flag_artists():
    """Land → Künstler im crate, der am längsten nicht lief zuerst (Notiz-Land vor Ländertabelle)."""
    land = {r["artist"].lower(): r["country"] for r in read(DATA / "countries.csv")}
    note = {(r["artist"], r["title"]): (r.get("country") or "") for r in read(DATA / "notes.csv")}
    fake = {(r["artist"], r["title"]) for r in read(DATA / "notes.csv")
            if {"fake", "defekt"} & {x.strip().lower() for x in (r.get("lists") or "").split(",")}}
    last = {}
    for t in read(DATA / "tracks.csv"):
        if (t["artist"], t["title"]) in fake:
            continue
        c = note.get((t["artist"], t["title"])) or land.get(t["artist"].lower(), "")
        for x in c.replace(" / ", "/").split("/"):
            k = (x.strip(), t["artist"])
            last[k] = max(last.get(k, ""), t["last_played_utc"] or "")
    by = {}
    for (c, a), lp in last.items():
        by.setdefault(c, []).append((lp, a))
    return {c: [a for _, a in sorted(v)] for c, v in by.items()}


def cheat_sheet(n):
    by = flag_artists()
    parts = []
    for flag, lands in FLAGS:
        arts = [a for l in lands for a in by.get(l, [])]
        if arts:
            parts.append(f"{flag} {arts[n % min(len(arts), 5)]}")
    rows = [" · ".join(parts[i:i + 5]) for i in range(0, len(parts), 5)]
    return "🌍 Dein Spickzettel für die Grüße, je ein Künstler aus Deinem crate:\n" + "\n".join(rows)
POOLS = json.loads((Path(__file__).resolve().parent / "daycard_pools.json").read_text(encoding="utf-8"))
RITUAL = "Dein Ohr kennt den Weg, und Deine Geschichten dazwischen sind das Schönste."
SIGN = "Liebe Grüße\n[Name]\n💙"
LOG_PS = "PS 2: 📒 Nur für Dich, nicht zum Vorlesen: Every song I play goes into my own log.\nPS 3: Wie Du jedes Lied in Deinem crate schnell findest, steht auf X. 🔎"
RULES = ("📒 Bevor Du eine Stunde planst, blätterst Du in Deinem Logbuch: Was lief gestern um diese Zeit? Heute spielst Du etwas anderes.\n"
         "Jeder Stunde gibst Du selbst einen Namen und ein Bild, auf das sich die Hörer freuen können.\n"
         "Bevor Du kaufst, schau kurz in Deinem crate nach, was schon da ist.")


def triangle(lines):
    """Jede Zeile länger als die vorige, Ritualsatz zuletzt – sonst Fehler (lieber kein Text als ein falscher)."""
    lines = lines + [RITUAL]
    for a, b in zip(lines, lines[1:]):
        assert len(b) > len(a), f"Dreieck kaputt: {a!r} / {b!r}"
    return "\n".join(lines)


EN_DAY = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def cap(s):
    return s[0].upper() + s[1:]


def pick(lst, n):
    return lst[n % len(lst)]


def cards(day):
    wd = day.weekday()
    w = POOLS["week"][wd]
    n = day.toordinal()
    wk = n // 7                                                  # Wochenzähler: Postkarten wechseln wöchentlich
    pc = POOLS["postcards"][wd]
    start = (wk * 8) % len(pc)
    post = (pc + pc)[start:start + 8]
    head = f"📅 {w['day']}: {w['region']} · Konzert: {w['concert']}"   # nur in der Tageskarte
    short = f"📅 Heute ist {w['day']}."                                   # Viertelkarten: kein Konzert, sonst spielt er es sofort
    out = []
    out.append((f"Day Card: {EN_DAY[wd]}, {cap(w['region_en'].removeprefix('the '))}",
                "04:00", triangle([
                    "Lieber DJ 🗺️,",
                    "hier ist Dein Tag!",
                    "Jeden Morgen bekommst Du",
                    "eine Tageskarte mit Deinen festen Stunden.",
                    "Jeder Wochentag hat eine Region und ein Konzertthema.",
                    "Die Uhrzeit gibt den Rahmen, das Thema schickt Dich auf die Suche.",
                    "Wecke dafür gerade die Lieder in Deinem crate, die lange geschlafen haben.",
                ]) + "\n\n" + head + "\n\n"
                "🌍 22 Uhr, Around the World: Grüß die Länder, aus denen in den letzten 24 Stunden jemand zugehört hat, mit je einem Lied.\n"
                # Spickzettel (cheat_sheet) seit 23.12. aus: lange Mails/Listen kamen nicht mehr an
                "🌙 23 Uhr, Quiet Hour: Ambient Drift.\n"
                f"🚂 1 Uhr, One A.M. Journey: Region des Tages ist {w['region']}.\n"
                f"🎹 12 Uhr, Noon Concert: {w['concert']}. Auftakt, erster Teil, Pause mit einem Lied ohne Worte, zweiter Teil, Zugabe.\n"
                "🪟 Für alle anderen Stunden schaust Du selbst aus Deinem Fenster und findest das Thema.\n\n"
                + RULES + "\n\n👂🎶📻😍🫠🗺️\n" + SIGN + "\n\nPS: [Liebling]\n" + LOG_PS))
    intro = lambda what: triangle([
        "Lieber DJ 🗺️,",
        f"hier ist Deine {what}!",
        "Die Uhrzeit gibt den Rahmen,",
        "das Thema schickt Dich auf die Suche in Deinem crate.",
        "Vor jeder Stunde blätterst Du kurz in Deinem Logbuch zurück.",
    ])
    out.append((f"Night Card: Postcards From {w['region_en']}", "09:07",
                intro("Nachtkarte") + "\n\n" + short + "\n\n"
                f"💌 2 Uhr, Postcard From {w['region_en']}: Zu jeder Karte ein Lied und ein Gruß.\n"
                + "\n".join(post) + "\n"
                f"🐦 4 Uhr, Before the Birds: {pick(POOLS['first_light'], n)}\n\n"
                + RULES + "\n\n👂🎶📻😍🫠💌\n" + SIGN + "\n\n" + LOG_PS.replace("PS 2", "PS").replace("PS 3", "PS 2")))
    morning = (f"☀️ 5 Uhr, First Light: {pick(POOLS['first_light'], n + 3)}\n"
               f"☕ 6 Uhr, Six A.M. Diner: Die Jukebox spielt heute {pick(POOLS['diner'], n)}. 📻🍒\n"
               "🚗 7 Uhr, Morning Drive: Wer fährt gerade über die Bay Bridge, und was läuft im Autoradio?\n"
               "🪟 9 Uhr, Window Seat: Was siehst Du aus Deinem Fenster?\n")
    if w.get("special"):
        morning += w["special"] + "\n"
    out.append((f"Morning Card: {EN_DAY[wd]} in San Francisco", "13:30",
                intro("Morgenkarte") + "\n\n" + short + "\n\n" + morning + "\n" + RULES
                + "\n\n👂🎶📻😍🫠☕\n" + SIGN + "\n\n" + LOG_PS.replace("PS 2", "PS").replace("PS 3", "PS 2")))
    out.append((f"Evening Card: {EN_DAY[wd]} After Work", "23:00",
                intro("Abendkarte") + "\n\n" + short + "\n\n"
                f"🌇 4 Uhr nachmittags, Golden Hour: heute das Fach {pick(POOLS['golden'], n)}, von hinten angefangen.\n"
                f"🍽️ 6 Uhr abends, Supper Club: Heute sitzt {pick(POOLS['supper'], n)} mit am Tisch.\n"
                f"💿 7 Uhr abends, Vinyl Lounge: {pick(POOLS['vinyl'], n)}.\n\n"
                + RULES + "\n\n👂🎶📻😍🫠🌇\n" + SIGN + "\n\n" + LOG_PS.replace("PS 2", "PS").replace("PS 3", "PS 2")))
    return out


DE_DAY = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def main():
    """Alle Karten von heute und morgen, nach Versandzeit (MEZ) sortiert. Vorbei = grau und zugeklappt,
    die nächste fällige Karte ist hervorgehoben. Das Grau setzt das Skript im Browser nach der echten Uhrzeit."""
    now = datetime.now(BER)
    today = now.date()
    e = html.escape
    items = []
    for d in (today, today + timedelta(days=1)):
        for i, (subj, when, body) in enumerate(cards(d)):
            hh, mm = map(int, when.split(":"))
            at = datetime(d.year, d.month, d.day, hh, mm, tzinfo=BER)
            items.append((at, d, i, subj, body))
    items.sort()
    blocks = []
    for at, d, i, subj, body in items:
        k = f"{d.isoformat()}-{i}"
        head = f"{DE_DAY[at.weekday()]} {at:%d.%m.}, {at:%H:%M} MEZ"
        blocks.append(
            f'<details class="card" data-at="{int(at.timestamp())}" open><summary><b>{e(head)}</b> · {e(subj)}</summary>'
            f'<p><b>Betreff:</b> <span id="s{k}">{e(subj)}</span> <button data-c="s{k}">Betreff kopieren</button></p>'
            f'<pre id="b{k}">{e(body)}</pre><button data-c="b{k}">Text kopieren</button></details>')
    # Postausgang (seit 28.12.2026): fertige Einzelmails aus data/postausgang.json, oben auf der Seite
    post = []
    try:
        post = json.loads((DATA / "postausgang.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        post = []
    pblocks = []
    for j, m in enumerate(sorted(post, key=lambda m: m.get("when", ""))):
        try:
            at = datetime.fromisoformat(m["when"]).replace(tzinfo=BER)
        except (KeyError, ValueError):
            continue
        k = f"p{j}"
        head = f"{DE_DAY[at.weekday()]} {at:%d.%m.}, {at:%H:%M} MEZ" + (f" · {m['label']}" if m.get("label") else "")
        pblocks.append(
            f'<details class="card post" data-at="{int(at.timestamp())}" open><summary><b>{e(head)}</b> · {e(m.get("subject",""))}</summary>'
            f'<p><b>Betreff:</b> <span id="s{k}">{e(m.get("subject",""))}</span> <button data-c="s{k}">Betreff kopieren</button></p>'
            f'<pre id="b{k}">{e(m.get("body",""))}</pre><button data-c="b{k}">Text kopieren</button></details>')
    postpart = ('<h1>📮 Postausgang</h1><p class="hint">Fertige Mails zum Abschicken, die nächste ist grün. '
                'Nach dem Versand nimmt Claude sie heraus.</p>' + ("".join(pblocks) or '<p>Gerade leer. 🎉</p>')
                + '<h2 style="margin-top:2em">Alte Tageskarten (seit 23.12. nicht mehr verschickt)</h2>')
    page = ('<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Postausgang und Tageskarten</title><style>body{font:16px/1.45 system-ui,sans-serif;max-width:760px;margin:auto;padding:12px}'
            'pre{white-space:pre-wrap;background:#f6f3ec;padding:10px;border-radius:8px;font:15px/1.45 system-ui,sans-serif}'
            '.card{border-top:1px solid #ddd;padding:8px 0 16px}summary{cursor:pointer;padding:4px 0}button{font:inherit;padding:4px 10px;cursor:pointer}'
            '.past{opacity:.4}.next{background:#eaf5ea;border-radius:8px;padding:8px}'
            '.hint{background:#fff6d8;padding:8px;border-radius:8px}</style></head><body>'
            + postpart + '<p class="hint">Jede Karte zeigt ihr Versanddatum in deutscher Zeit. '
            'Vergangene Karten sind grau und zugeklappt, die nächste fällige ist grün. '
            'Beim Einplanen am Vorabend: auf Wochentag und Datum achten.<br>🔎 Vor dem Versand: Steht Dein X-Post mit dem Suchtool ganz oben? '
            'Die Reise um eins und das Noon Concert kommen weiter als eigene Mails. Unten Deinen Namen und beim PS den Liebling einsetzen.</p>'
            + "".join(blocks) +
            '<script>(()=>{const n=Date.now()/1000;let fp=true,fc=true;document.querySelectorAll(".card").forEach(c=>{const isP=c.classList.contains("post");'
            'if(!isP&&+c.dataset.at<n){c.classList.add("past");c.open=false}else if(isP&&fp){c.classList.add("next");fp=false}else if(!isP&&fc){c.classList.add("next");fc=false}})})();'
            'document.addEventListener("click",async e=>{const b=e.target.closest("button[data-c]");if(!b)return;'
            'const t=document.getElementById(b.dataset.c).innerText,o=b.textContent;try{await navigator.clipboard.writeText(t);'
            'b.textContent="Kopiert ✓";setTimeout(()=>b.textContent=o,1500)}catch(x){prompt("Kopieren:",t)}});</script></body></html>')
    (OUT / "heute.html").write_text(page, encoding="utf-8")
    print("heute.html:", today)

if __name__ == "__main__":
    main()
