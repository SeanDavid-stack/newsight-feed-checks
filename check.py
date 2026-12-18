import argparse
import json
import re
from datetime import datetime
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
URL = "https://sdes.dev/newsight/calendar.json"
CHECKS = {
    "january": ("2027-01-15", "2027-01-21", (
        ("Philly Fed manufacturing", "US", 3, r"(philly|philadelphia).*(manufactur|outlook|mbos)", "08:30"),
        ("Canada raw materials prices", "CA", 2, r"raw materials|rmpi", "08:30"),
    )),
    "march": ("2027-03-13", "2027-03-19", (
        ("Eurozone labour costs", "EU", 2, r"labou?r costs?|labou?r cost index", None),
    )),
}


def et_day(dt):
    return dt.astimezone(ET).date().isoformat()


def inspect(feed, check, now):
    _, release, expected = CHECKS[check]
    generated = datetime.fromisoformat(feed["generated"])
    expiry = datetime.fromisoformat(feed["freshUntil"])
    if not generated <= now < expiry or et_day(generated) != et_day(now):
        raise ValueError("Today's feed refresh is missing or stale")
    if feed["reviewedThrough"] < release:
        raise ValueError(f"Feed horizon ends before {release}")
    problems = []
    for name, region, stars, pattern, time in expected:
        matches = []
        for row in feed["events"]:
            if row.get("region") != region or not re.search(
                pattern, f'{row.get("title", "")} {row.get("label", "")}', re.I
            ):
                continue
            stamp = datetime.fromtimestamp(row["t"] / 1000, ET)
            if et_day(stamp) == release:
                matches.append((row, stamp))
        if not any(row["imp"] == stars and (time is None or stamp.strftime("%H:%M") == time)
                   for row, stamp in matches):
            problems.append(f"{name} on {release}: " +
                            ("missing" if not matches else "unexpected time or importance"))
    return problems


def fixture_test(check, test_alert=False):
    due, release, expected = CHECKS[check]
    now = datetime.fromisoformat(due + "T06:00:00").replace(tzinfo=ET)
    rows = [
        {"region": region, "imp": stars, "title": title,
         "t": datetime.fromisoformat(release + "T" + (time or "06:00"))
         .replace(tzinfo=ET).timestamp() * 1000}
        for title, region, stars, _, time in expected
    ]
    feed = dict(generated=now.isoformat(), freshUntil=now.replace(hour=12).isoformat(),
                reviewedThrough=release, events=rows)
    if inspect(feed, check, now):
        raise ValueError("Complete fixture failed")
    for row in rows:
        feed["events"] = [other for other in rows if other is not row]
        if len(inspect(feed, check, now)) != 1:
            raise ValueError("Missing event fixture did not trigger a failure")
    if test_alert:
        raise SystemExit("TEST ALERT (simulated): " + inspect(feed, check, now)[0])
    print(f"{check}: complete and missing release fixtures passed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--test-alert", action="store_true")
    args = parser.parse_args()
    if args.test_alert:
        fixture_test("january", test_alert=True)
    now = datetime.now(ET)
    due = [check for check, (day, _, _) in CHECKS.items() if day == et_day(now)]
    if args.test:
        for check in CHECKS:
            fixture_test(check)
    elif not due:
        print("No release check due today")
        return

    request = Request(URL, headers={"Cache-Control": "no-cache", "User-Agent": "NewsSightFeedCheck/1"})
    with urlopen(request, timeout=30) as response:
        feed = json.load(response)
    if args.test:
        if not isinstance(feed["events"], list):
            raise ValueError("Invalid live event list")
        print(f"Live feed reachable, coverage through {feed['reviewedThrough']}")
        return
    problems = [item for check in due for item in inspect(feed, check, now)]
    if problems:
        raise SystemExit("\n".join(problems))
    print("All due entries verified in the live feed")


if __name__ == "__main__":
    main()
