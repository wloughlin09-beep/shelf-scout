# Shelf Scout
The Plan
Who will use it: Independent bookstore owners and inventory buyers deciding which backlist and evergreen titles are worth stocking on limited physical shelf space. What they choose or type, and what they see: The user types a plain-English inventory request into a text box and the code returns a filtered table of recommended books to stock

How to use it
Which table holds real data: Both the books and book_authors tables hold real bibliographic data fetched via a Python script (db/fetch_books.py) from the public Open Library Subjects API (https://openlibrary.org/subjects/{subject}.json) across major bookstore genres (mystery, science_fiction, fantasy, romance, history, business, biography). What the AI step does for the user: A bookstore owner thinks in terms of shelf themes, eras, and buyer demand rather than in book metadata this allows natural searching without worrying about paramaters.

## How to use it

1. Open this folder in a terminal.
2. `uv sync`
3. `uv run marimo run <your-notebook>.py`, with the path to your notebook in place of `<your-notebook>.py`, angle brackets included.
