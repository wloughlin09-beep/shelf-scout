import marimo

__generated_with = "0.25.1"
app = marimo.App(width="medium")


@app.cell
def _():
    # Cell 1: Imports & Target Database Path
    import marimo as mo
    import duckdb
    import polars as pl

    db_path = str(mo.notebook_dir() / "database.duckdb")
    con = duckdb.connect(db_path)
    return con, mo, pl


@app.cell
def _(con):
    # Cell 2: Create Hardcover / External Book Tables
    con.execute("""
        DROP TABLE IF EXISTS book_authors;
        DROP TABLE IF EXISTS books;

        CREATE TABLE books (
            book_key            VARCHAR NOT NULL,
            title               VARCHAR NOT NULL,
            subject             VARCHAR NOT NULL,
            first_publish_year  INTEGER,
            edition_count       INTEGER,
            cover_id            VARCHAR,
            PRIMARY KEY (book_key, subject)
        );

        CREATE TABLE book_authors (
            book_key     VARCHAR NOT NULL,
            author_name  VARCHAR,
            author_key   VARCHAR
        );
    """)
    return


@app.cell
def _(mo):
    import os
    print(os.listdir(mo.notebook_dir().parent))
    return


@app.cell
def _(con, mo, pl):
    # Cell 3: Load All 6 Tables (Hardcover Books + Store Inventory & POS CSVs)
    _data_dir = mo.notebook_dir() / "data"

    _books = pl.read_csv(_data_dir / "books.csv")
    _book_authors = pl.read_csv(_data_dir / "book_authors.csv")

    con.register("_books_view", _books)
    con.register("_book_authors_view", _book_authors)

    con.sql("INSERT INTO books SELECT * FROM _books_view")
    con.sql("INSERT INTO book_authors SELECT * FROM _book_authors_view")

    # Load the 4 store inventory, POS sales, authors, and purchase order CSVs
    con.sql(f"CREATE OR REPLACE TABLE books_inventory AS SELECT * FROM read_csv_auto('{_data_dir}/books_inventory.csv')")
    con.sql(f"CREATE OR REPLACE TABLE store_sales AS SELECT * FROM read_csv_auto('{_data_dir}/store_sales-v3.csv')")
    con.sql(f"CREATE OR REPLACE TABLE authors AS SELECT * FROM read_csv_auto('{_data_dir}/authors.csv')")
    con.sql(f"CREATE OR REPLACE TABLE purchase_orders AS SELECT * FROM read_csv_auto('{_data_dir}/purchase_orders.csv')")

    print("Built tables:", con.sql("SHOW TABLES").fetchall())
    con.close()
    return


@app.cell
def _(con):
    con.sql("SELECT COUNT(*) FROM books")
    return


@app.cell
def _(book_authors, books, con, mo):
    _df = mo.sql(
        f"""
        SELECT b.title, b.subject, b.first_publish_year, a.author_name
        FROM books b
        JOIN book_authors a ON a.book_key = b.book_key
        ORDER BY b.first_publish_year DESC
        LIMIT 10
        """,
        engine=con
    )
    return


if __name__ == "__main__":
    app.run()
