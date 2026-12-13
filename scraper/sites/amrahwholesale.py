"""amrahwholesale.com — Shopify store, read through the public products.json of its Pakistani-suit collections.

Each product's body_html carries a spec sheet (a two-column table, or "Label: value" lines) and the cart
variants say what can actually be bought: catalogues sold as singles have one variant per design plus a
"Full Catalogue" variant; set-only catalogues have a single price for the whole set, which the spec sheet's
design count and per-piece price must explain before the item is kept.
"""
import re
from statistics import median

from common import clean, fetch_json, in_budget, record, soup, to_int

SITE, SITE_NAME = "amrahwholesale", "Amrah Wholesale"
BASE = "https://www.amrahwholesale.com"
COLLECTIONS = ["pakistani-suits", "single-pakistani-suits"]  # the second has a few singles the first lacks

NOT_STITCHED = re.compile(r"un-?stit?ch|semi[- ]?stit?ch|dress[- ]?material", re.I)
STITCHED = re.compile(r"\b(full(y)?[- ]?stitched|stitched|ready[- ]?(to[- ]wear|made))\b", re.I)
STITCHED_TAG = re.compile(r"(stitched (dresses|pakistani suits)|stitched)", re.I)
NOT_A_SUIT = re.compile(r"co-?ord|gown|saree|\bkids?\b|kaftan|lehenga|night ?suit|jump ?suit", re.I)
FULL_CATALOGUE = re.compile(r"ful+\s*catal", re.I)
STITCH_LABEL = re.compile(r"stitch(ing)?( type)?|sizes?( available)?|available sizes|product type|fit( type)?", re.I)
# spec-sheet rows worth showing (first of each kind); the rest is contact links, SEO and FAQ text
SHOW_ROWS = [("Catalogue", r"catalog(ue)? name"), ("Brand", r"brand( name)?"),
             ("Designs in catalogue", r"total (designs|pieces).*"), ("Minimum order", r"moq.*|minimum order.*"),
             ("Stitching", r"stitch(ing)? type"), ("Sizes", r"sizes?( available)?|available sizes"),
             ("Top", r"top( fabric)?"), ("Bottom", r"bottom( fabric)?"), ("Inner", r"inner( fabric)?"),
             ("Dupatta", r"dupatta( fabric)?"), ("Work", r"work.*"), ("Occasion", r"occasion.*"),
             ("GST", r"gst( details)?"), ("Uploaded", r"date of upload|upload date")]
DESC_HEADING = re.compile(r"[\W_]*(product )?(description|overview)\b[^.]{0,100}", re.I)  # a heading line
DESC_STOP = re.compile(r"frequently asked questions|\bFAQs?\b|call\s*/\s*whatsapp|join (our )?whatsapp|"
                       r"explore more|telegram|why buy|advantages of buying|"
                       r"product (details|information|specifications?)\b|\b(catalog(ue)? name|total designs)\s*:",
                       re.I)
EMOJI_ONLY = re.compile(r"^[\W_]*$")


def _listing():
    """Every product of the Pakistani-suit collections (250 per page, newest first), de-duplicated."""
    seen = {}
    for handle in COLLECTIONS:
        for page in range(1, 100):
            batch = fetch_json(f"{BASE}/collections/{handle}/products.json?limit=250&page={page}",
                               max_age_hours=24)["products"]
            for p in batch:
                seen.setdefault(p["handle"], p)
            if len(batch) < 250:
                break
    return list(seen.values())


def _spec_rows(body):
    """[label, value] rows from the spec table, or from "Label:" / "value" line pairs, in page order."""
    rows = []
    for table in body.find_all("table"):
        for tr in table.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            if len(cells) >= 2:
                rows.append([clean(cells[0]).rstrip(" :"), clean(cells[1])])
    raw = [clean(l) for l in body.get_text("\n").split("\n")]
    raw = [l for l in raw if l and not EMOJI_ONLY.match(l)]
    lines = [re.sub(r"^[^\w₹(]+", "", l) for l in raw]  # drop leading emoji/bullets
    label = None
    for i, line in enumerate(lines):
        if label:
            rows.append([label, line.strip()])
            label = None
        elif re.fullmatch(r"[A-Za-z][\w ./&()\-–']{1,45}:?", line) and (
                line.endswith(":") or (i + 1 < len(raw) and raw[i + 1].startswith(":"))):
            label = line.rstrip(": ")
        else:
            m = re.match(r"([A-Z][\w ./&()\-–']{1,45}?)\s*:\s*(\S.{0,150})$", line)
            if m:
                rows.append([m.group(1).strip(), m.group(2).strip()])
    out, seen = [], set()
    for k, v in rows:
        if k and v and not v.startswith("http") and (k.lower(), v.lower()) not in seen:
            seen.add((k.lower(), v.lower()))
            out.append([k, v])
    return out


def _row(rows, *patterns):
    for pattern in patterns:
        for k, v in rows:
            if re.fullmatch(pattern, k, re.I):
                return v
    return ""


def _unstitched_tag(tag):
    """"Semi Stitched Dresses", "Unstitched…". ("Dress Material Under ₹1999"-style tags sit on stitched suits too.)"""
    return bool(re.search(r"un-?stit?ch|semi[- ]?stit?ch", tag, re.I))


def _stitched(p, rows):
    """Readymade only: a stitched tag or spec row, and no unstitched/semi-stitched tag, title or spec row."""
    stitch_values = [v for k, v in rows if STITCH_LABEL.fullmatch(k)]
    if (any(_unstitched_tag(t) for t in p["tags"])
            or any(NOT_STITCHED.search(t) for t in [p["title"]] + stitch_values)):
        return False
    return (any(STITCHED_TAG.fullmatch(t) for t in p["tags"])
            or any(STITCHED.search(v) for v in stitch_values))


def _is_suit(p, rows):
    """No co-ords, gowns, sarees, kids' wear…; and a dupatta must be part of the set."""
    text = " ".join(p["tags"] + [p["title"], p["product_type"], _row(rows, r"product type")])
    has_dupatta = any(re.search(r"dup+at+a|duptta", k + " " + v, re.I)
                      and not re.match(r"(no|none|n/?a|not)\b", v, re.I) for k, v in rows)
    return not NOT_A_SUIT.search(text) and has_dupatta


def _prices(variants):
    """Non-zero variant prices without obvious typos (over 3x the median)."""
    prices = [round(float(v["price"])) for v in variants if float(v["price"] or 0) > 0]
    if not prices:
        return []
    mid = median(prices)
    return [x for x in prices if x <= 3 * mid]


def _set_and_price(p, rows):
    """(pieces, price per piece, set price, note rows) for what the cart sells, or None when unclear."""
    full_option = next((o for o in p["options"] if any(FULL_CATALOGUE.search(x) for x in o["values"])), None)
    if full_option:
        designs = [x for x in full_option["values"] if not FULL_CATALOGUE.search(x)]
        is_full = [any(FULL_CATALOGUE.search(v[f"option{i}"] or "") for i in (1, 2, 3)) for v in p["variants"]]
        single = _prices([v for v, f in zip(p["variants"], is_full) if not f])
        full = _prices([v for v, f in zip(p["variants"], is_full) if f])
        if not single or not designs:
            return None
        n, price = len(designs), min(single)
        full_price = min(full) if full and 0.6 * n * price <= min(full) <= 1.3 * n * price else None
        notes = [["Single piece price", f"₹{price} to ₹{max(single)} (varies by design/size)"]] \
            if max(single) > price else []
        if full_price:
            notes.append(["Full catalogue", f"{n} designs — ₹{full_price} (₹{round(full_price / n)} per piece)"])
        if not in_budget(price, 1) and full_price and in_budget(round(full_price / n), n):
            return n, round(full_price / n), full_price, notes   # only the small full set fits the budget
        return 1, price, None, notes

    prices = _prices(p["variants"])
    if not prices:
        return None
    cart = min(prices)
    n = to_int(_row(rows, r"total designs?.*", r"designs", r"total pieces.*", r"no\.? of (pcs|designs)", r"(total )?pcs"))
    unit = to_int(_row(rows, r"(wholesale |company |discounted )?per (unit|piece) price.*", r"company price.*",
                       r"discounted price.*", r"average price.*", r"price per piece", r"per piece.*"))
    single = to_int(_row(rows, r"single piece( price)?", r"1 pc price", r"single piece availability"))
    set_price = next((to_int(v) for k, v in rows
                      if re.fullmatch(r"(full |wholesale )?catalog(ue)? price.*|(wholesale )?set price.*|"
                                      r"full catalog(ue)?|wholesale price.*", k, re.I)
                      and re.search(r"catalog|set|pcs|pieces", k + " " + v, re.I)), None)
    moq = _row(rows, r"moq.*", r"minimum order.*")
    if n and n > 1 and ((unit and abs(cart - n * unit) <= 0.12 * cart)
                        or (set_price and abs(cart - set_price) <= 0.02 * cart)):
        return n, round(cart / n), cart, [["Full set price", f"₹{cart} for {n} pieces"]]
    # otherwise the cart price must be one piece: it equals the stated single/per-piece price
    moq_pcs = [int(x) for x in re.findall(r"(\d+)\s*(?:pcs?|pieces?)\b", moq, re.I)]
    one_piece = re.search(r"\b1\s*(pieces?|pcs?)\b", moq, re.I) and not any(x > 1 for x in moq_pcs)
    unit_matches = unit and abs(cart - unit) <= 0.1 * cart
    if ((single and abs(cart - single) <= 0.03 * cart)
            or (n == 1 and not any(x > 1 for x in moq_pcs) and (unit_matches or not unit))
            or (one_piece and unit_matches)):
        return 1, cart, None, []
    return None


def _gst_note(rows):
    """Most spec sheets say "GST: 5% Extra"; the rest list a bare "GST: 5%" row next to the same pre-tax
    wholesale prices (the FAQs speak of prices "before 5% GST"), so a GST rate counts as extra unless
    the row says it is included."""
    gst = _row(rows, r"gst( details)?")
    pct = re.search(r"(\d+)\s*%", gst)
    if pct and not re.search(r"incl", gst, re.I):
        return f"+{pct.group(1)}% GST"
    return ""


def _shown_specs(rows):
    """One row per kind (fabrics, sizes, MOQ…) from the seller's spec sheet, under a plain label."""
    out = []
    for label, pattern in SHOW_ROWS:
        value = _row(rows, pattern)
        if value:
            out.append([label, value])
    return out


def _description(body):
    """The seller's prose minus spec sheet, contact links, FAQ and stitching-service boilerplate."""
    for table in body.find_all("table"):
        table.decompose()
    lines = [l for l in (clean(l) for l in body.get_text("\n").split("\n")) if l]
    heading = next((i for i, l in enumerate(lines) if DESC_HEADING.fullmatch(l)), None)
    text = " ".join(lines[heading + 1:] if heading is not None else lines)
    if len(text) < 150:
        text = " ".join(lines)
    stop = DESC_STOP.search(text, 40)
    text = text[:stop.start()] if stop else text
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(s for s in sentences if not NOT_STITCHED.search(s))[:1200]


def scrape():
    out = []
    for p in _listing():
        if any(_unstitched_tag(t) for t in p["tags"]) or NOT_STITCHED.search(p["title"]):
            continue
        body = soup(p["body_html"] or "")
        rows = _spec_rows(body)
        if not _stitched(p, rows) or not _is_suit(p, rows):
            continue
        deal = _set_and_price(p, rows)
        if not deal:
            continue
        pieces, price, set_price, notes = deal
        if not in_budget(price, pieces):
            continue
        size_option = next((o["values"] for o in p["options"] if o["name"].strip().lower() == "size"), None)
        sizes = ", ".join(size_option) if size_option else _row(rows, r"sizes?( available)?", r"available sizes")
        specs = [["Pieces you buy", "1 (single piece)" if pieces == 1 else f"Set of {pieces}"],
                 ["Price per piece", f"₹{price}"]] + notes + _shown_specs(rows)
        out.append(record(
            site=SITE, site_name=SITE_NAME, slug=p["handle"], title=p["title"],
            url=f"{BASE}/products/{p['handle']}", pieces=pieces, price_per_piece=price, set_price=set_price,
            gst_note=_gst_note(rows), brand=p.get("vendor", ""),
            fabric=_row(rows, r"top( fabric)?", r"fabric"), work=_row(rows, r"work.*", r"craft.*"),
            sizes=sizes, description=_description(body), specs=specs,
            images=[img["src"] for img in p.get("images") or []],
            in_stock=None, stock_reliable=False,  # every variant always says available
            category="/collections/pakistani-suits",
        ))
    return out
