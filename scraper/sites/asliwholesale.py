"""asliwholesale.com — same PHP catalogue template as aqsawholesale.com (shared helpers live there).

Cards show the per-piece "company price", "Pcs : N" and a FULL SET / SINGLE AVL label. The product
table states TOTAL DESIGNS, MINIMUM ORDER ("1 SET", "1 PIECE", or "1 PIECE (Single Available At
Rs.1640/-)" — singles often cost Rs 100 more than the per-piece catalogue rate), SIZES ("Full
Stitched XL,XXL" / "Semi Stitched"), the three fabrics, CATALOGUE PRICE, "GST 5% Extra" and the
upload date. Every item says "Ask Availibility" (stock unknown) and old uploads stay listed, so
only recent ones are kept.
"""
import re

from common import PRICE_MAX, PRICE_MIN, clean, in_budget, json_ld, record, to_int
from sites.aqsawholesale import (NOT_A_SUIT, NOT_STITCHED, SINGLE_LABEL, gallery, is_suit,
                                 listing, page, spec_rows, stitched, title_of, work_from)

SITE, SITE_NAME = "asliwholesale", "Asli Wholesale"
BASE = "https://www.asliwholesale.com"
CATEGORIES = ["/product_list/single-piece-pakistani-suits",
              "/product_list/pakistani-salwar-suits-wholesale"]
SINGLE_SURCHARGE = 200   # single price can sit above the card's catalogue rate; widen the listing check
SINGLE_PRICE = re.compile(r"single\s*(?:avl|available)\s*at\s*(?:rs\.?)?\s*([\d,]+)", re.I)
NO_VALUE = {"", "-", "na", "n/a", "no", "none", "nil", "without dupatta", "no dupatta"}


def _set_size(t):
    """(pieces the buyer must take, per-piece price) from the table, or (None, None) if unclear."""
    moq, total, company = t.get("MINIMUM ORDER", ""), to_int(t.get("TOTAL DESIGNS")), to_int(t.get("COMPANY PRICE"))
    single = SINGLE_PRICE.search(moq)
    if single:
        return 1, to_int(single.group(1))
    if re.fullmatch(r"1\s*(pc|pcs|piece|pieces)", moq, re.I) and total == 1:
        return 1, company
    catalogue = to_int(t.get("CATALOGUE PRICE"))
    if (re.fullmatch(r"(1\s*)?(full\s*)?(set|catalogue?)", moq, re.I) and total and company
            and catalogue and abs(catalogue - total * company) <= total):
        return total, company
    return None, None


def _product(url):
    pg = page(url)
    rows = spec_rows(pg)
    t = {k.upper(): clean(v) for k, v in rows}
    marquee = clean(pg.select_one("article marquee"))
    span = next((clean(s) for s in pg.select("article > span") if len(clean(s)) > 20), "")
    ld = (json_ld(pg) or [{}])[0]
    return {"title": title_of(pg), "t": t, "notes": [x for x in (span or ld.get("description"), marquee) if x],
            "brand": (ld.get("brand") or {}).get("name", ""), "images": gallery(BASE, pg)}


def scrape():
    out, seen = [], set()
    stats = dict.fromkeys(["cards", "recent", "listing ok", "price/set ok", "stitched", "suit"], 0)
    for category in CATEGORIES:
        page_url = (lambda n, c=category: f"{BASE}{c}" + (f"?page={n}" if n > 1 else ""))
        for card in listing(BASE, category, page_url, stats):
            if card["url"] in seen:
                continue
            seen.add(card["url"])
            price = card["price"] or 0
            if SINGLE_LABEL.search(card["label"]):
                ok = PRICE_MIN - SINGLE_SURCHARGE <= price <= PRICE_MAX
            else:
                ok = in_budget(price, card["pieces"])
            if not ok or NOT_STITCHED.search(card["title"]) or NOT_A_SUIT.search(card["title"]):
                continue
            stats["listing ok"] += 1
            p = _product(card["url"])
            t = p["t"]
            pieces, price = _set_size(t)
            if not in_budget(price, pieces):
                continue
            stats["price/set ok"] += 1
            sizes_cell = t.get("SIZES") or t.get("SIZE", "")
            fabrics = [(part, t.get(f"{part.upper()} FABRIC", "")) for part in ("Top", "Bottom", "Dupatta")]
            fabrics = [(k, v) for k, v in fabrics if v.lower() not in NO_VALUE]
            details = " ".join([f"{k} {v}" for k, v in fabrics] + p["notes"])
            if not stitched(sizes_cell, f"{p['title']} {details}"):
                continue
            stats["stitched"] += 1
            if not is_suit(p["title"], details):
                continue
            stats["suit"] += 1
            total, company = to_int(t.get("TOTAL DESIGNS")), to_int(t.get("COMPANY PRICE"))
            sizes = re.sub(r"^\s*(full|semi)?\s*stitched\W*", "", sizes_cell, flags=re.I) or ", ".join(card["sizes"])
            gst = re.search(r"(\d+(?:\.\d+)?)\s*%", t.get("GST", ""))
            specs = [["SKU", t.get("SKU", "")],
                     ["Catalogue", t.get("CATALOGUE NAME", "")],
                     ["Pieces you buy", "1 (single piece)" if pieces == 1 and total != 1 else str(pieces)],
                     ["Price per piece", f"Rs {price}"],
                     ["Minimum order", t.get("MINIMUM ORDER", "")],
                     ["Designs in catalogue", str(total or "")],
                     ["Catalogue rate per piece", f"Rs {company}" if company and company != price else ""],
                     ["Full catalogue price", t.get("CATALOGUE PRICE", "").replace("INR", "Rs").rstrip(" /-")],
                     ["GST", t.get("GST", "")],
                     ["Stitching / sizes", sizes_cell]]
            specs += [[f"{k} fabric", v] for k, v in fabrics]
            specs += [["Uploaded", t.get("DATE OF UPLOAD", "") or card["date"].strftime("%d %b %Y")],
                      ["Availability", card["availability"]]]
            out.append(record(
                site=SITE, site_name=SITE_NAME, slug=card["url"].rstrip("/").rsplit("/", 1)[-1],
                title=p["title"] or card["title"], url=card["url"], pieces=pieces,
                price_per_piece=price, gst_note=f"+{gst.group(1)}% GST" if gst and "extra" in t.get("GST", "").lower() else "",
                brand=p["brand"], fabric=", ".join(f"{k}: {v.title()}" for k, v in fabrics),
                work=work_from(p["title"]), sizes=sizes, description=" ".join(p["notes"]),
                specs=specs, images=p["images"], in_stock=None, stock_reliable=False,
                category=category,
            ))
    print(f"[{SITE}] " + ", ".join(f"{k}: {v}" for k, v in stats.items()))
    return out
