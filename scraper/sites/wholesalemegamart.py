"""wholesalemegamart.com — WooCommerce Store API listing JSON (same storefront template as thelibas.com).

Two kinds of product: whole catalogs ("BUY FULL SETS" category, price 0 and no add-to-cart, "NO. OF
PIECES 06 PCS / CATLOG PRICE ... + 5% GST") and single pieces with a cart price, quantity-1 add-to-cart
(newer ones also a size picker), "No Hidden Charges" and free shipping, which make up the "READYMADE"
menu (readymade-pakistani-salwar-kameez category). Only priced singles are kept. READYMADE also holds gowns, lehengas, co-ords and kurta
sets, so an item must also be filed under the site's "PAKISTANI SUITS" section (the Salwar Kameez
category behind that menu link), a Pakistani-named category, or say Pakistani/Karachi in its title.
"""
import html

from common import in_budget
from sites.thelibas import (PAKISTANI, cart_price, classify, listing_text, make_record, price_conflict,
                            stated_pieces, store_products)

SITE, SITE_NAME = "wholesalemegamart", "Wholesale Mega Mart"
BASE = "https://wholesalemegamart.com"
READYMADE = 10981                     # "READYMADE" (slug readymade-pakistani-salwar-kameez)
FULL_SETS = 13776                     # "BUY FULL SETS"
PAKISTANI_CATS = {25, 3159,           # Salwar Kameez / SALWAR SUITS (the "PAKISTANI SUITS" menu page)
                  13983, 13965, 1813}  # Partywear / Cotton Pakistani Suits, Pakistani Suits Wholesaler


def scrape(stats=None):
    """stats (optional dict) collects how many listings each check removed."""
    stats = {} if stats is None else stats

    def skip(reason):
        stats[reason] = stats.get(reason, 0) + 1

    products = store_products(BASE, READYMADE)
    stats["listed"] = len(products)
    out = []
    for p in products:
        cats = {c["id"] for c in p.get("categories") or []}
        if not (PAKISTANI.search(html.unescape(p.get("name") or "")) or cats & PAKISTANI_CATS):
            skip("not pakistani-style")
            continue
        if not p.get("is_in_stock") or not p.get("is_purchasable"):
            skip("out of stock")
            continue
        if not p.get("images"):   # photos deleted on the site too (the page shows a placeholder)
            skip("no photos")
            continue
        head, details = listing_text(p)
        reason = classify(p, head, details)
        if reason:
            skip(reason)
            continue
        price = cart_price(p)
        # Priced, cart-purchasable listings outside "BUY FULL SETS" are single pieces (catalogs have no
        # cart price); a stated "NO OF PIECE(S)" wins when present.
        pieces = stated_pieces(head, details) or (1 if price and FULL_SETS not in cats else None)
        if pieces is None:
            skip("pieces unknown")
            continue
        if not price or price_conflict(head, details, price):
            skip("price unclear")
            continue
        if not in_budget(price, pieces):
            skip("out of budget / set > 3")
            continue
        out.append(make_record(SITE, SITE_NAME, p, head, details, pieces, price,
                               "readymade-pakistani-salwar-kameez"))
    stats["kept"] = len(out)
    return out
