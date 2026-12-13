"""ethnicexport.com — PHP storefront (orders by WhatsApp / bank transfer, no cart), parsed from HTML.

Listing cards (20 per ?page=N, server-side ?price= filter) show the per-piece rate, fabric and "Pcs : N".
The site states that all rates are for the full set (singles cost extra), so pieces = Pcs and the price
is the full-set per-piece rate. Each product page has a spec table whose "Size" row says Unstitched /
Semi Stitched / Full Stitched [sizes]; only Full Stitched items are kept. Most of the "Pakistani suits
singles" category is unstitched, so every in-budget card there needs its product page checked.
"""
import re
from datetime import date, datetime, timedelta

import requests

from common import clean, fetch, in_budget, json_ld, record, soup, to_int

SITE, SITE_NAME = "ethnicexport", "Ethnic Export"
BASE = "https://ethnicexport.com"
# category -> True when every item in it is Pakistani-style (otherwise the title must say so)
CATEGORIES = {"pakistani-suits-singles": True, "readymade-salwar-kameez": False}
PRICE_FILTER = "1000-1999"  # the site's own price buckets; Rs 2000 exactly falls outside (rare)
MAX_AGE_DAYS = 365  # the site shows no stock; older uploads are likely sold out (and listings go back years)
NOT_STITCHED = re.compile(r"un-?stitch|semi[- ]?stitch|dress[- ]material", re.I)
STITCHED_SIZE = re.compile(r"full[- ]?stitch|ready[- ]?made|^\s*(free size|(XS|S|M|L|XL|XXL|XXXL|\d?XL|\d{2})\b)", re.I)
PAKISTANI = re.compile(r"pakis|karachi", re.I)
NOT_SUIT = re.compile(r"kaftan|co-?ord|gown|jump ?suit|lehenga|saree|\bkids?\b|western", re.I)
EMOJI = re.compile("[\u203c\u2049\u2600-\u27bf\ufe0f\U0001f000-\U0001faff]")
SIZE_TOKEN = re.compile(r"\b(XS|S|M|L|XL|XXL|XXXL|[2-5]XL)\b")
SKIP_SPECS = {"Title", "Initial Delivery", "Other Details", "Pcs", "AVG. Price", "Full Price", "Full Price With Gst"}


def _uploaded(card):
    try:
        return datetime.strptime(clean(card.select_one(".catelogprice")), "%d-%b-%Y").date()
    except ValueError:
        return None


def _listing(category, oldest):
    """Yield (url, title, price per piece, pieces) for cards uploaded on/after `oldest`.

    Cards come newest first, so paging stops at the first page whose cards are all older.
    """
    seen = set()
    for n in range(1, 400):
        try:
            html = fetch(f"{BASE}/products/{category}?page={n}&price={PRICE_FILTER}", max_age_hours=24)
        except requests.HTTPError:
            return
        cards = soup(html).select("div.fw_preview_wrapper")
        new = [c for c in cards if c.select_one("a.title_name") and c.select_one("a.title_name")["href"] not in seen]
        if not new:
            return
        fresh = [c for c in new if (_uploaded(c) or oldest) >= oldest]
        if not fresh:
            return
        for c in fresh:
            link = c.select_one("a.title_name")
            seen.add(link["href"])
            cells = [clean(th) for th in c.select("th")]
            price = to_int(cells[0]) if cells else None
            pieces = next((to_int(x) for x in cells if x.lower().startswith("pcs")), None)
            yield BASE + link["href"], clean(link), price, pieces


def _tidy(text):
    """ALL-CAPS or all-lowercase text -> Title Case, leaving codes such as "5MM" or "Z-162" alone."""
    if text != text.upper() and text != text.lower():
        return text
    return " ".join(w.capitalize() if w.isalpha() else w for w in text.split())


def _spec_rows(page):
    """[label, value] rows of the product's detail table (the one that starts with "Upload Date")."""
    start = page.find(string=re.compile(r"^\s*Upload Date\s*$"))
    table = start.find_parent("table") if start else None
    rows = []
    for tr in table.select("tr") if table else []:
        cells = tr.find_all(["td", "th"], recursive=False)
        if len(cells) != 2:
            continue
        text = re.sub(r"(\\+[rn])+", " ", cells[1].get_text(" "))  # literal "\\r\\n" left in the HTML
        text = re.split(r"Check original videos", text, flags=re.I)[0]  # social-media boilerplate
        text = EMOJI.sub("", text)
        rows.append([clean(cells[0]), clean(text)])
    return rows


def _product(url, list_title, category, all_pakistani):
    page = soup(fetch(url))
    rows = _spec_rows(page)
    spec = dict(rows)
    if not rows:
        return None
    title = spec.get("Title") or clean(page.select_one("h1")) or list_title
    size = spec.get("Size", "")
    details = spec.get("Other Details", "")
    if NOT_STITCHED.search(f"{title} {size}") or not STITCHED_SIZE.search(size) or NOT_SUIT.search(title):
        return None
    if not all_pakistani and not PAKISTANI.search(f"{title} {details}"):
        return None
    pieces, price, set_price = to_int(spec.get("Pcs")), to_int(spec.get("AVG. Price")), to_int(spec.get("Full Price"))
    if not (pieces and price and set_price) or abs(price * pieces - set_price) > pieces:
        return None  # set size / price not stated consistently; don't guess
    span = re.search(r"\b(\d{2,5})\s*(?:to|-)\s*(\d{2,5})\b", title, re.I)  # "101 To 104" = 4 designs
    if span and 1 < int(span.group(2)) - int(span.group(1)) + 1 <= 20 \
            and int(span.group(2)) - int(span.group(1)) + 1 != pieces:
        return None  # title's design range disagrees with "Pcs"
    if not in_budget(price, pieces):
        return None
    with_gst = to_int(spec.get("Full Price With Gst"))
    gst_note = ""
    if with_gst and with_gst > set_price and "gst" in spec.get("Note", "").lower():
        gst_note = f"+{round((float(spec['Full Price With Gst'].replace(',', '')) / set_price - 1) * 100)}% GST"
    sizes = re.sub(r"^\s*full[- ]?stitch(ed)?\s*", "", size, flags=re.I).strip(" ,-:")
    sizes = ", ".join(s.strip() for s in sizes.split(",") if s.strip())
    if not sizes and re.search(r"size", details, re.I):  # e.g. "Size Chart Top size chest:- XL. (42) XXL. (44)"
        start = re.search(r"size", details, re.I).start()
        tokens = SIZE_TOKEN.findall(details[start:start + 120])
        sizes = ", ".join(dict.fromkeys(tokens))

    images = []
    for ld in json_ld(page):
        img = ld.get("image")
        if isinstance(img, str) and ld.get("offers"):
            images.append(img)
    images += [a.get("href") for a in page.select('a[data-fancybox="gallery"]')]
    images = [re.sub(r"(?<!:)//+", "/", i.strip()) for i in images if i]

    specs = [[k, v] for k, v in rows if k not in SKIP_SPECS and v]
    specs += [["Pieces in set", str(pieces)],
              ["Per piece price", f"₹{price}" + (f" {gst_note}" if gst_note else "")],
              ["Set price", f"₹{set_price}" + (f" {gst_note}" if gst_note else "")]]
    if pieces == 1:  # site banner: "All rates mentioned are for full set, singles will be charged extra"
        specs.append(["Single piece", "The seller says single pieces may cost a little more than the listed rate — confirm the price on WhatsApp"])
    return record(
        site=SITE, site_name=SITE_NAME, slug=url.rstrip("/").rsplit("/", 1)[-1],
        title=_tidy(title), url=url,
        pieces=pieces, price_per_piece=price, set_price=set_price, gst_note=gst_note,
        brand=_tidy(spec.get("Brand", "")), fabric=_tidy(spec.get("Fabric", "")), sizes=sizes,
        description=details, specs=specs, images=images,
        in_stock=None, stock_reliable=False,  # "Availability" only says singles vs full set
        category=category,
    )


def scrape():
    out, seen = [], set()
    oldest = date.today() - timedelta(days=MAX_AGE_DAYS)
    for category, all_pakistani in CATEGORIES.items():
        for url, title, price, pieces in _listing(category, oldest):
            if url in seen or not in_budget(price, pieces) or NOT_STITCHED.search(url + " " + title):
                continue
            seen.add(url)
            if not all_pakistani and not PAKISTANI.search(url + " " + title):
                continue
            rec = _product(url, title, category, all_pakistani)
            if rec:
                out.append(rec)
    return out
