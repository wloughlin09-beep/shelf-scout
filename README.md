# Shelf Scout
The Plan
Who will use it: Independent bookstore owners and inventory buyers deciding which backlist and evergreen titles are worth stocking on limited physical shelf space. What they choose or type, and what they see: The user types a plain-English inventory request into a text box and the code returns a filtered table of recommended books to stock

How to use it
Which table holds real data: Both the books and book_authors tables hold real bibliographic data fetched via a Python script (db/fetch_books.py) from the public Open Library Subjects API (https://openlibrary.org/subjects/{subject}.json) across major bookstore genres (mystery, science_fiction, fantasy, romance, history, business, biography). What the AI step does for the user: A bookstore owner thinks in terms of shelf themes, eras, and buyer demand rather than in book metadata this allows natural searching without worrying about paramaters.

## How to use it
* **Live App:** https://shelf-scout.onrender.com/ 
* **Run Locally:** `uv run marimo run shelf-scout.py`
* Once the app is loaded, ask the AI a question around what books should be purchaed or used from inventory to make the most of the shelf space in the store
* WALKTHROUGH HERE

## The Person Who Tried It

* **Who tried it:** I demoed this for my local newly opened independant book shop.*
* **What they did and asked:** We used the provided dummy data and they asked the AI what they should pull from inventroy for this month and what they should order ahead of time based on last January's sales.
* **What I changed after:** I made the change of API providors based on their feedback, I was previously using the internet archieves which is more classic books out of copy right. I origionally wanted to use something like Amazon, Goodreads or Storygraph but had no free API available. I then pivoted to Hardcover as an alternative. 

## How I Know These Numbers Are Right

To verify that the SQL aggregation powering Tab 1 (`shelf-scout.py`, Cell 4 & Cell 5) matches the underlying CSV data, I recomputed the trailing 365-day genre sales and revenue directly from `db/data/store_sales-v3.csv` and `db/data/books_inventory.csv`  Comparing polars_check against the DuckDB  (genre_perf) confirmed the same units_sold and revenue totals across genres.

## SQL Join and AI
In Cell 5 of shelf-scout.py, DuckDB executes a FULL OUTER JOIN between our Hardcover catalog (books + book_authors) and the bookstore's inventory table (books_inventory), followed by a LEFT JOIN to aggregated POS transactions (store_sales).This ensures we keep both titles that exist only on Hardcover (Not in Store (Hardcover) expansion candidates) and titles carried in the store (In Stock or Low Stock - Reorder), while the LEFT JOIN attaches trailing period sales (units_sold_period and revenue_period) without dropping books that had zero sales during the selected window.

When the user submits a question, the app first queries real trailing genre performance (genre_perf) and top-selling titles (top_books) from DuckDB, includes those numbers in the system prompt, and calls the AI to convert the user's request into filter parameters (genre, min_year, max_year, min_readers, and stock_mode).

Grounded Buyer Recommendation after the SQL querty is run Cell 6 passes the exact returned rows into a second AI prompt so the model recommends one primary title and one runner-up strictly from the database results, citing real stock counts, sales velocity, and Hardcover reader demand.

## Verifcation

When building the initial Hardcover fetch script and synthetic store CSVs, the first version queried Hardcover's text search endpoint (search(query_type: "Book")), which matched keywords in titles rather than actual genres and pulled public-domain editions from the 1800s (such as Alice's Adventures in Wonderland tagged under history). As a result, books and books_inventory had almost no overlapping titles.

The joined output table in shelf-scout.py showed stock_on_hand = 0 and units_sold_period = 0 across all new_to_stock recommendations, which was obviously not correct. 

The AI agent suggested a direct GraphQL query on Hardcover's books table filtered to users_count >= 500 and release_year between 1925 and 2026, classified genres using Hardcover's cached_tags. I then used that querty to regenerate books_inventory.csv, store_sales-v3.csv, and purchase_orders.csv  from that  so the FULL OUTER JOIN matched accurately.

## Going Further

I added as second user persona for a personal reader who wanted to utizlize their personal bookshelf and reading history to chose the next book to read or purchase from the store. That user can upload their personal reading history via a .csv file downlaoded from goodreads or storygraph and the prompt will recomend a book to purchase and note if it is currently in stock at the hypotetical store or if it will need to be ordered. 


---