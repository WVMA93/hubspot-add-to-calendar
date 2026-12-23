"""Run with: python3 -m unittest discover tests"""

import contextlib
import io
import json
import sys
import unittest
from email import message_from_bytes
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import make_ics  # noqa: E402

BASE = ["--domain", "example.com", "--name", "demo", "--title", "Demo"]


def build(*extra, base=BASE):
    args = make_ics.parse_args([*base, *extra])
    with contextlib.redirect_stdout(io.StringIO()):
        return make_ics.build_ics(args, make_ics.clean_name(args.name))


def unfolded(ics):
    return ics.replace(b"\r\n ", b"").decode("utf-8").split("\r\n")


class Dates(unittest.TestCase):
    def test_winter_and_summer_time(self):
        winter = unfolded(build("--start", "2027-02-18 14:00", "--timezone", "Europe/Brussels"))
        summer = unfolded(build("--start", "2027-07-01 14:00", "--timezone", "Europe/Brussels"))
        self.assertIn("DTSTART:20270218T130000Z", winter)
        self.assertIn("DTEND:20270218T140000Z", winter)
        self.assertIn("DTSTART:20270701T120000Z", summer)

    def test_time_zone_west_of_utc_can_cross_midnight(self):
        lines = unfolded(build("--start", "2027-02-18 20:00", "--timezone", "America/New_York"))
        self.assertIn("DTSTART:20270219T010000Z", lines)

    def test_all_day_end_is_exclusive(self):
        one = unfolded(build("--all-day", "--start", "2027-10-31"))
        three = unfolded(build("--all-day", "--start", "2027-10-30", "--end", "2027-11-01"))
        self.assertIn("DTEND;VALUE=DATE:20271101", one)
        self.assertIn("DTEND;VALUE=DATE:20271102", three)

    def test_bad_times_are_refused(self):
        zone = ["--timezone", "Europe/Brussels"]
        for extra in (
            ["--start", "2027-03-28 02:30", *zone],
            ["--start", "2027-02-18 14:00", "--end", "2027-02-18 14:00", *zone],
            ["--start", "2027-02-18 14:00"],
            ["--start", "2027-02-18 14:00", "--timezone", "Nowhere/City"],
            ["--all-day", "--start", "2027-02-18", "--end", "2027-02-17"],
        ):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                build(*extra)


class Format(unittest.TestCase):
    def test_folding_keeps_escapes_and_characters_whole(self):
        text = "Première ligne; déjà vu, très long\n" * 12
        ics = build("--all-day", "--start", "2027-02-18", "--description", text)
        physical = ics.split(b"\r\n")

        self.assertLessEqual(max(map(len, physical)), 75)
        self.assertNotIn(b"\n", ics.replace(b"\r\n", b""))
        for line in physical:
            line.decode("utf-8")
            self.assertEqual((len(line) - len(line.rstrip(b"\\"))) % 2, 0)

        expected = "DESCRIPTION:" + make_ics.escape_text(text)
        self.assertIn(expected, unfolded(ics))

    def test_uid_depends_on_name_and_domain(self):
        def uid(name, domain):
            base = ["--domain", domain, "--name", name, "--title", "x"]
            return next(l for l in unfolded(build("--all-day", "--start", "2027-01-01", base=base)) if l.startswith("UID:"))

        self.assertEqual(uid("demo", "example.com"), uid("demo", "example.com"))
        self.assertNotEqual(uid("demo", "example.com"), uid("demo", "example.org"))
        self.assertNotEqual(uid("demo-1", "example.com"), uid("demo-2", "example.com"))

    def test_names_that_would_collide_are_refused(self):
        for name in ("東京", "a" * 101, "../"):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                make_ics.clean_name(name)
        self.assertEqual(make_ics.clean_name("../Été 2027"), "ete-2027")


class Upload(unittest.TestCase):
    def run_upload(self, portal_id, replies):
        requests = []

        def fake_urlopen(request, timeout):
            requests.append(request)
            return io.BytesIO(json.dumps(replies[len(requests) - 1]).encode())

        output = io.StringIO()
        with mock.patch.dict("os.environ", {"HUBSPOT_ACCESS_TOKEN": "test-token"}), \
                mock.patch("urllib.request.urlopen", fake_urlopen), \
                contextlib.redirect_stdout(output):
            try:
                make_ics.upload(b"BEGIN:VCALENDAR\r\n", "demo.ics", "/add-to-calendar", portal_id)
            except SystemExit as stop:
                output.write(str(stop))
        return requests, output.getvalue()

    def test_wrong_account_stops_before_the_upload(self):
        requests, output = self.run_upload("111", [{"portalId": 222}])
        self.assertEqual(len(requests), 1)
        self.assertIn("Nothing was uploaded", output)

    def test_upload_sends_the_documented_fields_and_hides_the_token(self):
        requests, output = self.run_upload("111", [{"portalId": 111}, {"path": "/add-to-calendar/demo.ics", "url": "u"}])
        header = f"Content-Type: {requests[1].get_header('Content-type')}\r\n\r\n".encode()
        parts = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True)
                 for p in message_from_bytes(header + requests[1].data).get_payload()}

        self.assertEqual(json.loads(parts["options"]), {"access": "PUBLIC_NOT_INDEXABLE"})
        self.assertEqual(parts["folderPath"], b"/add-to-calendar")
        self.assertEqual(parts["fileName"], b"demo.ics")
        self.assertIn("file", parts)
        self.assertNotIn("test-token", output)

    def test_apply_needs_a_portal_id(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            make_ics.parse_args([*BASE, "--start", "2027-01-01", "--all-day", "--apply"])

    def test_timeout_ends_with_a_message(self):
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")), \
                self.assertRaises(SystemExit) as stop:
            make_ics.call_hubspot(object(), "Upload")
        self.assertIn("Upload failed", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
