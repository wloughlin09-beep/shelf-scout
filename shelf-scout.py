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
    # Cell 3: Search Form Input + Sales Window Selector
    time_window_ui = mo.ui.dropdown(
        options={
            "Last 30 Days": 30,
            "Last 90 Days (Quarter)": 90,
            "Last 6 Months": 180,
            "Full 12 Months": 365,
        },
        value="Full 12 Months",
        label="Sales Lookback Window:",
    )

    query_form = (
        mo.ui.text(
            label="What are you looking to stock?",
            placeholder="e.g., What should I stock next based on the last month's sales?",
            full_width=True,
        )
        .form(submit_button_label="Search Inventory & Hardcover")
    )

    mo.hstack([time_window_ui, query_form], widths=[1, 3], align="end")
    return query_form, time_window_ui


@app.cell
def _(con, json, mo, os, query_form, requests, time_window_ui, valid_subjects):
    mo.stop(not query_form.value, mo.md("*Enter an inventory question above and click **Search Inventory & Hardcover**.*"))

    # Detect if the user's prompt specifies a timeframe; otherwise use the dropdown
    prompt_lower = query_form.value.lower()
    if any(k in prompt_lower for k in ["last month", "past month", "30 days", "this month"]):
        lookback_days = 30
    elif any(k in prompt_lower for k in ["last quarter", "past quarter", "90 days", "3 months"]):
        lookback_days = 90
    elif any(k in prompt_lower for k in ["6 months", "half year", "180 days"]):
        lookback_days = 180
    else:
        lookback_days = time_window_ui.value

    with con.cursor() as cur:
        genre_perf = cur.sql(f"""
            WITH bounds AS (
                SELECT MAX(CAST(order_date AS DATE)) AS max_date FROM store_sales
            ),
            filtered_sales AS (
                SELECT s.*
                FROM store_sales s, bounds b
                WHERE CAST(s.order_date AS DATE) > b.max_date - INTERVAL '{lookback_days} days'
            )
            SELECT 
                i.genre,
                COUNT(DISTINCT i.isbn_13) AS titles_carried,
                SUM(i.stock_on_hand) AS total_stock,
                SUM(CASE WHEN i.stock_on_hand <= i.reorder_point + 1 THEN 1 ELSE 0 END) AS low_stock_titles,
                COALESCE(SUM(s.quantity), 0) AS units_sold,
                ROUND(COALESCE(SUM(s.line_subtotal), 0), 2) AS revenue
            FROM books_inventory i
            LEFT JOIN filtered_sales s ON i.isbn_13 = s.isbn_13
            GROUP BY i.genre
            ORDER BY units_sold DESC
        """).pl()

        top_books = cur.sql(f"""
            WITH bounds AS (
                SELECT MAX(CAST(order_date AS DATE)) AS max_date FROM store_sales
            )
            SELECT s.title, s.author, s.genre, SUM(s.quantity) AS units_sold
            FROM store_sales s, bounds b
            WHERE CAST(s.order_date AS DATE) > b.max_date - INTERVAL '{lookback_days} days'
            GROUP BY s.title, s.author, s.genre
            ORDER BY units_sold DESC
            LIMIT 8
        """).pl()

    store_context = (
        f"Active Sales Window: Trailing {lookback_days} days\n"
        f"Store Genre Performance (Trailing {lookback_days} Days):\n{genre_perf.to_dicts()}\n\n"
        f"Top 8 Best-Selling Store Titles (Trailing {lookback_days} Days):\n{top_books.to_dicts()}"
    )

    system_prompt = f"""
    You are an inventory buyer assistant for an independent bookstore.
    Use the store's real sales and inventory summary for the trailing {lookback_days} days below to influence your recommendations.

    {store_context}

    Translate the user's request into JSON SQL filter parameters. Return ONLY valid JSON with these exact keys:
    - "genre": one of {valid_subjects} or null (if unspecified, pick the strongest performing genre from the trailing {lookback_days}-day store data that fits their prompt, or null for all genres)
    - "min_year": integer publication year or null
    - "max_year": integer publication year or null
    - "min_readers": integer minimum Hardcover reader count (default 500 if looking for proven reader demand, or null)
    - "stock_mode": one of:
        - "new_to_stock" (Hardcover titles NOT currently in books_inventory—best for expanding a strong genre)
        - "restock_existing" (titles already in books_inventory, sorted by store sales velocity & low stock)
        - "all" (combine both Hardcover candidates and existing store catalog)
    - "reasoning": 1-2 sentences referencing the actual trailing {lookback_days}-day store sales/stock numbers to explain why you chose these filters.
    """

    response = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY'].strip()}",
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
    if not response.ok:
        raise RuntimeError(f"OpenRouter error {response.status_code}: {response.text}")

    raw_content = response.json()["choices"][0]["message"]["content"].strip()
    if raw_content.startswith("```"):
        raw_content = raw_content.strip("`").removeprefix("json").strip()

    filters = json.loads(raw_content)

    mo.callout(
        mo.md(f"**AI Buyer Recommendation (Trailing {lookback_days} Days):** {filters.get('reasoning', '')}\n\n`{filters}`"),
        kind="info",
    )
    return filters, genre_perf, lookback_days


@app.cell
def _(alt, con, filters, mo, time_window_ui):
    genre_val = filters.get("genre")
    min_year = filters.get("min_year")
    max_year = filters.get("max_year")
    min_readers = filters.get("min_readers") or 1
    stock_mode = filters.get("stock_mode", "all")
    lookback_days = int(time_window_ui.value)

    sql = f"""
    WITH hc_books AS (
        SELECT
            b.book_key,
            b.title,
            b.subject AS genre,
            b.first_publish_year,
            b.edition_count AS hc_users_count,
            STRING_AGG(DISTINCT ba.author_name, ', ') AS author
        FROM books b
        LEFT JOIN book_authors ba ON b.book_key = ba.book_key
        GROUP BY b.book_key, b.title, b.subject, b.first_publish_year, b.edition_count
    ),
    bounds AS (
        SELECT MAX(CAST(order_date AS DATE)) AS max_date FROM store_sales
    ),
    sales_summary AS (
        SELECT
            s.isbn_13,
            SUM(s.quantity) AS units_sold_period,
            ROUND(SUM(s.line_subtotal), 2) AS revenue_period
        FROM store_sales s, bounds b
        WHERE CAST(s.order_date AS DATE) > b.max_date - INTERVAL '{lookback_days} days'
        GROUP BY s.isbn_13
    )
    SELECT
        COALESCE(inv.title, hc.title) AS title,
        COALESCE(inv.author, hc.author) AS author,
        COALESCE(inv.genre, hc.genre) AS genre,
        COALESCE(inv.publication_year, hc.first_publish_year) AS pub_year,
        COALESCE(hc.hc_users_count, 0) AS hc_readers,
        COALESCE(inv.stock_on_hand, 0) AS stock_on_hand,
        COALESCE(s.units_sold_period, 0) AS units_sold_period,
        COALESCE(s.revenue_period, 0.0) AS revenue_period,
        CASE
            WHEN inv.isbn_13 IS NULL THEN 'Not in Store (Hardcover)'
            WHEN inv.stock_on_hand <= inv.reorder_point + 1 THEN 'Low Stock - Reorder'
            ELSE 'In Stock'
        END AS status
    FROM hc_books hc
    FULL OUTER JOIN books_inventory inv
        ON LOWER(TRIM(hc.title)) = LOWER(TRIM(inv.title))
    LEFT JOIN sales_summary s
        ON inv.isbn_13 = s.isbn_13
    WHERE (? IS NULL OR COALESCE(inv.genre, hc.genre) = ?)
      AND (? IS NULL OR COALESCE(inv.publication_year, hc.first_publish_year) >= ?)
      AND (? IS NULL OR COALESCE(inv.publication_year, hc.first_publish_year) <= ?)
      AND COALESCE(hc.hc_users_count, 0) >= ?
      AND (
          ? = 'all'
          OR (? = 'new_to_stock' AND inv.isbn_13 IS NULL)
          OR (? = 'restock_existing' AND inv.isbn_13 IS NOT NULL)
      )
    ORDER BY units_sold_period DESC, hc_readers DESC
    LIMIT 25
    """

    params = [
        genre_val, genre_val,
        min_year, min_year,
        max_year, max_year,
        min_readers,
        stock_mode, stock_mode, stock_mode,
    ]

    with con.cursor() as curs:
        results_df = curs.sql(sql, params=params).pl()

    chart = (
        alt.Chart(results_df.head(12))
        .mark_bar()
        .encode(
            x=alt.X("hc_readers:Q", title="Hardcover Reader Count (Community Demand)"),
            y=alt.Y("title:N", sort="-x", title="Book Title"),
            color=alt.Color("status:N", title="Store Inventory Status"),
            tooltip=["title", "author", "genre", "pub_year", "hc_readers", "stock_on_hand", "units_sold_period", "status"],
        )
        .properties(title="Recommended Titles: Hardcover Reader Demand vs. Store Status", width=600, height=350)
    )

    mo.vstack([
        mo.md(f"### Recommended Titles ({len(results_df)} matches)"),
        mo.ui.altair_chart(chart),
        mo.ui.table(results_df),
    ])
    return lookback_days, results_df


@app.cell
def _(
    genre_perf,
    json,
    lookback_days,
    mo,
    os,
    query_form,
    requests,
    results_df,
):
    mo.stop(
        results_df.is_empty(),
        mo.md("*No matching titles found to recommend—try broadening your request.*"),
    )

    candidates = results_df.head(15).to_dicts()

    pick_prompt = f"""
    You are a senior book buyer for an independent bookstore.
    The owner asked: "{query_form.value}"

    Here is the store's trailing {lookback_days}-day genre performance:
    {json.dumps(genre_perf.to_dicts(), default=float)}

    Here are the exact matching titles returned from our database (Hardcover + Store Inventory/POS):
    {json.dumps(candidates, indent=2, default=float)}

    Pick the SINGLE best specific book from the list above for the owner to order or feature right now, plus one strong runner-up.
    Rules:
    - You MUST only recommend titles present in the JSON list above.
    - Cite the exact numbers from the data (Hardcover reader count, publication year, current stock on hand, or {lookback_days}-day units sold).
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
        mo.md(f"### Top Buyer Pick (Trailing {lookback_days} Days)\n\n{ai_book_pick}"),
        kind="success",
    )
    return


if __name__ == "__main__":
    app.run()
