import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build  # noqa: E402
import probe  # noqa: E402
import stations as st  # noqa: E402

NAMES = {"MA": "Morocco", "FR": "France", "ZA": "South Africa"}
CONFIG = {"strikes_to_remove": 3, "country_cap": 4, "world_cap": 2}


def uid(n):
    return f"00000000-0000-0000-0000-{n:012d}"


def record(n, **kw):
    return {"stationuuid": uid(n), "name": f"Station {n}", "url": f"http://s{n}.example.com/live",
            "url_resolved": f"http://s{n}.example.com/live", "countrycode": "MA", "lastcheckok": 1, "ssl_error": 0,
            "hls": 0, "codec": "MP3", "clickcount": 1000 - n, "votes": 0, "tags": "", "favicon": ""} | kw


def ids(stations):
    return [int(s["uuid"][-12:]) for s in stations]


class Cleaning(unittest.TestCase):
    def test_text_cannot_break_out_of_its_line(self):
        self.assertEqual(st.clean_text('A\r\n#EXTINF "x"\u202e\u200b\tB'), "A #EXTINF 'x' B")

    def test_arabic_and_accents_stay(self):
        self.assertEqual(st.clean_text("إذاعة القرآن – Médi 1"), "إذاعة القرآن – Médi 1")

    def test_only_public_web_addresses(self):
        for bad in ("", None, "ftp://a.com/x", "http://localhost/x", "http://127.0.0.1/", "http://192.168.1.1/a",
                    "http://169.254.169.254/latest", "http://user:pw@a.com/", "http://a.com:https:/x", "http://a b.com/",
                    "http://a.com/\nhttp://b.com", "http://[::1]/", "http://2130706433/", "javascript:alert(1)"):
            self.assertIsNone(st.clean_url(bad), bad)
        self.assertEqual(st.clean_url("http://8.8.8.8:8000/;stream.mp3?a=b%20c#x"), "http://8.8.8.8:8000/;stream.mp3?a=b%20c")

    def test_pipe_is_escaped(self):
        self.assertEqual(st.clean_url("http://a.com/x|User-Agent=y"), "http://a.com/x%7CUser-Agent=y")

    def test_genre(self):
        self.assertEqual(st.genre_of("Hip Hop,french"), "Hip-Hop & R&B")
        self.assertEqual(st.genre_of("popular,unknown"), "")


class Preparing(unittest.TestCase):
    def test_reasons(self):
        rows = [record(1), record(2, lastcheckok=0), record(3, countrycode=""), record(4, name="\t"), record(5, codec="AAC,H.264"),
                record(6, url_resolved="http://x.com/a.pls"), record(7, ssl_error=1),
                record(8, url_resolved="http://x.com/a?session-id=1"), record(9, url_resolved="http://a.blocked.com/s")]
        kept, dropped = st.prepare(rows, NAMES, {"blocked.com"})
        self.assertEqual(ids(kept["MA"]), [1])
        self.assertEqual(sum(dropped.values()), 8)

    def test_hls_named_m3u_is_kept(self):
        kept, _ = st.prepare([record(1, hls=1, url_resolved="http://x.com/a.m3u")], NAMES)
        self.assertEqual(len(kept["MA"]), 1)

    def test_duplicate_prefers_the_published_one(self):
        rows = [record(1), record(2, url_resolved="https://s1.example.com/live/")]
        self.assertEqual(ids(st.prepare(rows, NAMES)[0]["MA"]), [1])
        self.assertEqual(ids(st.prepare(rows, NAMES, previous={uid(2)})[0]["MA"]), [2])

    def test_same_name_in_two_countries_is_two_stations(self):
        kept, _ = st.prepare([record(1, name="NRJ"), record(2, name="NRJ", countrycode="FR")], NAMES)
        self.assertEqual(set(kept), {"MA", "FR"})


class Extras(unittest.TestCase):
    GOOD = {"id": uid(99), "name": "Extra", "country": "MA", "url": "https://x.example.com/a.m3u8"}

    def test_has_a_place_in_a_full_list(self):
        rows = [record(n) for n in range(1, 11)] + st.extra_records([self.GOOD], NAMES)
        found = st.prepare(rows, NAMES)[0]["MA"]
        self.assertEqual(ids(st.choose(found, 4, set())), [1, 2, 3, 99])

    def test_three_failed_days_remove_it_too(self):
        by_country = st.prepare([record(1)] + st.extra_records([self.GOOD], NAMES), NAMES)[0]
        state = {uid(99): {"strikes": 3, "day": "-", "lists": "cw"}}
        self.assertEqual(ids(build.select(by_country, state, CONFIG)[0]["MA"]), [1])

    def test_a_mistake_stops(self):
        for bad in ({"id": "x"}, {"name": ""}, {"country": "ma"}, {"url": "http://localhost/"}):
            with self.assertRaises(SystemExit):
                st.extra_records([self.GOOD | bad], NAMES)
        with self.assertRaises(SystemExit):
            st.extra_records([self.GOOD, self.GOOD], NAMES)

    def test_the_real_file_is_right(self):
        root = Path(__file__).resolve().parent.parent
        names = json.loads((root / "data/countries.json").read_text("utf8"))
        st.extra_records(json.loads((root / "extra_stations.json").read_text("utf8")), names)


class Choosing(unittest.TestCase):
    def setUp(self):
        self.all = st.prepare([record(n) for n in range(1, 11)], NAMES)[0]["MA"]

    def test_first_time_takes_the_best(self):
        self.assertEqual(ids(st.choose(self.all, 4, set())), [1, 2, 3, 4])

    def test_published_station_just_past_the_cut_stays(self):
        self.assertEqual(ids(st.choose(self.all, 4, {uid(6)})), [1, 2, 3, 6])

    def test_far_past_the_cut_goes(self):
        self.assertEqual(ids(st.choose(self.all, 4, {uid(9)})), [1, 2, 3, 4])


class Strikes(unittest.TestCase):
    def test_three_days_to_go_one_success_to_return(self):
        by_country = {"MA": st.prepare([record(n) for n in range(1, 4)], NAMES)[0]["MA"]}
        state = {}
        for day in ("d1", "d1", "d2"):  # twice on one day counts once
            build.update_strikes(state, {uid(1): probe.DEAD}, day)
        self.assertEqual(ids(build.select(by_country, state, CONFIG)[0]["MA"]), [1, 2, 3])
        build.update_strikes(state, {uid(1): probe.UNKNOWN}, "d3")
        self.assertEqual(state[uid(1)]["strikes"], 2)
        build.update_strikes(state, {uid(1): probe.DEAD}, "d4")
        self.assertEqual(ids(build.select(by_country, state, CONFIG)[0]["MA"]), [2, 3])
        build.update_strikes(state, {uid(1): probe.OK}, "d5")
        self.assertEqual(ids(build.select(by_country, state, CONFIG)[0]["MA"]), [1, 2, 3])

    def test_verdicts(self):
        self.assertEqual(probe.judge(404, "", b""), probe.DEAD)
        for code in (0, 401, 403, 451, 500, 503):
            self.assertEqual(probe.judge(code, "", b""), probe.UNKNOWN)
        self.assertEqual(probe.judge(200, "audio/mpeg", b"\xff" * 5000), probe.OK)
        self.assertEqual(probe.judge(200, "audio/mpeg", b""), probe.UNKNOWN)
        self.assertEqual(probe.judge(200, "text/html", b"<html>" + b"x" * 9000), probe.DEAD)
        self.assertEqual(probe.judge(200, "", b"#EXTM3U\n#EXT-X-VERSION:3\n"), probe.OK)
        self.assertEqual(probe.judge(200, "", b"#EXTM3U\n#EXTINF:-1,x\nhttp://a"), probe.DEAD)


class Lanes(unittest.TestCase):
    def test_every_station_once_and_few_visits_per_host(self):
        stations = [{"uuid": str(n), "url": f"http://{'big' if n < 30 else n}.example.com/{n}"} for n in range(40)]
        split = probe.lanes(stations, 4)
        self.assertEqual(sorted(s["uuid"] for lane in split for s in lane), sorted(s["uuid"] for s in stations))
        self.assertEqual(sum("big" in lane[0]["url"] for lane in split), 4)
        self.assertEqual(len(split[0]), 8)


class Output(unittest.TestCase):
    def files(self):
        rows = [record(1, countrycode="ZA"), record(2, tags="jazz"), record(3, countrycode="FR"), record(4)]
        by_country, _ = st.prepare(rows, NAMES)
        return build.build_files(*build.select(by_country, {}, CONFIG), by_country, NAMES, "https://x.github.io/r", "2026-01-01", True)

    def test_world_is_grouped_by_country(self):
        files, totals = self.files()
        groups = [line.split('group-title="')[1].split('"')[0] for line in files["world.m3u"].splitlines() if line.startswith("#EXTINF")]
        self.assertEqual(groups, ["France", "Morocco", "Morocco", "South Africa"])
        self.assertEqual(totals, {"countries": 3, "stations": 4, "world_stations": 4})
        self.assertIn("countries/ma.m3u", files)

    def test_line(self):
        self.assertIn(f'#EXTINF:-1 tvg-id="rb-{uid(2)}" tvg-country="MA" tvg-genre="Jazz & Blues" group-title="Morocco" '
                      'radio="true",Station 2\nhttp://s2.example.com/live\n', self.files()[0]["world.m3u"])

    def test_malformed_stops(self):
        with self.assertRaises(SystemExit):
            build.check("#EXTM3U\n#EXTINF:-1 tvg-id=x,A\nnot an address\n", 1)

    def test_guard(self):
        build.guard({"stations": 90}, {"date": "x", "stations": 100}, 0.85)
        with self.assertRaises(SystemExit):
            build.guard({"stations": 80}, {"stations": 100}, 0.85)


if __name__ == "__main__":
    unittest.main()
