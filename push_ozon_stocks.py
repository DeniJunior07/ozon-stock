import os, sys, json, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

CLIENT_ID = os.environ["OZON_CLIENT_ID"]
API_KEY = os.environ["OZON_API_KEY"]
WAREHOUSE_ID = int(os.environ["OZON_WAREHOUSE_ID"])
YML_URL = os.environ["TILDA_YML_URL"]
DRY_RUN = "--dry-run" in sys.argv
FORCE = "--force" in sys.argv

MSK = timezone(timedelta(hours=3))

def is_sunday(now):
    return now.weekday() == 6

def is_holiday_pause(now):
    y = now.year
    new_year_start = datetime(y, 12, 31, 12, 0, tzinfo=MSK)
    new_year_end = datetime(y + 1, 1, 4, 9, 0, tzinfo=MSK)
    return new_year_start <= now < new_year_end

def is_night_pause(now):
    return now.hour >= 17 or now.hour < 9

def ozon_post(endpoint, payload):
    req = urllib.request.Request(
        "https://api-seller.ozon.ru" + endpoint,
        data=json.dumps(payload).encode(),
        headers={"Client-Id": CLIENT_ID, "Api-Key": API_KEY,
                 "Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())

def download_yml():
    with urllib.request.urlopen(YML_URL) as r:
        data = r.read()
    with open("tilda.xml", "wb") as f:
        f.write(data)
    return "tilda.xml"

def parse_yml(path):
    stocks = {}
    for offer in ET.parse(path).getroot().iter("offer"):
        oid = (offer.get("id") or "").strip()
        count = offer.findtext("count")
        if oid and count is not None:
            try:
                stocks[oid] = max(0, int(float(count.replace(",", ".").strip())))
            except ValueError:
                continue
    return stocks

def get_ozon_offer_ids():
    known = set()
    last_id = ""
    while True:
        payload = {"filter": {}, "limit": 1000, "last_id": last_id}
        data = ozon_post("/v3/product/list", payload)
        result = data.get("result") or {}
        items = result.get("items") or []
        for it in items:
            known.add(str(it.get("offer_id", "")).strip())
        last_id = result.get("last_id") or ""
        if len(items) < 1000:
            return known

def push(items):
    ok = 0
    problems = []
    for i in range(0, len(items), 100):
        batch = items[i:i + 100]
        resp = ozon_post("/v2/products/stocks", {"stocks": batch})
        for row in resp.get("result") or []:
            if row.get("updated"):
                ok += 1
            else:
                problems.append(str(row.get("offer_id")) + ": " + str(row.get("errors")))
    return ok, problems

def main():
    now = datetime.now(MSK)
    if is_sunday(now) and not FORCE:
        print("Voskresenye: obnovlenie ostatkov propushcheno")
        return
    if is_holiday_pause(now) and not FORCE:
        print("Prazdnichnaya pauza (31.12 12:00 - 04.01 09:00): obnovlenie propushcheno")
        return
    if is_night_pause(now) and not FORCE:
        print("Nochnaya pauza (17:00 - 09:00): obnovlenie propushcheno")
        return

    path = download_yml()
    stocks = parse_yml(path)
    known = get_ozon_offer_ids()
    print("V YML poziciy: " + str(len(stocks)))
    print("Zavedeno na Ozon: " + str(len(known)))

    items = []
    for oid in sorted(known):
        qty = stocks.get(oid, 0)
        items.append({"offer_id": oid, "stock": qty, "warehouse_id": WAREHOUSE_ID})
    zeros = sum(1 for it in items if it["stock"] == 0)
    print("K otpravke: " + str(len(items)) + " (nuley: " + str(zeros) + ")")

    if DRY_RUN:
        print("DRY RUN: nichego ne otpravleno")
        return

    ok, problems = push(items)
    print("Obnovleno na Ozon: " + str(ok))
    if problems:
        summary = os.environ.get("GITHUB_STEP_SUMMARY", "summary.md")
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### Ozon errors\n")
            f.write("\n".join(problems[:50]))
            f.write("\n")
        raise SystemExit("Oshibok: " + str(len(problems)))

main()
