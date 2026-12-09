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
    return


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
    return


if __name__ == "__main__":
    app.run()
