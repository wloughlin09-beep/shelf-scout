import marimo

__generated_with = "0.25.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import duckdb
    import polars as pl

    return (mo,)


@app.cell
def _(mo):
    database = mo.notebook_dir() / "database.duckdb"
    return


@app.cell
def _():
    """Fetch real book data from the Open Library Subjects API
    and save it to CSV files in db/data/."""

    import csv
    import os
    import time
    import requests

    SUBJECTS = ["mystery", "science_fiction", "fantasy", "romance",
                "history", "business", "biography"]
    LIMIT = 200  # how many books to request per subject


    def fetch_subject(subject):
        """Call the API for one subject and return its list of books."""
        url = f"https://openlibrary.org/subjects/{subject}.json?limit={LIMIT}"
        response = requests.get(url)
        response.raise_for_status()
        data = response.json()
        return data["works"]


    def write_csv(path, rows, fieldnames):
        """Write a list of dictionaries to a CSV file."""
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)


    def main():
        os.makedirs("db/data", exist_ok=True)

        book_rows = []
        author_rows = []
        skipped = 0

        for subject in SUBJECTS:
            works = fetch_subject(subject)
            print(f"{subject}: {len(works)} books fetched")

            for work in works:
                book_key = work.get("key")
                title = work.get("title")

                if book_key is None or title is None:
                    skipped += 1
                    continue

                book_rows.append({
                    "book_key": book_key,
                    "title": title,
                    "subject": subject,
                    "first_publish_year": work.get("first_publish_year"),
                    "edition_count": work.get("edition_count"),
                    "cover_id": work.get("cover_id"),
                })

                for author in work.get("authors", []):
                    author_rows.append({
                        "book_key": book_key,
                        "author_name": author.get("name"),
                        "author_key": author.get("key"),
                    })

            time.sleep(1)  # pause between requests, to be polite to the API

        write_csv("db/data/books.csv", book_rows,
                  ["book_key", "title", "subject", "first_publish_year",
                   "edition_count", "cover_id"])
        write_csv("db/data/book_authors.csv", author_rows,
                  ["book_key", "author_name", "author_key"])

        print(f"Saved {len(book_rows)} books and {len(author_rows)} author rows.")
        print(f"Skipped {skipped} books that had no key or no title.")


    if __name__ == "__main__":
        main()
    return


app._unparsable_cell(
    r"""
    DROP TABLE IF EXISTS book_authors;
    DROP TABLE IF EXISTS books;

    CREATE TABLE books (
        book_key             VARCHAR NOT NULL,
        title                VARCHAR NOT NULL,
        subject              VARCHAR NOT NULL,
        first_publish_year   INTEGER,
        edition_count        INTEGER,
        cover_id             VARCHAR,
        PRIMARY KEY (book_key, subject)
    );

    CREATE TABLE book_authors (
        book_key      VARCHAR NOT NULL,
        author_name   VARCHAR,
        author_key    VARCHAR
    );
    """,
    name="_"
)


if __name__ == "__main__":
    app.run()
