# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "altair>=6.4.0",
#     "duckdb>=2.0.1",
#     "marimo>=0.23.11",
#     "polars>=2.2.0",
#     "python-dotenv>=1.2.4",
#     "requests>=2.34.2",
# ]
# ///

import marimo

__generated_with = "0.25.1"
app = marimo.App(width="medium")


@app.cell
def _():
    import os
    import marimo as mo
    from dotenv import load_dotenv

    load_dotenv()

    # Only print which keys exist, never their values
    _env_keys = [k for k in os.environ.keys() if "KEY" in k.upper() or "OPENROUTER" in k.upper()]
    print(_env_keys)
    return mo, os


@app.cell
def _(mo):

    import duckdb
    import requests
    import json
    import polars as pl
    import altair as alt

    db_path = str(mo.notebook_dir() / "db" / "database.duckdb")
    con = duckdb.connect(db_path, read_only=True)
    valid_subjects = ["mystery", "science_fiction", "fantasy", "romance", "history", "business", "biography"]
    return alt, con, json, requests, valid_subjects


@app.cell
def _(mo):
    query_form = (
        mo.ui.text(
            label="What are you looking to stock?",
            placeholder="e.g., classic mystery books from before 1990 with lots of editions",
            full_width=True,
        )
        .form(submit_button_label="Search Inventory & Open Library")
    )
    query_form
    return (query_form,)


@app.cell
def _(con, json, mo, os, query_form, requests, valid_subjects):
    mo.stop(not query_form.value, mo.md("*Enter an inventory question above and click **Search Inventory & Open Library**.*"))

    # 1. Summarize store sales & inventory health to inform the AI's recommendation
    genre_perf = con.sql("""
        SELECT 
            i.genre,
            COUNT(DISTINCT i.isbn_13) AS titles_carried,
            SUM(i.stock_on_hand) AS total_stock,
            SUM(CASE WHEN i.stock_on_hand <= i.reorder_point + 1 THEN 1 ELSE 0 END) AS low_stock_titles,
            COALESCE(SUM(s.quantity), 0) AS units_sold_12m,
            ROUND(COALESCE(SUM(s.line_subtotal), 0), 2) AS revenue_12m
        FROM books_inventory i
        LEFT JOIN store_sales s ON i.isbn_13 = s.isbn_13
        GROUP BY i.genre
        ORDER BY units_sold_12m DESC
    """).pl()

    top_books = con.sql("""
        SELECT title, author, genre, SUM(quantity) AS units_sold
        FROM store_sales
        GROUP BY title, author, genre
        ORDER BY units_sold DESC
        LIMIT 8
    """).pl()

    store_context = (
        f"Store 12-Month Genre Performance:\n{genre_perf.to_dicts()}\n\n"
        f"Top 8 Best-Selling Store Titles:\n{top_books.to_dicts()}"
    )

    system_prompt = f"""
    You are an inventory buyer assistant for an independent bookstore.
    Use the store's real sales and inventory summary below to influence your recommendations—especially when the user asks open-ended questions like "what should I stock?" or "what's selling well?".

    {store_context}

    Translate the user's request into JSON SQL filter parameters. Return ONLY valid JSON with these exact keys:
    - "genre": one of {valid_subjects} or null (if unspecified, pick the strongest performing genre from the store data that fits their prompt, or null for all genres)
    - "min_year": integer publication year or null
    - "max_year": integer publication year or null
    - "min_editions": integer minimum Open Library edition count (default 10 if looking for proven demand, or null)
    - "stock_mode": one of:
        - "new_to_stock" (Open Library titles NOT currently in books_inventory—best for expanding a strong genre)
        - "restock_existing" (titles already in books_inventory, sorted by store sales velocity & low stock)
        - "all" (combine both Open Library candidates and existing store catalog)
    - "reasoning": 1-2 sentences referencing actual store sales/stock numbers to explain why you chose these filters.
    """

    response = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}",
            "Content-Type": "application/json",
        },
        json={
            "model": "deepseek/deepseek-v4.1-flash-1017",
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": query_form.value},
            ],
        },
        timeout=30,
    )
    response.raise_for_status()
    filters = json.loads(response.json()["choices"][0]["message"]["content"])

    mo.callout(
        mo.md(f"**AI Buyer Recommendation:** {filters.get('reasoning', '')}\n\n`{filters}`"),
        kind="info",
    )
    return filters, genre_perf


@app.cell
def _(alt, con, filters, mo):
    genre_val = filters.get("genre")
    min_year = filters.get("min_year")
    max_year = filters.get("max_year")
    min_editions = filters.get("min_editions") or 1
    stock_mode = filters.get("stock_mode", "all")

    sql = """
    WITH ol_books AS (
        SELECT
            b.book_key,
            b.title,
            b.subject AS genre,
            b.first_publish_year,
            b.edition_count,
            STRING_AGG(DISTINCT ba.author_name, ', ') AS author
        FROM books b
        LEFT JOIN book_authors ba ON b.book_key = ba.book_key
        GROUP BY b.book_key, b.title, b.subject, b.first_publish_year, b.edition_count
    ),
    sales_summary AS (
        SELECT
            isbn_13,
            SUM(quantity) AS units_sold_12m,
            ROUND(SUM(line_subtotal), 2) AS revenue_12m
        FROM store_sales
        GROUP BY isbn_13
    )
    SELECT
        COALESCE(inv.title, ol.title) AS title,
        COALESCE(inv.author, ol.author) AS author,
        COALESCE(inv.genre, ol.genre) AS genre,
        COALESCE(inv.publication_year, ol.first_publish_year) AS pub_year,
        COALESCE(ol.edition_count, inv.openlibrary_edition_count) AS ol_editions,
        COALESCE(inv.stock_on_hand, 0) AS stock_on_hand,
        COALESCE(s.units_sold_12m, 0) AS units_sold_12m,
        COALESCE(s.revenue_12m, 0.0) AS revenue_12m,
        CASE
            WHEN inv.isbn_13 IS NULL THEN 'Not in Store (Open Library)'
            WHEN inv.stock_on_hand <= inv.reorder_point + 1 THEN 'Low Stock - Reorder'
            ELSE 'In Stock'
        END AS status
    FROM ol_books ol
    FULL OUTER JOIN books_inventory inv
        ON LOWER(TRIM(ol.title)) = LOWER(TRIM(inv.title))
    LEFT JOIN sales_summary s
        ON inv.isbn_13 = s.isbn_13
    WHERE (? IS NULL OR COALESCE(inv.genre, ol.genre) = ?)
      AND (? IS NULL OR COALESCE(inv.publication_year, ol.first_publish_year) >= ?)
      AND (? IS NULL OR COALESCE(inv.publication_year, ol.first_publish_year) <= ?)
      AND COALESCE(ol.edition_count, inv.openlibrary_edition_count, 0) >= ?
      AND (
          ? = 'all'
          OR (? = 'new_to_stock' AND inv.isbn_13 IS NULL)
          OR (? = 'restock_existing' AND inv.isbn_13 IS NOT NULL)
      )
    ORDER BY units_sold_12m DESC, ol_editions DESC
    LIMIT 25
    """

    params = [
        genre_val, genre_val,
        min_year, min_year,
        max_year, max_year,
        min_editions,
        stock_mode, stock_mode, stock_mode,
    ]

    results_df = con.sql(sql, params=params).pl()

    chart = (
        alt.Chart(results_df.head(12))
        .mark_bar()
        .encode(
            x=alt.X("ol_editions:Q", title="Open Library Edition Count (Global Demand)"),
            y=alt.Y("title:N", sort="-x", title="Book Title"),
            color=alt.Color("status:N", title="Store Inventory Status"),
            tooltip=["title", "author", "genre", "pub_year", "ol_editions", "stock_on_hand", "units_sold_12m", "status"],
        )
        .properties(title="Recommended Titles: Global Editions vs. Store Status", width=600, height=350)
    )

    mo.vstack([
        mo.md(f"### Recommended Titles ({len(results_df)} matches)"),
        mo.ui.altair_chart(chart),
        mo.ui.table(results_df),
    ])
    return (results_df,)


@app.cell
def _(genre_perf, json, mo, os, query_form, requests, results_df):
    # Cell 5: AI Specific Book Pick grounded in the SQL query results
    mo.stop(results_df.is_empty(), mo.md("*No matching titles found to recommend—try broadening your request.*"))

    candidates = results_df.head(15).to_dicts()

    pick_prompt = f"""
    You are a senior book buyer for an independent bookstore.
    The owner asked: "{query_form.value}"

    Here is the store's 12-month genre performance:
    {genre_perf.to_dicts()}

    Here are the exact matching titles returned from our database (Open Library + Store Inventory/POS):
    {json.dumps(candidates, indent=2)}

    Pick the SINGLE best specific book from the list above for the owner to order or feature right now, plus one strong runner-up.
    Rules:
    - You MUST only recommend titles present in the JSON list above.
    - Cite the exact numbers from the data (Open Library edition count, publication year, current stock on hand, or 12-month units sold).
    - Suggest a recommended order quantity (e.g., 4–8 copies) and a brief merchandising tip (e.g., staff pick table, front-of-store display).
    - Format cleanly in short Markdown bullet points.
    """

    pick_resp = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY'].strip()}",
            "Content-Type": "application/json",
        },
        json={
            "model": "deepseek/deepseek-v4.1-flash-1017",
            "messages": [
                {"role": "user", "content": pick_prompt},
            ],
        },
        timeout=30,
    )
    if not pick_resp.ok:
        raise RuntimeError(f"OpenRouter error {pick_resp.status_code}: {pick_resp.text}")

    ai_book_pick = pick_resp.json()["choices"][0]["message"]["content"]

    mo.callout(
        mo.md(f"### Top Buyer Pick from Matching Results\n\n{ai_book_pick}"),
        kind="success",
    )
    return


if __name__ == "__main__":
    app.run()
