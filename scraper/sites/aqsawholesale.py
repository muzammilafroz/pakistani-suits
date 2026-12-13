"""aqsawholesale.com — custom PHP catalogue storefront (enquiry/WhatsApp ordering, no cart).

asliwholesale.com runs the same template (listing cards, spec table, fancybox gallery), so the
listing/product helpers here are shared with it.

Listing cards carry the per-piece price, the number of pieces in the catalogue ("Pcs : N"), a
label (FULL SET / SINGLE / SIZE SET) and the upload date. The product page's table repeats Pcs,
"AVG. Price" (per piece), "Full Price" (set) and "Full Price With Gst", and says "Full Stitched"
or "Semi Stitched". Singles are sold only with an unstated surcharge, so the whole catalogue is
the set the buyer takes. Every item shows "Ask Availibility" (stock unknown), and old catalogues
are never taken down (pages go back to 2023), so only recent uploads are kept.
"""
import re
from datetime import date, datetime, timedelta
from urllib.parse import urljoin

from common import clean, dedupe, fetch, in_budget, record, soup, to_int

SITE, SITE_NAME = "aqsawholesale", "Aqsa Wholesale"
BASE = "https://www.aqsawholesale.com"
PAKISTANI_CATEGORY = "/product_list/pakistani-suits"
SINGLES_CATEGORY = "/product_list/single-dresses"  # all styles; keep only Pakistani-style items
MAX_AGE_DAYS = 120   # uploads older than this are most likely sold out at the manufacturer
MAX_PAGES = 150

NOT_STITCHED = re.compile(r"un-?stit?ch|semi[- ]?stit?ch|dress[- ]?material|\bfabric catalog", re.I)
NOT_A_SUIT = re.compile(
    r"kaftan|co-?ord|gown|jump ?suit|lehen?gh?a|choli|saree|\bsari\b|\bkids?\b|\bgirls?\b|baby|"
    r"night ?(suit|wear)|abaya|burqa|niqab|hijab|\bmen'?s\b|kurta[- ]pajama|sherwani|"
    r"only dupatta|dupattas? only|blouse|skirt|indo[- ]western", re.I)
KURTI_STYLE = re.compile(r"kurti|tunic", re.I)
DUPATTA = re.compile(r"dupp?att?a|duptta", re.I)
PAKISTANI = re.compile(r"pakistan|karachi|lawn|farshi", re.I)
WORK = re.compile(r"embroi\w*|khatli ?work|aari|hand ?work|beads? ?work|sequen\w*|mirror ?work|"
                  r"thread ?work|cut ?work|chikan\w*|zari|gota|moss work|diamond work|stone work|"
                  r"lace work|tassel\w*|patch ?work|print\w*", re.I)
GARMENT_SIZE = re.compile(r"\b(XS|S|M|L|XL|XXL|XXXL|[2-6]XL)\b", re.I)
SINGLE_LABEL = re.compile(r"sing", re.I)   # "SINGLE", "SINGLE AVL" and the typo "SINGAL AVL"


# ---- helpers shared with asliwholesale ----

def page(url, **kw):
    return soup(fetch(url, **kw))


def full_url(base, href):
    """Absolute URL with the template's doubled slashes ("…com//images/…") collapsed."""
    return re.sub(r"(?<!:)//+", "/", urljoin(base + "/", (href or "").strip()))


def _date(text):
    text = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", text or "").strip()
    for fmt in ("%d-%b-%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def listing(base, category, page_url, stats, max_age_days=None):
    """Yield one dict per card on the newest pages of a category, stopping at old uploads.

    Listings are newest first; page_url(n) builds the URL of page n (the two sites spell
    pagination differently).
    """
    cutoff = date.today() - timedelta(days=max_age_days or MAX_AGE_DAYS)
    seen = set()
    for n in range(1, MAX_PAGES + 1):
        cards = page(page_url(n), max_age_hours=20).select("div.blogpost_preview_fw")
        dates = []
        for c in cards:
            link = c.select_one("a.title_name[href]")
            if not link:
                continue
            url = full_url(base, link["href"])
            when = _date(clean(c.select_one(".catelogprice")))
            dates.append(when)
            if url in seen:
                continue
            seen.add(url)
            stats["cards"] += 1
            if not when or when < cutoff:
                continue
            stats["recent"] += 1
            cells = [clean(th) for th in c.select("div.cat_details th")]
            avail = [clean(d) for d in c.select("div.block_likes > div")
                     if "font-size: 13px" in (d.get("style") or "")]
            yield {
                "url": url,
                "title": clean(link),
                "label": clean(c.select_one("span.onsalewl2")),
                "price": to_int(cells[0]) if cells else None,
                "pieces": next((to_int(x) for x in cells if x.lower().startswith("pcs")), None),
                "date": when,
                "availability": avail[0] if avail else "",
                "sizes": [clean(s) for s in c.select(".size-badge")],
            }
        dated = [d for d in dates if d]
        if not cards or not dated or max(dated) < cutoff:
            return


def spec_rows(pg):
    """[label, value-cell] rows of the product's detail table (td/th pairs in table.tg)."""
    rows = []
    for table in pg.select("table.tg"):
        for tr in table.find_all("tr"):
            cells = tr.find_all(["td", "th"], recursive=False)
            if len(cells) >= 2 and clean(cells[0]):
                rows.append([clean(cells[0]), cells[1]])
    return rows


def gallery(base, pg):
    """Full-size photos in gallery order (the fancybox links), falling back to the cover image."""
    urls = [full_url(base, a["href"]) for a in pg.select('a[data-fancybox="gallery"][href]')]
    if not urls:
        og = pg.find("meta", property="og:image")
        urls = [full_url(base, og["content"])] if og and og.get("content") else []
    return dedupe(urls)


def title_of(pg):
    return clean(pg.select_one(".h4_un1")) or clean(pg.find("title"))


def categories(pg):
    """Names of the site categories the product is filed under ("CLICK HERE FOR MORE CATALOG OF …")."""
    box = pg.select_one(".h1_un1")
    return [clean(a) for a in box.select('a[href*="/product_list/"]') if clean(a)] if box else []


def work_from(title):
    return ", ".join(dedupe(re.sub(r"\s+", " ", m.group()).title() for m in WORK.finditer(title)))


def is_suit(title, details):
    """Salwar-suit style; kurti/tunic sets only when a dupatta is included."""
    if NOT_A_SUIT.search(title):
        return False
    return not KURTI_STYLE.search(title) or bool(DUPATTA.search(details))


def stitched(stitching, details):
    """The site's stitching field says (full) stitched, and nothing says semi/unstitched."""
    return bool(re.search(r"\bstitched\b", stitching, re.I)) and not NOT_STITCHED.search(
        f"{stitching} {details}")


# ---- aqsawholesale ----

def _detail_lines(cell):
    """Split the "Other Details" cell into ["Label", "value"] pairs plus leftover free-text lines."""
    if cell is None:
        return [], []
    for br in cell.find_all("br"):
        br.replace_with("\n")
    entries = []   # [label or None, text] in page order
    for line in cell.get_text("\n").split("\n"):
        line = clean(line)
        if not line:
            continue
        if entries and re.match(r"(XS|S|M|L|XL|XXL|XXXL|[2-6]XL)\s*[-(]?\s*\d", line, re.I):
            entries[-1][1] += f", {line}"   # continuation of "SIZE- L-40" / "XL-42" / "XXL-44"
            continue
        m = re.match(r"^([A-Za-z][A-Za-z .()/]{0,25}?)\s*(?::-|:|–|-)\s*(.+)$", line)
        entries.append([m.group(1).strip(" ."), m.group(2).strip()] if m else [None, line])
    return [e for e in entries if e[0]], [t for k, t in entries if not k]


def _sizes(pairs, free):
    for k, v in pairs:
        if re.search(r"\bsizes?\b", k, re.I):
            return v
    for line in [f"{k} {v}" for k, v in pairs] + free:
        if len(GARMENT_SIZE.findall(line)) >= 2 and not DUPATTA.search(line):
            return re.sub(r"^(size( chart)?|top)\W*", "", line, flags=re.I)
    return ""


def _product(url):
    pg = page(url)
    rows = spec_rows(pg)
    text = {k: clean(v) for k, v in rows}
    cell = next((v for k, v in rows if k.lower() == "other details"), None)
    pairs, free = _detail_lines(cell)
    article = clean(pg.select_one("article"))
    return {
        "title": title_of(pg), "text": text, "pairs": pairs, "free": free,
        "pieces": to_int(text.get("Pcs")), "price": to_int(text.get("AVG. Price")),
        "full": to_int(text.get("Full Price")), "with_gst": text.get("Full Price With Gst", ""),
        "stitching": text.get("Size", ""), "categories": categories(pg),
        "single_surcharge": bool(re.search(r"extra charges? appl\w* on single", article, re.I)),
        "images": gallery(BASE, pg),
    }


def _gst_note(full, with_gst):
    total = float(re.sub(r"[^\d.]", "", with_gst) or 0)
    return f"+{round((total / full - 1) * 100)}% GST" if full and total > full else ""


def scrape():
    out, seen = [], set()
    stats = dict.fromkeys(["cards", "recent", "listing ok", "price/set ok", "stitched", "suit",
                           "no size combo"], 0)
    for category in (PAKISTANI_CATEGORY, SINGLES_CATEGORY):
        page_url = (lambda n, c=category: f"{BASE}{c}" + (f"&page={n}" if n > 1 else ""))
        for card in listing(BASE, category, page_url, stats):
            if card["url"] in seen:
                continue
            seen.add(card["url"])
            # SIZE SET cards say "Pcs : 1" but sell one design in a run of sizes: set size unclear.
            # SINGLE cards with 4+ pcs sell singles only at an unstated surcharge: skipped too.
            if (card["label"].upper() == "SIZE SET" or not in_budget(card["price"], card["pieces"])
                    or NOT_STITCHED.search(card["title"]) or NOT_A_SUIT.search(card["title"])):
                continue
            stats["listing ok"] += 1
            p = _product(card["url"])
            pieces, price, full = p["pieces"], p["price"], p["full"]
            # the set price must be pieces x per-piece price, or the numbers can't be trusted
            if not in_budget(price, pieces) or not full or abs(full - pieces * price) > pieces:
                continue
            stats["price/set ok"] += 1
            pairs = p["pairs"]
            details = " ".join([f"{k} {v}" for k, v in pairs] + p["free"])
            if not stitched(p["stitching"], f"{p['title']} {details}"):
                continue
            stats["stitched"] += 1
            if not is_suit(p["title"], details) or (category == SINGLES_CATEGORY and not (
                    PAKISTANI.search(p["title"]) or any("PAKISTANI" in c.upper() for c in p["categories"]))):
                continue
            stats["suit"] += 1
            sizes = _sizes(pairs, p["free"])
            if "combo" in sizes.lower():   # "L-XL-XXL combo" may mean one of each size per design
                continue
            stats["no size combo"] += 1
            specs = [["Catalogue", p["text"].get("Catalog", "")],
                     ["Pieces in set", str(pieces)],
                     ["Price per piece", f"Rs {price}"],
                     ["Set price", f"Rs {full}"],
                     ["Set price with GST", f"Rs {p['with_gst']}" if to_int(p["with_gst"]) else ""],
                     ["Stitching", p["stitching"]],
                     ["Fabric", p["text"].get("Fabric", "")]]
            specs += pairs
            if p["single_surcharge"]:
                specs.append(["Note", "The site says extra charges apply on single-piece orders"])
            specs += [["Uploaded", card["date"].strftime("%d %b %Y")],
                      ["Availability", p["text"].get("Availability", "") or card["availability"]]]
            fabric = ", ".join(f"{k}: {v}" for k, v in pairs
                               if re.match(r"top|kurt|kameez|shirt|bot|pant|pla[sz]+o|salwar|farshi"
                                           r"|sharara|trouser|dup|inner|fabric", k, re.I))
            out.append(record(
                site=SITE, site_name=SITE_NAME, slug=card["url"].rstrip("/").rsplit("/", 1)[-1],
                title=p["title"] or card["title"], url=card["url"], pieces=pieces,
                price_per_piece=price, set_price=full, gst_note=_gst_note(full, p["with_gst"]),
                brand=p["text"].get("Brand", ""), fabric=fabric or p["text"].get("Fabric", ""),
                work=work_from(p["title"]), sizes=sizes,
                description=" ".join([f"{k}: {v}." for k, v in pairs] + p["free"]),
                specs=specs, images=p["images"], in_stock=None, stock_reliable=False,
                category=category,
            ))
    print(f"[{SITE}] " + ", ".join(f"{k}: {v}" for k, v in stats.items()))
    return out
