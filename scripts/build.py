"""
Builds the radio playlists into dist/ from Radio Browser and extra_stations.json. Standard library only.

    python scripts/build.py                 the full daily build
    python scripts/build.py --skip-probe    without testing streams (quick, for development)

Any problem with the source or the result stops the build with an error before dist/ is touched,
so the playlists already online stay as they are.
"""
import argparse
import json
import os
import random
import shutil
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import probe as prober  # noqa: E402
import stations as st  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
API_QUERY = "/json/stations?hidebroken=true&limit=500000"
KNOWN_SERVERS = ["de1.api.radio-browser.info", "de2.api.radio-browser.info", "fi1.api.radio-browser.info",
                 "at1.api.radio-browser.info"]


def get_json(url, timeout):
    request = urllib.request.Request(url, headers={"User-Agent": prober.USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def download(minimum):
    """Every working station, from the first Radio Browser server that sends a believable list."""
    try:
        listed = {s["name"] for s in get_json("https://all.api.radio-browser.info/json/servers", 20)}
        listed = sorted(n for n in listed if n.endswith(".api.radio-browser.info"))
    except Exception as e:
        print(f"server list unavailable ({e}); using the known servers")
        listed = []
    random.shuffle(listed)
    for server in dict.fromkeys(listed + KNOWN_SERVERS):
        try:
            records = get_json(f"https://{server}{API_QUERY}", 180)
            if isinstance(records, list) and len(records) >= minimum:
                print(f"{len(records)} stations from {server}")
                return records
            print(f"{server}: only {len(records)} stations, trying another server")
        except Exception as e:
            print(f"{server}: {e}")
    raise SystemExit("No Radio Browser server sent a usable list; nothing was changed.")


# State: one line per station, "uuid strikes last-strike-day lists". lists holds "c" when the station
# is in its country's file and "w" when it is in the worldwide one.

def read_state(path):
    state = {}
    if path.exists():
        for line in path.read_text("utf8").splitlines():
            if line and not line.startswith("#"):
                uuid, strikes, day, lists = line.split("\t")
                state[uuid] = {"strikes": int(strikes), "day": day, "lists": lists}
    return state


def write_state(path, state):
    rows = [f"{u}\t{s['strikes']}\t{s['day']}\t{s['lists']}" for u, s in sorted(state.items())]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# station id, failed days in a row, last failed day, lists it is in\n" + "\n".join(rows) + "\n",
                    "utf8", newline="\n")


def update_strikes(state, results, today):
    """A failure counts once a day; a station that plays starts afresh; UNKNOWN changes nothing."""
    for uuid, result in results.items():
        s = state.setdefault(uuid, {"strikes": 0, "day": "-", "lists": "-"})
        if result == prober.OK:
            s["strikes"], s["day"] = 0, "-"
        elif result == prober.DEAD and s["day"] != today:
            s["strikes"], s["day"] = s["strikes"] + 1, today


def select(by_country, state, config):
    """The country lists and the worldwide list (by country), without the stations struck out."""
    limit = config["strikes_to_remove"]
    out = {u for u, s in state.items() if s["strikes"] >= limit}
    in_country = {u for u, s in state.items() if "c" in s["lists"]}
    in_world = {u for u, s in state.items() if "w" in s["lists"]}
    countries, world = {}, {}
    for code, stations in by_country.items():
        alive = [s for s in stations if s["uuid"] not in out]
        if alive:
            countries[code] = st.choose(alive, config["country_cap"], in_country)
            world[code] = st.choose(countries[code], config["world_cap"], in_world)
    return countries, world


def playlist(stations, names, logos=True):
    lines = ["#EXTM3U"]
    for s in stations:
        attrs = [("tvg-id", f"rb-{s['uuid']}"), ("tvg-logo", s["logo"] if logos else None),
                 ("tvg-country", s["country"]), ("tvg-genre", s["genre"]),
                 ("group-title", names[s["country"]]), ("radio", "true")]
        lines.append("#EXTINF:-1 " + " ".join(f'{k}="{v}"' for k, v in attrs if v) + f",{s['name']}")
        lines.append(s["url"])
    return "\n".join(lines) + "\n"


def check(text, expected):
    """Only a header and #EXTINF/address pairs, as many as meant: strangers write the source."""
    lines = text.splitlines()
    details, addresses = lines[1::2], lines[2::2]
    if (lines[0] != "#EXTM3U" or len(lines) != 1 + 2 * expected
            or not all(x.startswith("#EXTINF:-1 tvg-id=") for x in details)
            or not all(x.startswith(("http://", "https://")) for x in addresses)):
        raise SystemExit("A playlist came out malformed; nothing was changed.")


def flag(code):
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in code)


def build_files(countries, world, by_country, names, base_url, today, logos):
    order = sorted(countries, key=lambda c: names[c])
    files, entries = {}, []

    def add(path, stations):
        files[path] = playlist(stations, names, logos)
        check(files[path], len(stations))
        return {"stations": len(stations), "path": path, "url": f"{base_url}/{path}"}

    everywhere = [s for c in order for s in world[c]]
    entries.append({"type": "world", "id": "world", "name": "World", **add("world.m3u", everywhere)})
    for c in order:
        entries.append({"type": "country", "id": c.lower(), "name": names[c], "flag": flag(c),
                        "stations_available": len(by_country[c]), **add(f"countries/{c.lower()}.m3u", countries[c])})
    index = {"generated": today, "source": "Radio Browser (https://www.radio-browser.info)",
             "note": "Addresses point to third-party stations, which own their names, logos and audio.",
             "totals": {"countries": len(countries), "stations": sum(map(len, countries.values())),
                        "world_stations": len(everywhere)},
             "playlists": entries}
    files["index.json"] = json.dumps(index, ensure_ascii=False, indent=1) + "\n"
    return files, index["totals"]


def guard(totals, before, ratio):
    for key, value in totals.items():
        if key in before and value < before[key] * ratio:
            raise SystemExit(f"{key} fell from {before[key]} to {value}; nothing was changed. "
                             "If that is right, run again with --allow-shrink.")


def base_url():
    if os.environ.get("BASE_URL"):
        return os.environ["BASE_URL"].rstrip("/")
    owner, _, repo = os.environ.get("GITHUB_REPOSITORY", "OWNER/REPO").partition("/")
    return f"https://{owner.lower()}.github.io/{repo}"


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--skip-probe", action="store_true", help="do not test streams")
    args.add_argument("--allow-shrink", action="store_true", help="accept a much smaller result")
    args.add_argument("--source", type=Path, help="a saved station list, instead of downloading")
    args = args.parse_args()

    config = json.loads((ROOT / "config.json").read_text("utf8"))
    names = json.loads((ROOT / "data/countries.json").read_text("utf8"))
    blocked = st.read_blocklist((ROOT / "blocklist.txt").read_text("utf8"))
    extras = st.extra_records(json.loads((ROOT / "extra_stations.json").read_text("utf8")), names)
    state_file, summary_file = ROOT / "state/stations.tsv", ROOT / "state/summary.json"
    state = read_state(state_file)
    before = json.loads(summary_file.read_text("utf8")) if summary_file.exists() else {}
    today = datetime.now(timezone.utc).date().isoformat()

    records = json.loads(args.source.read_text("utf8")) if args.source else download(config["min_source_stations"])
    published = {u for u, s in state.items() if s["lists"] != "-"}
    by_country, dropped = st.prepare(records + extras, names, blocked, published)
    print("left out:", dropped)
    known = {s["uuid"]: s for stations in by_country.values() for s in stations}
    state = {u: s for u, s in state.items() if u in known}

    countries, world = select(by_country, state, config)
    if not args.skip_probe:
        wanted = {s["uuid"] for stations in countries.values() for s in stations}
        wanted |= {u for u, s in state.items() if s["strikes"]}  # one that was struck out can come back
        results = prober.probe_all([known[u] for u in sorted(wanted)], config["probe_workers"], config["probe_per_host"])
        tally = Counter(results.values())
        print("probed:", dict(tally))
        if tally[prober.OK] < len(results) / 2:
            print("Fewer than half played: taken for a fault of this network, and not held against any station.")
        else:
            update_strikes(state, results, today)
            countries, world = select(by_country, state, config)

    files, totals = build_files(countries, world, by_country, names, base_url(), today, config["logos"])
    if not args.allow_shrink:
        guard(totals, before, config["min_keep_ratio"])

    dist = ROOT / "dist"
    shutil.rmtree(dist, ignore_errors=True)
    for path, text in files.items():
        (dist / path).parent.mkdir(parents=True, exist_ok=True)
        (dist / path).write_text(text, "utf8", newline="\n")

    in_country = {s["uuid"] for stations in countries.values() for s in stations}
    in_world = {s["uuid"] for stations in world.values() for s in stations}
    new_state = {}
    for u in in_country | {u for u, s in state.items() if s["strikes"]}:
        old = state.get(u, {"strikes": 0, "day": "-"})
        lists = ("c" if u in in_country else "") + ("w" if u in in_world else "")
        new_state[u] = {"strikes": old["strikes"], "day": old["day"], "lists": lists or "-"}
    write_state(state_file, new_state)
    summary_file.write_text(json.dumps({"date": today, **totals}, indent=1) + "\n", "utf8", newline="\n")
    print("built:", totals)


if __name__ == "__main__":
    main()
