#!/usr/bin/env python3
"""
Builds the .ics file behind the "Apple / Outlook" button of the add-to-calendar email module.

By default it only writes the file to ./ics and prints it. Nothing leaves your computer.
With --apply it also uploads the file to your HubSpot File Manager, after checking that the
token belongs to the account you name with --portal-id.

The event UID comes from --domain and --name. When an event changes, keep the same --name and
raise --sequence. Emails that were already sent keep linking to the file they were sent with.

Example:
  python3 make_ics.py \\
    --domain example.com --name product-webinar-2027-02-18 \\
    --title "Product webinar" --timezone Europe/Brussels \\
    --start "2027-02-18 14:00" --end "2027-02-18 15:00" \\
    --location "Online" --description "A 45-minute tour of the new release."
"""

import argparse
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

HERE = Path(__file__).resolve().parent
API = "https://api.hubapi.com"
ACCOUNT_URL = f"{API}/account-info/2026-09/details"
UPLOAD_URL = f"{API}/files/2026-09/files"
DEFAULT_FOLDER = "/add-to-calendar"
MAX_NAME_LENGTH = 100
MODULE_DESCRIPTION_CAP = 300


def clean_name(text):
    """Turns --name into a safe file name. Stops when two names could end up the same."""

    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")

    if not slug:
        sys.exit("--name needs at least one letter from a to z or one digit.")
    if len(slug) > MAX_NAME_LENGTH:
        sys.exit(f"--name is too long. Use at most {MAX_NAME_LENGTH} characters.")
    return slug


def load_zone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        sys.exit(f"Unknown time zone '{name}'. Use an IANA name such as Europe/Brussels. "
                 "On Windows, run 'pip install tzdata' first.")


def parse_day(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        sys.exit(f"Could not read '{value}'. Expected YYYY-MM-DD.")


def parse_moment(value, zone):
    """Reads a local time and returns it in UTC."""

    try:
        naive = datetime.strptime(value, "%Y-%m-%d %H:%M")
    except ValueError:
        sys.exit(f"Could not read '{value}'. Expected YYYY-MM-DD HH:MM.")

    first = naive.replace(tzinfo=zone).astimezone(timezone.utc)
    second = naive.replace(tzinfo=zone, fold=1).astimezone(timezone.utc)

    # A time inside the spring-forward gap changes on a round trip.

    if first.astimezone(zone).replace(tzinfo=None) != naive:
        sys.exit(f"'{value}' doesn't exist in {zone.key} because of the daylight-saving change.")

    if first != second:
        print(f"Warning: '{value}' happens twice in {zone.key} because of the daylight-saving change. "
              "Using the first one.")
    return first


def escape_text(value):
    """Escapes a TEXT value per RFC 5545: backslash, semicolon, comma and line breaks."""

    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return value.replace("\n", "\\n")


def fold(line):
    """Folds a line at 75 octets, without splitting a UTF-8 character or an escape such as \\n."""

    out, current = [], b""
    for token in re.findall(r"\\.|.", line, flags=re.DOTALL):
        encoded = token.encode("utf-8")
        limit = 75 if not out else 74
        if len(current) + len(encoded) > limit:
            out.append(current)
            current = b""
        current += encoded
    out.append(current)
    return b"\r\n ".join(out)


def utc_stamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def event_dates(args):
    """Returns the DTSTART and DTEND lines."""

    if args.all_day:
        first_day = parse_day(args.start)
        last_day = parse_day(args.end) if args.end else first_day
        if last_day < first_day:
            sys.exit("End is before start.")

        # All-day DTEND is exclusive, so it is the day after the last day.

        return [
            f"DTSTART;VALUE=DATE:{first_day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{last_day + timedelta(days=1):%Y%m%d}",
        ]

    if not args.timezone:
        sys.exit("Timed events need --timezone, such as Europe/Brussels.")

    zone = load_zone(args.timezone)
    start = parse_moment(args.start, zone)
    end = parse_moment(args.end, zone) if args.end else start + timedelta(hours=1)
    if end <= start:
        sys.exit("End must be after start.")
    return [f"DTSTART:{utc_stamp(start)}", f"DTEND:{utc_stamp(end)}"]


def build_ics(args, name):
    domain = args.domain.strip().lower()
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain):
        sys.exit("--domain should look like example.com.")
    if args.sequence < 0:
        sys.exit("--sequence can't be negative.")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//hubspot-add-to-calendar//make_ics//EN",
        "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT",
        f"UID:{uuid.uuid5(uuid.NAMESPACE_DNS, f'{name}.{domain}')}@{domain}",
        f"DTSTAMP:{utc_stamp(datetime.now(timezone.utc))}",
        f"SEQUENCE:{args.sequence}",
        "STATUS:CONFIRMED",
        "TRANSP:OPAQUE",
        *event_dates(args),
        f"SUMMARY:{escape_text(args.title)}",
    ]
    if args.location:
        lines.append(f"LOCATION:{escape_text(args.location)}")
    if args.description:
        lines.append(f"DESCRIPTION:{escape_text(args.description)}")
    lines += ["END:VEVENT", "END:VCALENDAR"]

    return b"\r\n".join(fold(line) for line in lines) + b"\r\n"


def read_token():
    """Reads HUBSPOT_ACCESS_TOKEN from the environment or from .env. Never prints it."""

    token = os.environ.get("HUBSPOT_ACCESS_TOKEN", "").strip()
    if token:
        return token

    env_file = HERE / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, _, value = line.strip().partition("=")
            if key.replace("export ", "").strip() == "HUBSPOT_ACCESS_TOKEN":
                token = value.strip().strip("\"'")
    if not token:
        sys.exit("No HUBSPOT_ACCESS_TOKEN found. Set it in your environment or in .env.")
    return token


def call_hubspot(request, action):
    """Sends a request and returns the JSON reply. Retries once on HTTP 429."""

    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt == 1:
                try:
                    wait = min(max(int(error.headers.get("Retry-After", "10")), 0), 60)
                except ValueError:
                    wait = 10
                print(f"Rate limited. Retrying in {wait} seconds.")
                time.sleep(wait)
                continue
            sys.exit(f"{action} failed: HTTP {error.code} {error.read().decode(errors='replace')}")
        except (OSError, ValueError) as error:
            sys.exit(f"{action} failed: {error}")


def check_portal(token, expected):
    request = urllib.request.Request(ACCOUNT_URL, headers={"Authorization": f"Bearer {token}"})
    actual = str(call_hubspot(request, "Account check").get("portalId", ""))
    if actual != expected:
        sys.exit(f"The token belongs to account {actual or 'unknown'}, not {expected}. Nothing was uploaded.")
    print(f"Account check passed: {actual}")


def multipart_body(content, file_name, folder, boundary):
    fields = {
        "options": json.dumps({"access": "PUBLIC_NOT_INDEXABLE"}),
        "folderPath": folder,
        "fileName": file_name,
    }

    body = b""
    for name, value in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
             "Content-Type: text/calendar\r\n\r\n").encode()
    return body + content + f"\r\n--{boundary}--\r\n".encode()


def upload(content, file_name, folder, portal_id):
    token = read_token()
    check_portal(token, portal_id)

    boundary = uuid.uuid4().hex
    request = urllib.request.Request(
        UPLOAD_URL,
        data=multipart_body(content, file_name, folder, boundary),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    result = call_hubspot(request, "Upload")
    stored_name = Path(result.get("path") or "").name

    print(f"Uploaded: {result.get('path')}")
    print(f"URL:      {result.get('url')}")
    if stored_name != file_name:
        print(f"Warning: HubSpot stored the file as '{stored_name}', not '{file_name}'.")
    print("Pick this file in the module's .ics field.")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Build an .ics file and, with --apply, upload it to HubSpot.")
    parser.add_argument("--domain", required=True, help="Your own domain, such as example.com. Keeps the event UID unique to you.")
    parser.add_argument("--name", required=True, help="File name without .ics, such as product-webinar-2027-02-18. Use a new name for each event.")
    parser.add_argument("--title", required=True)
    parser.add_argument("--start", required=True, help="'YYYY-MM-DD HH:MM', or 'YYYY-MM-DD' with --all-day")
    parser.add_argument("--end", help="Same format as --start. Defaults to one hour later, or the same day with --all-day. Multi-day events end on their last day.")
    parser.add_argument("--timezone", help="IANA time zone of --start and --end, such as Europe/Brussels. Not needed with --all-day.")
    parser.add_argument("--all-day", action="store_true")
    parser.add_argument("--location", default="")
    parser.add_argument("--description", default="", help="Plain text. Use \\n for a new line.")
    parser.add_argument("--sequence", type=int, default=0, help="Raise by one each time you rebuild a changed event.")
    parser.add_argument("--out", default=str(HERE / "ics"), help="Local folder for the file. Default: ./ics")
    parser.add_argument("--apply", action="store_true", help="Also upload the file to HubSpot File Manager.")
    parser.add_argument("--portal-id", help="HubSpot account ID to upload to. Required with --apply.")
    parser.add_argument("--folder", default=DEFAULT_FOLDER, help=f"File Manager folder. Default: {DEFAULT_FOLDER}")
    args = parser.parse_args(argv)

    if args.apply and not re.fullmatch(r"\d+", args.portal_id or ""):
        parser.error("--apply needs --portal-id with your HubSpot account ID.")
    return args


def main():
    args = parse_args()
    args.description = args.description.replace("\\n", "\n").strip()

    if len(args.description) > MODULE_DESCRIPTION_CAP:
        print(f"Warning: the description has {len(args.description)} characters. "
              f"The module cuts its links at {MODULE_DESCRIPTION_CAP}, so the two will differ.")

    name = clean_name(args.name)
    file_name = f"{name}.ics"
    content = build_ics(args, name)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / file_name).write_bytes(content)
    print(f"Wrote {out_dir / file_name}\n")
    print(content.decode("utf-8"))

    if args.apply:
        upload(content, file_name, args.folder, args.portal_id)
    else:
        print("Dry run. Nothing was uploaded.")


if __name__ == "__main__":
    main()
