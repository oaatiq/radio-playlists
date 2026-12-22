"""Turning Radio Browser's records into clean, de-duplicated, ranked stations. No network here."""
import ipaddress
import re
import unicodedata
from collections import defaultdict
from urllib.parse import quote, urlsplit

GENRES = [  # first match wins; words are compared with a station's tags
    ("News & Talk", "news talk noticias info politics sport sports"),
    ("Classical", "classical klassik classique clasica"),
    ("Jazz & Blues", "jazz blues"),
    ("Religious", "christian gospel catholic religious islam islamic quran coran worship cristiana"),
    ("Rock & Metal", "rock metal punk alternative indie"),
    ("Electronic & Dance", "dance electronic house techno trance edm ambient lounge chillout chill"),
    ("Hip-Hop & R&B", "hiphop rap rnb urban soul funk"),
    ("Country & Folk", "country folk"),
    ("Latin", "latin salsa reggaeton bachata cumbia"),
    ("Oldies", "oldies 60s 70s 80s 90s retro"),
    ("Pop & Hits", "pop hits top40 charts"),
]
GENRES = [(name, frozenset(words.split())) for name, words in GENRES]
SESSION = re.compile(r"[?&;](session-?id|sid|token|sig|signature|expires?|listenerid)=", re.I)
STATION_LISTS = (".pls", ".m3u", ".asx", ".xspf")


def clean_text(value, limit=120):
    """One line of plain text: no control, invisible or direction-changing characters, no double quotes."""
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c
                   for c in str(value or "") if unicodedata.category(c) not in ("Cf", "Cs", "Co", "Cn"))
    return re.sub(r"\s+", " ", text.replace('"', "'")).strip()[:limit].strip()


def clean_url(value):
    """[value] as an address safe to write on a playlist line, or None. Public http(s) hosts only."""
    raw = str(value or "").strip()
    if not raw or re.search(r'[\s"<>\\\x00-\x1f\x7f]', raw):
        return None
    raw = raw.split("#", 1)[0]
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").rstrip(".").lower()
        parts.port  # raises when it is not a number
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host or "@" in parts.netloc or not host.isascii():
        return None
    try:
        if not ipaddress.ip_address(host).is_global:
            return None
    except ValueError:  # a name, not an IP address
        if "." not in host or host.endswith((".local", ".localhost", ".internal", ".lan")) or host[-1].isdigit():
            return None
    # MotionTV reads "|" as the start of request headers, so it must not appear as itself.
    return quote(raw, safe="%/:=&?~+!$,;'@()*[]-._")


def url_key(url):
    """The same for http and https, default ports and a trailing slash, to find duplicates by."""
    p = urlsplit(url)
    port = f":{p.port}" if p.port and p.port not in (80, 443) else ""
    return f"{p.hostname}{port}{p.path.rstrip('/')}?{p.query}"


def genre_of(tags):
    text = str(tags or "").lower().replace("hip-hop", "hiphop").replace("hip hop", "hiphop").replace("top 40", "top40")
    words = set(re.split(r"[ ,/]+", text))
    return next((name for name, wanted in GENRES if words & wanted), "")


def read_blocklist(text):
    return {line.split("#", 1)[0].strip().lower() for line in text.splitlines()} - {""}


def is_blocked(uuid, url, blocked):
    labels = (urlsplit(url).hostname or "").split(".")
    return uuid.lower() in blocked or any(".".join(labels[i:]) in blocked for i in range(len(labels)))


def extra_records(extras, countries):
    """extra_stations.json in the form of Radio Browser's records. A mistake in it stops the build."""
    records = []
    for e in extras:
        if (not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", e.get("id", "")) or not clean_text(e.get("name"))
                or e.get("country") not in countries or not clean_url(e.get("url"))):
            raise SystemExit(f"extra_stations.json: id, name, country or url is missing or wrong in {e}")
        records.append({"stationuuid": e["id"], "name": e["name"], "countrycode": e["country"], "url": e["url"],
                        "favicon": e.get("logo"), "tags": e.get("tags"), "lastcheckok": 1, "hls": 1, "extra": True})
    if len({r["stationuuid"] for r in records}) < len(records):
        raise SystemExit("extra_stations.json: two stations have the same id")
    return records


def prepare(records, countries, blocked=frozenset(), previous=frozenset()):
    """
    The usable stations of [records] by country code, most played first, and a count of why the
    others were left out. Of two duplicates the one already published ([previous]) stays, so
    listeners' favorites do not move between them from day to day.
    """
    dropped, found = defaultdict(int), []
    for r in records:
        uuid, code = str(r.get("stationuuid") or ""), str(r.get("countrycode") or "").upper()
        name = clean_text(r.get("name"))
        resolved = r.get("url_resolved") or r.get("url")
        url = clean_url(resolved)
        path = urlsplit(url).path.lower() if url else ""
        codec = str(r.get("codec") or "")
        if r.get("lastcheckok") != 1:
            reason = "not working"
        elif not re.fullmatch(r"[0-9a-fA-F-]{36}", uuid) or not name:
            reason = "no id or name"
        elif code not in countries:
            reason = "no country"
        elif not url:
            reason = "unusable address"
        elif r.get("ssl_error"):
            reason = "TLS error"
        elif "H.264" in codec or codec == "FLV":
            reason = "video"
        elif not r.get("hls") and path.endswith(STATION_LISTS):
            reason = "station list, not a stream"
        elif SESSION.search(url) and not SESSION.search(str(r.get("url") or "")):
            reason = "address of one listening session"
        elif is_blocked(uuid, url, blocked):
            reason = "blocklist"
        else:
            logo = clean_url(r.get("favicon"))
            found.append({"uuid": uuid, "name": name, "url": url, "country": code,
                          "logo": logo if logo and len(logo) <= 300 else None, "genre": genre_of(r.get("tags")), "extra": bool(r.get("extra")),
                          "rank": (-int(r.get("clickcount") or 0), -int(r.get("votes") or 0), uuid)})
            continue
        dropped[reason] += 1

    seen, by_country = set(), defaultdict(list)
    for s in sorted(found, key=lambda s: (s["uuid"] not in previous, s["rank"])):
        keys = {url_key(s["url"]), (s["country"], re.sub(r"\W+", "", s["name"].lower()) or s["name"])}
        if keys & seen:
            dropped["duplicate"] += 1
            continue
        seen |= keys
        by_country[s["country"]].append(s)
    for stations in by_country.values():
        stations.sort(key=lambda s: s["rank"])
    return dict(by_country), dict(dropped)


def choose(stations, cap, previous):
    """
    [cap] of [stations] (best first). The top half always gets in; then a station published before
    keeps its place while it is within 1.5 times the cap. Play counts move daily, and without this
    stations near the cut would come and go, and listeners' favorites with them.
    Stations from extra_stations.json have no play counts, so they get their places first.
    """
    extra = [s for s in stations if s["extra"]][:cap]
    stations, cap = [s for s in stations if not s["extra"]], cap - len(extra)
    top = stations[: (cap + 1) // 2]
    near = stations[len(top): cap + cap // 2]
    kept = [s for s in near if s["uuid"] in previous]
    new = [s for s in stations[len(top):] if s["uuid"] not in previous]
    return sorted(extra + (top + kept + new)[:cap], key=lambda s: s["rank"])
