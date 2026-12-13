"""thelibas.com — WooCommerce Store API listing JSON (no product pages are fetched).

The shop breaks wholesale catalogs into single pieces: each listing is one colour of one design,
with a "NO. OF PIECES 01 Pcs / NET PRICE 1599 RS SHIPPING FREE" table in its short description
(whole catalogs sit apart in a "Full Set" category). It sells every kind of readymade outfit and
puts "PAKISTANI" in most titles for SEO, so the style, stitching and piece checks here are strict.
Every item is flagged in stock and the site asks buyers to confirm availability on WhatsApp, so
stock is not treated as reliable.

wholesalemegamart.com runs the same storefront and listing template; the helpers are shared with it.
"""
import html
import re

from common import clean, fetch_json, in_budget, record, soup, to_int

SITE, SITE_NAME = "thelibas", "The Libas Collection"
BASE = "https://thelibas.com"
READYMADE, PAKISTANI_READYMADE, SINGLE = 4313, 20172, 143   # Store API category ids

PAKISTANI = re.compile(r"pakistan|karachi", re.I)
INDIAN = re.compile(r"\bindian?\b", re.I)
NOT_STITCHED = re.compile(r"un-?\s?stit?ch|semi[- ]?stit?ch|dress[- ]?materi|unstiched", re.I)
STITCHED = re.compile(r"full(y)?[- ]?stit?ch|\bstitched|ready[- ]?made|ready[- ]to[- ]wear|\bstitching\b", re.I)
_SZ = r"(?:XS|S|M|L|XL|XXL|XXXL|[2-8] ?XL)"
GARMENT_SIZE = re.compile(   # "XL(42)", "42 (XL)", "Size: M L XL", "xl size chest", "XL/XXL"
    rf"\b{_SZ}\s*[-(:/.]?\s*\(?\s*(3[4-9]|4\d|5\d)\b|\b(3[6-9]|4\d|5[0-8])\s*\(\s*{_SZ}\b"
    rf"|size[^\n]{{0,40}}?\b(L|XL|XXL|XXXL|[2-8] ?XL)\b|\b{_SZ}\s+size\b"
    rf"|\b(L|XL|XXL)\s*(?:[-/&,]|to|and)\s*(XL|XXL|XXXL|[2-8] ?XL)\b", re.I)
NOT_A_SUIT_TITLE = re.compile(
    r"kaftan|kuftan|\bco-?\s?ords?\b|\bcord ?sets?\b|\bcoad\b|gown|jump ?suit|leh[ea]?n?n?gh?a|saree"
    r"|\bsari\b|\bkids?\b|baby ?girl|\bgirl[’']?s?\b|night ?suit|choli|western|shrug|skirt|crop ?top"
    r"|dhoti|\bmaxi\b", re.I)
NOT_A_SUIT_TEXT = re.compile(r"kaftan|kuftan|gown|leh[ea]?n?n?gh?a|saree|choli|skirt|jump ?suit|\bco-?\s?ords?\b",
                             re.I)
DUPATTA = re.compile(r"d[ou]+p+[aeiy]*t+a|\bdup\b|chunn?i|\bstole\b|shawl", re.I)
NO_DUPATTA = re.compile(r"(without|no)\s+d[ou]+p+[aeiy]*t+a"
                        r"|d[ou]+p+[aeiy]*t+a\w*\s*(fabric)?\s*[:\-–]+\s*(no|nil|none|not)\b", re.I)
SET_TERMS = re.compile(r"cat[ae]?l[ao]?gu?e?\s*price|average\s*price|full\s*set|only\s*full"
                       r"|\d+\s*pcs?\s*in\s*(a\s*)?set", re.I)
PIECES = re.compile(r"NO\.?\s*OF\s*PIEC\w*\s*[:\-–]*\s*(\d+)", re.I)
TEXT_PRICE = re.compile(r"\bPRIC\w*\s*[:\-–]*\s*(?:RS\.?|₹)?\s*(\d[\d,]*)", re.I)
GST_EXTRA = re.compile(r"\+\s*(\d+)\s*%\s*GST|GST\s*(?:extra|additional)", re.I)
FREE_SHIP = re.compile(r"shipping\s*free|free\s*shipping|include\w*\s*all\s*charges", re.I)
BOILERPLATE = re.compile(r"WHATSAPP BROADCAST|JOIN OUR WHATSAPP|IF YOUR WANT BULK|OUR TOP BRANDS"
                         r"|There might be a little colou?r", re.I)
DETAILS_LINE = re.compile(r"^(FABRIC\s*)?(DETAILS?|DETILAS|DEATILS\w*)\b\W*$", re.I)
SECTIONS = re.compile(r"^(top|kurti|kurta|kameez|shirt|suit|bottom|bot|pant|pent|plazz?o|palazzo|salwar"
                      r"|sharara|gharara|farshi|trouser|dupp?att?a|duppta|dupata)\b", re.I)
BOTTOM_WORDS = re.compile(r"\b(bottom|bot|pant|pent|plazz?o|palazzo|salwar|sharara|gharara|farshi|trouser)", re.I)
JUNK = re.compile(r"[*#•▪🔸👉✨🔺⸻~|]+|[\U0001F300-\U0001FAFF\u2600-\u27BF\u200B-\u200F\u2060\uFE0F\uFEFF]+")


# --- shared WooCommerce Store API helpers (also used by wholesalemegamart.py) ---------------------

def store_products(base, category):
    """Every product in a Store API category (100 per page)."""
    items, page = [], 1
    while True:
        batch = fetch_json(f"{base}/wp-json/wc/store/v1/products?category={category}&per_page=100&page={page}",
                           max_age_hours=24)
        items += batch
        if len(batch) < 100:
            return items
        page += 1


def cart_price(p):
    """The price the cart charges, in whole rupees (Store API prices are in minor units)."""
    prices = p.get("prices") or {}
    minor = int(prices.get("currency_minor_unit") or 2)
    value = int(prices.get("price") or 0)
    return round(value / 10 ** minor) or None


def _lines(el):
    """Text lines of an HTML fragment, decorative symbols removed, cut at the shop's WhatsApp boilerplate."""
    for br in el.find_all("br"):
        br.replace_with("\n")
    for block in el.find_all(["p", "li", "div", "tr", "h1", "h2", "h3", "h4", "h5", "h6"]):
        block.insert_after("\n")
    out = []
    for line in el.get_text().split("\n"):
        line = clean(JUNK.sub(" ", line))
        if BOILERPLATE.search(line):
            break
        if line:
            out.append(line)
    return out


def listing_text(p):
    """(header {brand, pieces, price}, detail lines) from the short description.

    Most listings use a BRAND / NO. OF PIECES / (NET) PRICE / DETAILS table; the rest are free text
    with the same labels on their own lines.
    """
    page = soup(p.get("short_description") or "")
    head, details = {}, []
    for tr in page.select("tr"):
        cells = tr.find_all("td")
        if len(cells) < 2:
            continue
        label = re.sub(r"[^A-Z]", "", clean(cells[0]).upper())
        if "DET" in label or "DEAT" in label:
            details = _lines(cells[1])
        elif label.startswith("NO"):
            head["pieces"] = clean(cells[1])
        elif "PRIC" in label:
            head["price"] = clean(cells[1])
        elif label.startswith("BR"):
            head["brand"] = clean(cells[1])
    if not head and not details:
        lines = _lines(page)
        cut = next((i for i, line in enumerate(lines) if DETAILS_LINE.match(line)), None)
        header, details = (lines[:cut], lines[cut + 1:]) if cut is not None else ([], lines)
        for line in header:
            if m := re.match(r"^BRANDS?\b\s*[:\-–]*\s*(.+)$", line, re.I):
                head["brand"] = m.group(1)
            elif PIECES.search(line):
                head["pieces"] = line
            elif m := TEXT_PRICE.search(line):
                head["price"] = m.group(0)
        if not header:   # no DETAILS marker: header labels may still be inline
            text = " ".join(lines)
            if m := PIECES.search(text):
                head["pieces"] = m.group(0)
    return head, details


def detail_rows(lines):
    """"Label: value" detail lines -> [label, value] rows.

    Labels such as "Fabric" or "Inner" that follow a "Top" / "Plazzo" / "Dupatta" heading (or row)
    get that part's name in front, e.g. "Dupatta fabric".
    """
    rows, section = [], ""
    for line in lines:
        m = re.match(r"^(.{2,40}?)\s*(?::-|:|–|=|-(?=\s))\s*(.*)$", line)
        if not m:
            if SECTIONS.match(line) and len(line) < 25:
                section = SECTIONS.match(line).group(1).lower()
            continue
        label, value = clean(m.group(1).strip(" .-:")).lower(), clean(m.group(2).strip(" .-:"))
        if not re.search(r"[a-z]", label):
            continue
        part = SECTIONS.match(label)
        if part:
            section = part.group(1)
        elif section:
            label = f"{section} {label}"
        if value:
            rows.append([label[:40].strip().capitalize(), value[:200]])
    return rows


def _pick(rows, want, avoid=None):
    for label, value in rows:
        if want.search(label) and not (avoid and avoid.search(label)):
            return value
    return ""


def fabric_work_sizes(rows):
    """(top fabric, work, sizes) picked out of the detail rows."""
    not_fabric = re.compile(r"length|size|inner|lining|work|weight|sleeve|neck|height|flair|cut\b|stitch", re.I)
    other_parts = re.compile(r"d[ou]+p+[aeiy]*t+a|\bdup\b|" + BOTTOM_WORDS.pattern, re.I)
    top = (_pick(rows, re.compile(r"^(top|kurti|kurta|kameez|shirt|suit)\b.*fab|^(top|kurti|kurta|kameez|shirt)s?$",
                                  re.I), not_fabric)
           or _pick(rows, re.compile(r"^fabrics?$", re.I)))
    work = (_pick(rows, re.compile(r"^((top|kurti|kurta) )?work\b", re.I))
            or _pick(rows, re.compile(r"\bwork\b", re.I), other_parts))
    if not work and (m := re.search(r"\bwith\s+(.{3,80}?(?:work|embroider\w*|sequ\w*|khatli|zari|mirror|thread"
                                    r"|cut ?work|patch\w*))", top, re.I)):
        work = m.group(1)
    sizes = (_pick(rows, re.compile(r"size", re.I), other_parts)   # a "Size" line after "Dupatta" may still be the top's
             or next((v for k, v in rows if re.search(r"size|stich|stitch", k, re.I) and GARMENT_SIZE.search(v)), ""))
    return top, work, sizes


def classify(p, head, details):
    """Shared style/stitching checks; returns why the item is skipped, or None to keep it."""
    title = html.unescape(p.get("name") or "")
    text = "\n".join(details)
    whole = f"{title}\n{text}"
    if NOT_A_SUIT_TITLE.search(title):
        return "not a suit (title)"
    if NOT_A_SUIT_TEXT.search(text):
        return "not a suit (description)"
    if NOT_STITCHED.search(whole):
        return "not stitched"
    # The listing itself must say so: "stitched"/"readymade" or garment sizes such as "XL(42)".
    # (thelibas also attaches a Size attribute to some unstitched items, so that alone is not enough.)
    if not (STITCHED.search(whole) or GARMENT_SIZE.search(text)):
        return "stitching not stated"
    if not DUPATTA.search(whole) or NO_DUPATTA.search(whole):
        return "no dupatta"
    if SET_TERMS.search(whole + " " + " ".join(head.values())):
        return "catalog/set wording"
    return None


def stated_pieces(head, details):
    """Pieces from the "NO. OF PIECES" row/line, or None when the listing does not say."""
    if head.get("pieces"):
        return to_int(head["pieces"])
    m = PIECES.search("\n".join(details))
    return int(m.group(1)) if m else None


def price_conflict(head, details, price):
    """True when the price written in the description disagrees with the cart price by over 10%."""
    stated = to_int(head.get("price"))
    if stated is None and (m := TEXT_PRICE.search("\n".join(details))):
        stated = to_int(m.group(1))
    return stated is not None and abs(stated - price) > 0.1 * price


def make_record(site, site_name, p, head, details, pieces, price, category):
    title = clean(html.unescape(p.get("name") or ""))
    rows = detail_rows(details)
    fabric, work, sizes = fabric_work_sizes(rows)
    if not sizes:
        sizes = ", ".join(t["name"] for a in p.get("attributes") or []
                          if a.get("name", "").lower() == "size" for t in a.get("terms") or [])
    whole = " ".join([title] + details + list(head.values()))
    gst = GST_EXTRA.search(whole)
    gst_note = f"+{gst.group(1) or 5}% GST" if gst else ""
    ship = " (incl. shipping)" if FREE_SHIP.search(" ".join(head.values()) + " " + whole) else ""
    specs = [["Pieces in set", "1 (single piece)" if pieces == 1 else str(pieces)],
             ["Price per piece", f"₹{price}{ship}" + (f" {gst_note}" if gst_note else "")]]
    if pieces > 1:
        specs.append(["Full set price", f"₹{price * pieces}"])
    if head.get("brand"):
        specs.append(["Brand", head["brand"]])
    specs += rows[:25]
    return record(
        site=site, site_name=site_name, slug=p["slug"], title=title, url=p["permalink"],
        pieces=pieces, price_per_piece=price, set_price=price * pieces, gst_note=gst_note,
        brand=head.get("brand", ""), fabric=fabric, work=work, sizes=sizes,
        description=" ".join(details), specs=specs,
        images=[img["src"] for img in p.get("images") or [] if img.get("src")],
        in_stock=bool(p.get("is_in_stock")), stock_reliable=False, category=category,
    )


# --- thelibas.com -------------------------------------------------------------------------------

def _pakistani(p, cats):
    title = html.unescape(p.get("name") or "")
    if PAKISTANI.search(title):
        return True
    return PAKISTANI_READYMADE in cats and not INDIAN.search(title)


def scrape(stats=None):
    """stats (optional dict) collects how many listings each check removed."""
    stats = {} if stats is None else stats

    def skip(reason):
        stats[reason] = stats.get(reason, 0) + 1

    products = {}
    for category in (PAKISTANI_READYMADE, READYMADE):
        for p in store_products(BASE, category):
            products.setdefault(p["id"], p)
    stats["listed"] = len(products)
    out = []
    for p in products.values():
        cats = {c["id"] for c in p.get("categories") or []}
        if not _pakistani(p, cats):
            skip("not pakistani-style")
            continue
        if not p.get("is_in_stock") or not p.get("is_purchasable", True):
            skip("out of stock")
            continue
        if not p.get("images"):
            skip("no photos")
            continue
        head, details = listing_text(p)
        reason = classify(p, head, details)
        if reason:
            skip(reason)
            continue
        # "NO. OF PIECES" when stated; otherwise the shop's own "Single" category says it is one piece.
        pieces = stated_pieces(head, details) or (1 if SINGLE in cats else None)
        if pieces is None:
            skip("pieces unknown")
            continue
        price = cart_price(p)
        if not price or price_conflict(head, details, price):
            skip("price unclear")
            continue
        if not in_budget(price, pieces):
            skip("out of budget / set > 3")
            continue
        category = "readymade-pakistani-suits" if PAKISTANI_READYMADE in cats else "readymade-the-libas-collection"
        out.append(make_record(SITE, SITE_NAME, p, head, details, pieces, price, category))
    stats["kept"] = len(out)
    return out
