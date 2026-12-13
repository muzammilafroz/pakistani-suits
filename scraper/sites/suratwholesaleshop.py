"""suratwholesaleshop.com — server-rendered storefront; each category has a singles view and a catalog view.

/pakistani-readymade-suits lists single suits (/p/...) and /pakistani-readymade-suits/catalog lists full
catalogs (/catalog/...), 24 cards per ?page=N. Many "singles" in this category are really dress material
sold with optional paid stitching ("Dress Material Only ₹0 / Standard Size ₹750"); those are skipped.
Genuinely readymade items offer a "To Fit Bust Size" picker instead. Prices include taxes.
"""
import re

import requests

from common import clean, fetch, in_budget, json_ld, record, soup, to_int

SITE, SITE_NAME = "suratwholesaleshop", "Surat Wholesale Shop"
BASE = "https://www.suratwholesaleshop.com"
CATEGORY = "/pakistani-readymade-suits"
VIEWS = [CATEGORY, CATEGORY + "/catalog"]  # single suits, then full catalogs
NOT_STITCHED = re.compile(r"un-?stitch|semi[- ]?stitch|dress material", re.I)
NOT_SUIT = re.compile(r"kaftan|co-?ord|gown|jump ?suit|lehenga|saree|\bkids?\b", re.I)
WORK = re.compile(r"\b((?:heavy |sequins? |sequence |zari |thread |self |hand |mirror |embroidery |border )+work)\b",
                  re.I)


def _listing(view):
    """Yield (url, title, price per piece, pieces or None) for every card of a view."""
    seen = set()
    for n in range(1, 100):
        try:
            cards = soup(fetch(f"{BASE}{view}?page={n}", max_age_hours=24)).select("article.product-card")
        except requests.HTTPError:
            return
        new = [c for c in cards if c.select_one("h3 a") and c.select_one("h3 a")["href"] not in seen]
        if not new:
            return
        for c in new:
            link = c.select_one("h3 a")
            seen.add(link["href"])
            title = clean(link)
            if link["href"].startswith("/p/"):
                pieces = 1
                price = to_int(clean(c.select_one(".product-card__amount")))
            else:
                # Catalog cards show the average per-piece price; their "Pcs :" badge wrongly shows the
                # catalog id, so the set size is read from the title ("... 2 Pieces Catalog").
                m = re.search(r"(\d+)\s*Pieces?\s*Catalog", title, re.I)
                pieces = int(m.group(1)) if m else None
                price = to_int(clean(c.select_one(".product-card__bar-price")))
            yield BASE + link["href"], title, price, pieces


def _highlights(page):
    """Key Highlights grid plus the "Vogue No 78073" design-number line (singles only show it there)."""
    rows = [[clean(cell.select_one("dt")), clean(cell.select_one("dd"))]
            for cell in page.select(".product-highlights__cell") if cell.select_one("dt")]
    rows = [[k, v.title() if v.islower() else v] for k, v in rows]
    for p in page.select(".product-detail__sku"):
        m = re.match(r"(Vogue No)\s*:?\s*(\S+)", clean(p))
        if m and "Vogue No" not in dict(rows):
            rows.insert(0, [m.group(1), m.group(2)])
    return rows


def _product(url, list_title, category):
    page = soup(fetch(url))
    detail = page.select_one(".product-detail")
    if not detail:
        return None
    title = clean(page.select_one("h1")) or list_title
    rows = _highlights(page)
    spec = dict(rows)
    # Dress material with optional paid stitching -> not readymade.
    if any(NOT_STITCHED.search(clean(s)) for s in page.select(".product-stitching__name")):
        return None
    sizes = [clean(s) for s in page.select(".product-size-grid__item")]
    if not sizes or NOT_STITCHED.search(title) or NOT_SUIT.search(title):
        return None
    note = clean(page.select_one(".product-detail__catalog-note"))  # "1 Catalog = 1 Pcs" / "Full catalog · 2 pieces · avg ₹1,415/piece"
    is_catalog = "/catalog/" in url
    if is_catalog:
        pieces = to_int(spec.get("Pieces"))
        m = re.search(r"(\d+)\s*pieces?\b", note, re.I)
        if not pieces or not m or int(m.group(1)) != pieces:
            return None  # set size not stated consistently
        set_price = to_int(detail.get("data-base-price"))
        avg = to_int(spec.get("Average Price"))
        price = round(set_price / pieces) if set_price else avg
        if avg and abs(avg - price) > 2:
            return None  # average and full price disagree; don't guess
    else:
        m = re.search(r"=\s*(\d+)\s*Pcs", note, re.I)
        pieces = int(m.group(1)) if m else None
        price = to_int(detail.get("data-base-price"))
        set_price = price * pieces if price and pieces else None
    if not in_budget(price, pieces):
        return None

    ld = (json_ld(page) or [{}])[0]
    images = ld.get("image") or []
    images = [images] if isinstance(images, str) else images
    singles = [clean(a) for a in page.select("#catalog-products .product-card__title a")]
    desc_el = next((d for d in page.select("details.product-accordion")
                    if "Product Description" in clean(d.select_one("summary"))), None)
    description = clean(desc_el.select_one(".product-accordion__body")) if desc_el else ""
    if singles:
        description = " ".join(x for x in [description, "Designs in this catalog: " + "; ".join(singles) + "."] if x)
    work = spec.get("Work", "")
    if not work:
        found = {w.group(1).lower(): w.group(1) for t in singles + [title] for w in [WORK.search(t)] if w}
        work = ", ".join(found.values())
    tax_note = clean(page.select_one(".product-detail__tax-note"))
    specs = [r for r in rows if r[0] not in ("Average Price", "Pieces")]
    specs += [["Pieces in set", str(pieces)],
              ["Per piece price", f"₹{price}"],
              ["Set price", f"₹{set_price}" if set_price else ""],
              ["Size", ", ".join(sizes)]]
    if tax_note:
        specs.append(["Taxes", tax_note.split(".")[0]])
    return record(
        site=SITE, site_name=SITE_NAME, slug=url.rstrip("/").rsplit("/", 1)[-1],
        title=title, url=url, pieces=pieces, price_per_piece=price, set_price=set_price,
        gst_note="",  # the site states its prices include taxes
        fabric=spec.get("Fabric", ""), work=work,
        sizes=", ".join(sizes), description=description, specs=specs, images=images,
        in_stock=None, stock_reliable=False,  # every page says InStock; sold-out items just disappear
        category=category,
    )


def scrape():
    out, seen = [], set()
    for view in VIEWS:
        for url, title, price, pieces in _listing(view):
            if url in seen or NOT_STITCHED.search(title) or NOT_SUIT.search(title):
                continue
            seen.add(url)
            # a catalog title without a piece count is checked on its page instead
            if not in_budget(price, 1 if pieces is None else pieces):
                continue
            rec = _product(url, title, view)
            if rec:
                out.append(rec)
    return out
