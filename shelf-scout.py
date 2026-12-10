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
    import io
    import marimo as mo
    from dotenv import load_dotenv

    load_dotenv()
    return io, mo, os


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
    return alt, con, json, pl, requests, valid_subjects


@app.cell
def _(mo):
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

    buyer_controls = mo.hstack([time_window_ui, query_form], widths=[1, 3], align="end")
    return buyer_controls, query_form, time_window_ui


@app.cell
def _(
    con,
    json,
    mo,
    os,
    pl,
    query_form,
    requests,
    time_window_ui,
    valid_subjects,
):
    if not query_form.value:
        lookback_days = time_window_ui.value
        genre_perf = pl.DataFrame()
        filters = None
        buyer_filter_callout = mo.md("*Enter an inventory question above and click **Search Inventory & Hardcover**.*")
    else:
        prompt_lower = query_form.value.lower()
        if any(k in prompt_lower for k in ["last month", "past month", "30 days", "this month"]):
            lookback_days = 30
        elif any(k in prompt_lower for k in ["last quarter", "past quarter", "90 days", "3 months"]):
            lookback_days = 90
        elif any(k in prompt_lower for k in ["6 months", "half year", "180 days"]):
            lookback_days = 180
        else:
            lookback_days = time_window_ui.value

        with con.cursor() as curso:
            genre_perf = curso.sql(f"""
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

            top_books = curso.sql(f"""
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

        buyer_filter_callout = mo.callout(
            mo.md(f"**AI Buyer Recommendation (Trailing {lookback_days} Days):** {filters.get('reasoning', '')}\n\n`{filters}`"),
            kind="info",
        )
    return buyer_filter_callout, filters, genre_perf, lookback_days


@app.cell
def _(alt, con, filters, lookback_days, mo, pl):
    if filters is None:
        results_df = pl.DataFrame()
        buyer_results_view = mo.md("")
    else:
        genre_val = filters.get("genre")
        min_year = filters.get("min_year")
        max_year = filters.get("max_year")
        min_readers = filters.get("min_readers") or 1
        stock_mode = filters.get("stock_mode", "all")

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

        buyer_results_view = mo.vstack([
            mo.md(f"### Recommended Titles ({len(results_df)} matches)"),
            mo.ui.altair_chart(chart),
            mo.ui.table(results_df),
        ])
    return buyer_results_view, results_df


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
    if results_df.is_empty():
        buyer_pick_callout = mo.md("")
    else:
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
    - Cite the exact numbers from the data (Hardcover reader count, publication year, current stock on hand, or trailing {lookback_days}-day units sold).
    - Suggest a recommended order quantity (e.g., 4–8 copies) and a brief merchandising tip (e.g., staff pick table, front-of-store display).
    - Format cleanly in short Markdown bullet points.
    """

        pick_resp = requests.post(
            "[https://openrouter.ai/api/v1/chat/completions](https://openrouter.ai/api/v1/chat/completions)",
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

        buyer_pick_callout = mo.callout(
            mo.md(f"### Top Buyer Pick from Matching Results\n\n{ai_book_pick}"),
            kind="success",
        )
    return (buyer_pick_callout,)


@app.cell
def _(mo):
    reading_csv_upload = mo.ui.file(
        filetypes=[".csv"],
        label="Upload your reading history (.csv — Goodreads, StoryGraph, or custom)",
    )

    reader_prompt_form = (
        mo.ui.text(
            label="What are you in the mood to read or buy next?",
            placeholder="e.g., Recommend a high-rated sci-fi or fantasy book I haven't read yet",
            full_width=True,
        )
        .form(submit_button_label="Get Personal Recommendations")
    )

    reader_controls = mo.vstack([
        mo.md("Upload a CSV export of your reading history to filter out books you've already read and get personalized picks from Hardcover & our store shelf."),
        reading_csv_upload,
        reader_prompt_form,
    ])
    return reader_controls, reader_prompt_form, reading_csv_upload


@app.cell
def _(
    con,
    io,
    json,
    mo,
    os,
    pl,
    reader_prompt_form,
    reading_csv_upload,
    requests,
):
    if not reading_csv_upload.value or not reader_prompt_form.value:
        reader_results_view = mo.md("*Upload your reading history CSV and submit a reading prompt above.*")
    else:
        raw_bytes = reading_csv_upload.value[0].contents
        user_df = pl.read_csv(io.BytesIO(raw_bytes), ignore_errors=True)

        # Normalize common Goodreads / StoryGraph / custom CSV headers
        col_map = {c.lower().strip(): c for c in user_df.columns}
        title_col = col_map.get("title")
        author_col = col_map.get("author") or col_map.get("authors")
        rating_col = col_map.get("my rating") or col_map.get("star rating") or col_map.get("rating")
        status_col = col_map.get("exclusive shelf") or col_map.get("read status") or col_map.get("status")

        if not title_col:
            reader_results_view = mo.callout(
                mo.md(f"**CSV Format Error:** Could not find a `Title` column. Found columns: `{user_df.columns}`"),
                kind="warn",
            )
        else:
            normalized_history = pl.DataFrame({
                "title": user_df[title_col].cast(pl.Utf8),
                "author": user_df[author_col].cast(pl.Utf8) if author_col else pl.Series([None] * len(user_df), dtype=pl.Utf8),
             "rating": user_df[rating_col].cast(pl.Float64, strict=False) if rating_col else pl.Series([None] * len(user_df), dtype=pl.Float64),
                "status": user_df[status_col].cast(pl.Utf8) if status_col else pl.Series(["read"] * len(user_df), dtype=pl.Utf8),
            })

            with con.cursor() as cur:
                cur.register("personal_history", normalized_history)

                taste_profile = cur.sql("""
                    SELECT
                        b.subject AS genre,
                        COUNT(*) AS books_matched,
                        ROUND(AVG(NULLIF(h.rating, 0)), 2) AS avg_rating
                    FROM personal_history h
                    JOIN books b ON LOWER(TRIM(h.title)) = LOWER(TRIM(b.title))
                    GROUP BY b.subject
                    ORDER BY books_matched DESC, avg_rating DESC NULLS LAST
                """).pl()

                fav_books = cur.sql("""
                    SELECT title, author, rating, status
                    FROM personal_history
                    WHERE rating IS NOT NULL AND rating > 0
                    ORDER BY rating DESC
                    LIMIT 12
                """).pl()

                unread_candidates = cur.sql("""
                    SELECT
                        b.title,
                        STRING_AGG(DISTINCT ba.author_name, ', ') AS author,
                        b.subject AS genre,
                        b.first_publish_year AS pub_year,
                        b.edition_count AS hc_readers,
                        CASE
                            WHEN inv.isbn_13 IS NOT NULL AND inv.stock_on_hand > 0 THEN 'In Stock at Store'
                            ELSE 'Available to Order'
                        END AS store_status
                    FROM books b
                    LEFT JOIN book_authors ba ON b.book_key = ba.book_key
                    LEFT JOIN books_inventory inv ON LOWER(TRIM(b.title)) = LOWER(TRIM(inv.title))
                    WHERE LOWER(TRIM(b.title)) NOT IN (
                        SELECT LOWER(TRIM(title)) FROM personal_history WHERE title IS NOT NULL
                    )
                    GROUP BY b.book_key, b.title, b.subject, b.first_publish_year, b.edition_count, inv.isbn_13, inv.stock_on_hand
                    ORDER BY b.edition_count DESC
                    LIMIT 40
                """).pl()

            personal_prompt = f"""
    You are a personal book concierge at an independent bookstore.
    The reader asked: "{reader_prompt_form.value}"

    Reader's Genre Breakdown (matched against Hardcover):
    {json.dumps(taste_profile.to_dicts(), default=float)}

    Reader's Top-Rated Books from their uploaded CSV:
    {json.dumps(fav_books.to_dicts(), default=float)}

    Unread Candidate Books from our Hardcover + Store Catalog (already filtered to exclude their CSV):
    {json.dumps(unread_candidates.to_dicts(), indent=2, default=float)}

    Recommend 1 Top Pick and 2 Runners-Up from the Unread Candidate Books list above.
    Rules:
    - ONLY recommend books present in the Unread Candidate Books JSON list.
    - Connect each pick directly to books, authors, or genres they rated highly in their CSV.
    - Mention its Hardcover reader count, publication year, and whether it is currently "In Stock at Store" or "Available to Order".
    - Format cleanly with Markdown headings and bullet points.
    """

            personal_resp = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
                    "Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY'].strip()}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "deepseek/deepseek-v4.1-flash-1017",
                    "messages": [
                        {"role": "user", "content": personal_prompt},
                    ],
                },
                timeout=30,
            )
            if not personal_resp.ok:
                raise RuntimeError(f"OpenRouter error {personal_resp.status_code}: {personal_resp.text}")

            personal_ai_pick = personal_resp.json()["choices"][0]["message"]["content"]

            reader_results_view = mo.vstack([
                mo.callout(
                    mo.md(f"### Personalized Picks (Based on {len(normalized_history)} Logged Books)\n\n{personal_ai_pick}"),
                    kind="success",
                ),
                mo.md("#### Your Matched Genre Breakdown"),
                mo.ui.table(taste_profile),
                mo.md("#### Top Unread Candidates in Store & Hardcover"),
                mo.ui.table(unread_candidates.head(20)),
            ])
    return (reader_results_view,)


@app.cell
def _(
    buyer_controls,
    buyer_filter_callout,
    buyer_pick_callout,
    buyer_results_view,
    mo,
    reader_controls,
    reader_results_view,
):
    mo.ui.tabs({
        "Bookstore Inventory Buyer": mo.vstack([
            buyer_controls,
            buyer_filter_callout,
            buyer_results_view,
            buyer_pick_callout,
        ]),
        "Personal Reader Mode": mo.vstack([
            reader_controls,
            reader_results_view,
        ]),
    })
    return


if __name__ == "__main__":
    app.run()
