# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "marimo>=0.23.11",
#     "polars>=2.2.0",
#     "python-dotenv>=1.2.4",
#     "requests>=2.34.2",
# ]
# ///

import marimo

__generated_with = "0.25.1"
app = marimo.App()


@app.cell
def _():
    import os
    import time
    import random
    from datetime import date, timedelta
    from pathlib import Path

    import requests
    import polars as pl
    from dotenv import load_dotenv

    load_dotenv()

    API_URL = "https://api.hardcover.app/v1/graphql"
    HEADERS = {
        "Authorization": f"Bearer {os.environ['HARDCOVER_API_KEY'].strip()}",
        "Content-Type": "application/json",
        "User-Agent": "shelf-scout-bookstore-generator/1.0",
    }

    SUBJECT_TAGS = {
        "mystery": ["mystery", "thriller", "crime", "suspense"],
        "science_fiction": ["science fiction", "sci-fi", "dystopian"],
        "fantasy": ["fantasy", "romantasy"],
        "romance": ["romance"],
        "history": ["history", "historical", "historical fiction"],
        "business": ["business", "economics", "finance", "self-help", "psychology"],
        "biography": ["biography", "memoir", "autobiography"],
    }
    SHELF_PREFIX = {
        "mystery": "MY",
        "science_fiction": "SF",
        "fantasy": "FN",
        "romance": "RM",
        "history": "HS",
        "business": "BZ",
        "biography": "BG",
    }

    SEASONAL_WEIGHTS = {
        "romance":         {6: 1.4, 7: 1.5, 8: 1.3, 2: 1.3},
        "business":        {1: 1.6, 2: 1.3, 9: 1.2},
        "history":         {11: 1.4, 12: 1.5},
        "biography":       {11: 1.3, 12: 1.4},
        "fantasy":         {10: 1.3, 11: 1.3, 12: 1.4},
        "science_fiction": {5: 1.2, 11: 1.3, 12: 1.3},
        "mystery":         {7: 1.3, 8: 1.3, 10: 1.4},
    }
    BOOKS_QUERY = """
    query TopHardcoverBooks($limit: Int!, $offset: Int!) {
      books(
        limit: $limit
        offset: $offset
        order_by: {users_count: desc}
        where: {
          users_count: {_gte: 500}
          release_year: {_gte: 1925, _lte: 2026}
        }
      ) {
        id
        title
        release_year
        users_count
        pages
        cached_tags
        image {
          url
        }
        contributions(limit: 3) {
          author {
            name
          }
        }
        default_physical_edition {
          isbn_13
        }
      }
    }
    """


    def _extract_genre(cached_tags) -> str | None:
        """Match Hardcover's cached_tags JSON to one of our 7 bookstore genre slugs."""
        if not cached_tags:
            return None

        tag_names: list[str] = []
        if isinstance(cached_tags, dict):
            # Hardcover stores cached_tags as {"Genre": [{"tag": "Fantasy", ...}], ...}
            for group in cached_tags.values():
                if isinstance(group, list):
                    for item in group:
                        if isinstance(item, dict) and item.get("tag"):
                            tag_names.append(str(item["tag"]).lower().strip())
                        elif isinstance(item, str):
                            tag_names.append(item.lower().strip())
        elif isinstance(cached_tags, list):
            for item in cached_tags:
                if isinstance(item, dict) and item.get("tag"):
                    tag_names.append(str(item["tag"]).lower().strip())
                elif isinstance(item, str):
                    tag_names.append(item.lower().strip())

        for tag in tag_names:
            for genre_slug, keywords in SUBJECT_TAGS.items():
                if tag in keywords:
                    return genre_slug
        return None


    def fetch_clean_hardcover_books(per_genre: int = 30) -> tuple[list[dict], list[dict]]:
        """Pull Hardcover's top popular books and classify them by cached_tags."""
        books_rows = []
        author_rows = []
        seen_keys = set()
        counts_by_genre = {g: 0 for g in SUBJECT_TAGS}

        for offset in [0, 200, 400, 600]:
            if all(c >= per_genre for c in counts_by_genre.values()):
                break

            resp = requests.post(
                API_URL,
                headers=HEADERS,
                json={"query": BOOKS_QUERY, "variables": {"limit": 200, "offset": offset}},
                timeout=30,
            )
            resp.raise_for_status()
            payload = resp.json()
            if "errors" in payload:
                raise RuntimeError(f"Hardcover GraphQL error: {payload['errors']}")

            raw_books = payload.get("data", {}).get("books", [])
            if not raw_books:
                break

            for doc in raw_books:
                book_id = str(doc.get("id") or "").strip()
                title = (doc.get("title") or "").strip()
                pub_year = doc.get("release_year")
                users_count = int(doc.get("users_count") or 0)
                pages = int(doc.get("pages") or 320)

                contribs = doc.get("contributions") or []
                authors = [
                    c["author"]["name"].strip()
                    for c in contribs
                    if isinstance(c, dict) and isinstance(c.get("author"), dict) and c["author"].get("name")
                ]

                if not book_id or not title or not authors:
                    continue
                if any(bad in title.lower() for bad in ["bible", "study guide", "summary of", "box set", "omnibus"]):
                    continue

                genre_slug = _extract_genre(doc.get("cached_tags"))
                if not genre_slug or counts_by_genre[genre_slug] >= per_genre:
                    continue

                book_key = f"/books/{book_id}"
                if book_key in seen_keys:
                    continue
                seen_keys.add(book_key)

                phys = doc.get("default_physical_edition") or {}
                raw_isbn = str(phys.get("isbn_13") or "").strip()
                isbn_13 = raw_isbn if (len(raw_isbn) == 13 and raw_isbn.isdigit()) else f"978{int(book_id) % 10_000_000_000:010d}"

                books_rows.append({
                    "book_key": book_key,
                    "title": title,
                    "subject": genre_slug,
                    "first_publish_year": int(pub_year),
                    "edition_count": users_count,
                    "cover_id": str((doc.get("image") or {}).get("url") or ""),
                    "_primary_author": authors[0],
                    "_isbn_13": isbn_13,
                    "_pages": pages if 80 <= pages <= 1200 else 320,
                })

                for idx, a_name in enumerate(authors[:3]):
                    author_rows.append({
                        "book_key": book_key,
                        "author_name": a_name,
                        "author_key": f"/authors/{book_id}-{idx}",
                    })

                counts_by_genre[genre_slug] += 1

            time.sleep(1.05)

        for g, cnt in counts_by_genre.items():
            print(f"Fetched {cnt} clean Hardcover titles for '{g}'")

        return books_rows, author_rows


    def generate_store_tables(books_rows: list[dict], rng: random.Random) -> dict[str, pl.DataFrame]:
        """Generate store inventory, authors, 12-month POS sales, and purchase orders from Hardcover books."""
        # Carry ~70% of fetched Hardcover titles in store (20 per genre = 140 titles);
        # leave the remaining ~30% as "Not in Store (Hardcover)" expansion candidates!
        by_genre: dict[str, list[dict]] = {g: [] for g in SUBJECT_TAGS}
        for b in books_rows:
            by_genre[b["subject"]].append(b)

        carried_books = []
        for g, items in by_genre.items():
            items.sort(key=lambda x: x["edition_count"], reverse=True)
            carried_books.extend(items[:20])

        # 1. books_inventory.csv
        inv_records = []
        for idx, b in enumerate(carried_books):
            genre = b["subject"]
            is_hardcover = b["first_publish_year"] >= 2024 and rng.random() < 0.45
            fmt = "Hardcover" if is_hardcover else "Paperback"
            unit_price = round(rng.choice([27.99, 28.99, 29.99]) if is_hardcover else rng.choice([16.99, 17.99, 18.99, 19.99]), 2)
            cost_price = round(unit_price * 0.55, 2)
            reorder_pt = rng.randint(3, 6)
            # Deliberately give ~25% of titles low stock so reorder alerts are realistic
            stock_on_hand = rng.randint(0, reorder_pt) if rng.random() < 0.25 else rng.randint(reorder_pt + 2, 16)

            inv_records.append({
                "isbn_13": b["_isbn_13"],
                "title": b["title"],
                "author": b["_primary_author"],
                "genre": genre,
                "format": fmt,
                "unit_price": unit_price,
                "publication_year": b["first_publish_year"],
                "publisher": rng.choice(["Tor Books", "Penguin Press", "Ballantine Books", "Atria Books", "Riverhead Books", "Harper"]),
                "page_count": b["_pages"],
                "cost_price": cost_price,
                "stock_on_hand": stock_on_hand,
                "reorder_point": reorder_pt,
                "shelf_location": f"{SHELF_PREFIX[genre]}-{rng.choice(['A1', 'A2', 'B1', 'B2'])}",
                "days_since_last_sale": rng.randint(1, 45),
            })

        inv_df = pl.DataFrame(inv_records)

        # 2. authors.csv
        author_summary = (
            inv_df.group_by("author")
            .agg([
                pl.col("genre").mode().first().alias("primary_genre"),
                pl.len().alias("titles_in_store"),
            ])
            .with_row_index("author_idx", offset=1)
            .with_columns(
                pl.format("AUTH-{}", pl.col("author_idx").cast(pl.Utf8).str.zfill(4)).alias("author_id")
            )
            .select(["author_id", pl.col("author").alias("author_name"), "primary_genre", "titles_in_store"])
        )

        # 3. store_sales-v3.csv (Trailing 365 days ending today, weighted by Hardcover demand + seasonality)
        end_date = date.today()
        start_date = end_date - timedelta(days=364)
        sales_records = []
        order_counter = 10001

        # Weight each carried book by sqrt(Hardcover users_count) so popular books sell faster
        base_weights = [max(1.0, (b["edition_count"] ** 0.5)) for b in carried_books]

        for day_offset in range(365):
            current_day = start_date + timedelta(days=day_offset)
            month = current_day.month
            is_weekend = current_day.weekday() >= 5
            daily_orders = rng.randint(6, 12) if is_weekend else rng.randint(3, 8)

            # Adjust weights for seasonal month
            day_weights = [
                w * SEASONAL_WEIGHTS.get(b["subject"], {}).get(month, 1.0)
                for w, b in zip(base_weights, carried_books)
            ]

            for _ in range(daily_orders):
                order_id = f"ORD-{order_counter}"
                order_counter += 1
                channel = rng.choices(["In-Store POS", "Online Pickup"], weights=[0.82, 0.18])[0]
                basket_size = rng.choices([1, 2, 3], weights=[0.68, 0.24, 0.08])[0]
                chosen_indices = rng.choices(range(len(inv_records)), weights=day_weights, k=basket_size)

                for idx in set(chosen_indices):
                    item = inv_records[idx]
                    qty = rng.choices([1, 2], weights=[0.9, 0.1])[0]
                    sales_records.append({
                        "order_id": order_id,
                        "order_date": current_day.isoformat(),
                        "channel": channel,
                        "isbn_13": item["isbn_13"],
                        "title": item["title"],
                        "author": item["author"],
                        "genre": item["genre"],
                        "quantity": qty,
                        "unit_price": item["unit_price"],
                        "line_subtotal": round(qty * item["unit_price"], 2),
                    })

        sales_df = pl.DataFrame(sales_records)

        # 4. purchase_orders.csv (Open & recent restock POs for low-stock / fast-selling items)
        sales_by_isbn = (
            sales_df.group_by("isbn_13")
            .agg(pl.col("quantity").sum().alias("units_sold_12m"))
        )
        po_candidates = (
            inv_df.join(sales_by_isbn, on="isbn_13", how="left")
            .fill_null(0)
            .filter((pl.col("stock_on_hand") <= pl.col("reorder_point") + 1) | (pl.col("units_sold_12m") >= 25))
            .head(30)
        )

        po_records = []
        for idx, row in enumerate(po_candidates.iter_rows(named=True), start=1):
            status = "Open" if row["stock_on_hand"] <= row["reorder_point"] else rng.choice(["Received", "In Transit"])
            order_dt = end_date - timedelta(days=rng.randint(2, 25))
            qty_ordered = rng.choice([6, 8, 10, 12])
            po_records.append({
                "po_id": f"PO-2026-{idx:04d}",
                "order_date": order_dt.isoformat(),
                "expected_date": (order_dt + timedelta(days=rng.randint(5, 14))).isoformat(),
                "status": status,
                "distributor": rng.choice(["Ingram Book Group", "Baker & Taylor", "Penguin Random House Direct"]),
                "isbn_13": row["isbn_13"],
                "title": row["title"],
                "genre": row["genre"],
                "quantity_ordered": qty_ordered,
                "unit_cost": row["cost_price"],
                "total_cost": round(qty_ordered * row["cost_price"], 2),
            })

        po_df = pl.DataFrame(po_records)

        # Clean Hardcover books & book_authors DataFrames matching db/build.py schema
        hc_books_df = pl.DataFrame([
            {k: v for k, v in b.items() if not k.startswith("_")}
            for b in books_rows
        ])

        return {
            "books": hc_books_df,
            "books_inventory": inv_df,
            "authors": author_summary,
            "store_sales-v3": sales_df,
            "purchase_orders": po_df,
        }


    def main() -> None:
        rng = random.Random(42)
        data_dir = Path(__file__).parent / "data"
        data_dir.mkdir(parents=True, exist_ok=True)

        books_rows, author_rows = fetch_clean_hardcover_books(per_genre=30)
        tables = generate_store_tables(books_rows, rng)

        tables["books"].write_csv(data_dir / "books.csv")
        pl.DataFrame(author_rows).write_csv(data_dir / "book_authors.csv")
        tables["books_inventory"].write_csv(data_dir / "books_inventory.csv")
        tables["authors"].write_csv(data_dir / "authors.csv")
        tables["store_sales-v3"].write_csv(data_dir / "store_sales-v3.csv")
        tables["purchase_orders"].write_csv(data_dir / "purchase_orders.csv")

        print("\nSaved all 6 CSVs to db/data/:")
        for name, df in tables.items():
            print(f"  - {name}.csv ({len(df)} rows)")


    if __name__ == "__main__":
        main()
    return


@app.cell
def _(mo):
    _df = mo.sql(
        f"""
        con.sql(\"""
        SELECT hc.title AS hc_title, inv.title AS inv_title
        FROM books hc
        FULL OUTER JOIN books_inventory inv
          ON LOWER(TRIM(hc.title)) = LOWER(TRIM(inv.title))
        WHERE hc.title IS NULL OR inv.title IS NULL;
        \""").pl()NULL OR inv.title IS NULL;
        """
    )
    return


@app.cell
def _():
    import marimo as mo

    return (mo,)


if __name__ == "__main__":
    app.run()
