import marimo

__generated_with = "0.25.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import polars as pl
    from dotenv import load_dotenv
    load_dotenv()
    return (mo,)


@app.cell
def _(mo):
    database = mo.notebook_dir() / "database.duckdb"
    return (database,)


@app.cell
def _():
    import os
    import time
    import requests
    import duckdb
    from pathlib import Path


    API_URL = "https://api.hardcover.app/v1/graphql"
    HEADERS = {
        "Authorization": f"Bearer {os.environ['HARDCOVER_API_KEY'].strip()}",
        "Content-Type": "application/json",
        "User-Agent": "shelf-scout-bookstore-app/1.0",
    }

    # Map your 7 store genres to Hardcover tag/genre search terms
    GENRES = {
        "mystery": "Mystery",
        "science_fiction": "Science Fiction",
        "fantasy": "Fantasy",
        "romance": "Romance",
        "history": "History",
        "business": "Business",
        "biography": "Biography",
    }

    QUERY = """
    query BooksByGenre($genre: String!, $limit: Int!) {
      books(
        where: {
          cached_tags: { _contains: { Genre: [{ tag: $genre }] } }
          users_count: { _gte: 50 }
        }
        order_by: { users_count: desc }
        limit: $limit
      ) {
        id
        slug
        title
        release_year
        users_count
        rating
        ratings_count
        cached_contributors
      }
    }
    """

    def fetch_genre(genre_slug: str, tag_label: str, limit: int = 100) -> tuple[list[dict], list[dict]]:
        resp = requests.post(
            API_URL,
            headers=HEADERS,
            json={"query": QUERY, "variables": {"genre": tag_label, "limit": limit}},
            timeout=30,
        )
        if not resp.ok:
            raise RuntimeError(f"Hardcover HTTP {resp.status_code}: {resp.text}")
        payload = resp.json()
        if "errors" in payload:
            raise RuntimeError(f"GraphQL error for {tag_label}: {payload['errors']}")

        books_rows = []
        authors_rows = []

        for b in payload["data"]["books"]:
            book_key = f"/hardcover/{b['id']}"
            # Use users_count (active Hardcover readers) in edition_count so existing SQL queries work seamlessly
            books_rows.append({
                "book_key": book_key,
                "title": b["title"],
                "subject": genre_slug,
                "first_publish_year": b.get("release_year"),
                "edition_count": b.get("users_count") or 0,
                "cover_id": b.get("slug"),
            })

            contributors = b.get("cached_contributors") or []
            for idx, c in enumerate(contributors):
                author_obj = c.get("author") or {}
                name = author_obj.get("name")
                if name:
                    authors_rows.append({
                        "book_key": book_key,
                        "author_name": name,
                        "author_key": f"/hardcover/author/{author_obj.get('id', idx)}",
                    })

        return books_rows, authors_rows


    def main() -> None:
        all_books = []
        all_authors = []

        for slug, tag_label in GENRES.items():
            print(f"Fetching {slug} ({tag_label})...")
            b_rows, a_rows = fetch_genre(slug, tag_label, limit=100)
            all_books.extend(b_rows)
            all_authors.extend(a_rows)
            time.sleep(1.1)  # Stay well within 60 req/min rate limit

        db_path = Path(__file__).parent / "database.duckdb"
        con = duckdb.connect(str(db_path))

        con.execute("DROP TABLE IF EXISTS books")
        con.execute("DROP TABLE IF EXISTS book_authors")

        con.execute("""
            CREATE TABLE books (
                book_key VARCHAR,
                title VARCHAR,
                subject VARCHAR,
                first_publish_year INTEGER,
                edition_count INTEGER,
                cover_id VARCHAR,
                PRIMARY KEY (book_key, subject)
            )
        """)
        con.execute("""
            CREATE TABLE book_authors (
                book_key VARCHAR,
                author_name VARCHAR,
                author_key VARCHAR
            )
        """)

        con.executemany(
            "INSERT OR IGNORE INTO books VALUES (?, ?, ?, ?, ?, ?)",
            [(r["book_key"], r["title"], r["subject"], r["first_publish_year"], r["edition_count"], r["cover_id"]) for r in all_books],
        )
        con.executemany(
            "INSERT INTO book_authors VALUES (?, ?, ?)",
            [(r["book_key"], r["author_name"], r["author_key"]) for r in all_authors],
        )

        print(f"Loaded {con.sql('SELECT COUNT(*) FROM books').fetchall()[0][0]} books and {con.sql('SELECT COUNT(*) FROM book_authors').fetchall()[0][0]} author links.")
        con.close()


    if __name__ == "__main__":
        main()
    return (duckdb,)


@app.function
def sync_hardcover_genres():
    import os
    import time
    import requests
    import polars as pl
    import duckdb
    from pathlib import Path
    from dotenv import load_dotenv

    load_dotenv()

    API_URL = "https://api.hardcover.app/v1/graphql"
    HEADERS = {
        "Authorization": f"Bearer {os.environ['HARDCOVER_API_KEY'].strip()}",
        "Content-Type": "application/json",
        "User-Agent": "shelf-scout-bookstore-app/1.0",
    }

    # Map Hardcover genre tags to your normalized database slugs
    HARDCOVER_TAG_MAP = {
        "mystery": "mystery",
        "thriller": "mystery",
        "crime": "mystery",
        "suspense": "mystery",
        "science fiction": "science_fiction",
        "sci-fi": "science_fiction",
        "dystopian": "science_fiction",
        "fantasy": "fantasy",
        "romantasy": "fantasy",
        "romance": "romance",
        "history": "history",
        "historical": "history",
        "business": "business",
        "economics": "business",
        "finance": "business",
        "self-help": "business",
        "psychology": "business",
        "biography": "biography",
        "memoir": "biography",
        "autobiography": "biography",
    }

    SEARCH_QUERY = """
    query LookupBook($q: String!) {
      search(query: $q, query_type: "Book", per_page: 3) {
        results
      }
    }
    """

    def resolve_hardcover_genre(title: str, author: str, current_genre: str) -> str:
        resp = requests.post(
            API_URL,
            headers=HEADERS,
            json={"query": SEARCH_QUERY, "variables": {"q": f"{title} {author}"}},
            timeout=30,
        )
        if not resp.ok:
            return current_genre

        hits = (
            resp.json()
            .get("data", {})
            .get("search", {})
            .get("results", {})
            .get("hits", [])
        )
        if not hits:
            return current_genre

        doc = hits[0].get("document", {})
        genres = [g.lower().strip() for g in (doc.get("genres") or [])]

        for tag in genres:
            if tag in HARDCOVER_TAG_MAP:
                return HARDCOVER_TAG_MAP[tag]
        return current_genre


    def main() -> None:
        base_dir = Path(__file__).parent
        data_dir = base_dir / "data"

        inv_path = data_dir / "books_inventory.csv"
        sales_path = data_dir / "store_sales-v3.csv"
        authors_path = data_dir / "authors.csv"

        inv_df = pl.read_csv(inv_path, schema_overrides={"isbn_13": pl.Utf8})
        sales_df = pl.read_csv(sales_path, schema_overrides={"isbn_13": pl.Utf8})
        authors_df = pl.read_csv(authors_path)

        isbn_to_genre = {}
        updates = []

        for row in inv_df.iter_rows(named=True):
            new_genre = resolve_hardcover_genre(row["title"], row["author"], row["genre"])
            isbn_to_genre[row["isbn_13"]] = new_genre
            if new_genre != row["genre"]:
                updates.append((row["title"], row["genre"], new_genre))
            time.sleep(1.05)  # Respect Hardcover's 60 req/min rate limit

        print(f"Updated {len(updates)} of {len(inv_df)} titles to match Hardcover:")
        for title, old_g, new_g in updates:
            print(f"  - {title}: {old_g} -> {new_g}")

        # Update books_inventory.csv
        inv_df = inv_df.with_columns(
            pl.col("isbn_13").replace(isbn_to_genre).alias("genre")
        )
        inv_df.write_csv(inv_path)

        # Update store_sales-v3.csv (handles either 'genre' or 'category' column name)
        sales_genre_col = "genre" if "genre" in sales_df.columns else "category"
        if sales_genre_col in sales_df.columns:
            sales_df = sales_df.with_columns(
                pl.col("isbn_13").replace(isbn_to_genre).alias(sales_genre_col)
            )
            sales_df.write_csv(sales_path)

        # Update authors.csv primary_genre from the updated inventory
        author_primary = (
            inv_df.group_by("author")
            .agg(pl.col("genre").mode().first().alias("new_primary_genre"))
        )
        authors_df = (
            authors_df.join(author_primary, left_on="author_name", right_on="author", how="left")
            .with_columns(
                pl.coalesce(["new_primary_genre", "primary_genre"]).alias("primary_genre")
            )
            .drop("new_primary_genre")
        )
        authors_df.write_csv(authors_path)

        # Refresh DuckDB tables so shelf-scout.py immediately reflects the synced genres
        con = duckdb.connect(str(base_dir / "database.duckdb"))
        con.sql(f"CREATE OR REPLACE TABLE books_inventory AS SELECT * FROM read_csv_auto('{inv_path}')")
        con.sql(f"CREATE OR REPLACE TABLE store_sales AS SELECT * FROM read_csv_auto('{sales_path}')")
        con.sql(f"CREATE OR REPLACE TABLE authors AS SELECT * FROM read_csv_auto('{authors_path}')")
        con.close()
        print("Database tables refreshed.")


    main()


@app.cell
def _(database, duckdb, mo):
    with duckdb.connect(str(database), read_only=True) as con:
        breakdown = con.sql("""
            SELECT 
                genre, 
                COUNT(*) AS unique_titles, 
                SUM(stock_on_hand) AS total_copies
            FROM books_inventory
            GROUP BY genre
            ORDER BY unique_titles DESC
        """).pl()

        samples = con.sql("""
            SELECT DISTINCT 
                i.isbn_13, 
                i.title, 
                i.genre AS inventory_genre, 
                s.genre AS sales_genre
            FROM books_inventory i
            LEFT JOIN store_sales s ON i.isbn_13 = s.isbn_13
            WHERE i.genre IS NULL 
               OR i.genre != s.genre 
               OR i.title ILIKE '%Pride and Prejudice%' 
               OR i.title ILIKE '%Gatsby%'
            LIMIT 20
        """).pl()

    mo.vstack([
        mo.md("### Inventory Genre Breakdown"),
        breakdown,
        mo.md("### Sample Titles & Synced Genres"),
        samples
    ])
    return


if __name__ == "__main__":
    app.run()
