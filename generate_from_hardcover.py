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
def _(API_URL, HEADERS, requests, time):
    SUBJECTS = {
        "mystery": "mystery",
        "science_fiction": "science-fiction",
        "fantasy": "fantasy",
        "romance": "romance",
        "history": "history",
        "business": "business",
        "biography": "biography",
    }

    BOOKS_BY_GENRE_QUERY = """
    query BooksByGenre($slug: String!, $limit: Int!) {
      books(
        where: {
          taggings: { tag: { slug: { _eq: $slug } } }
          users_count: { _gte: 100 }
          release_year: { _gte: 1925, _lte: 2026 }
        }
        order_by: { users_count: desc }
        limit: $limit
      ) {
        id
        title
        release_year
        users_count
        pages
        image {
          url
        }
        contributions(limit: 3) {
          author {
            id
            name
          }
        }
        default_physical_edition {
          isbn_13
        }
      }
    }
    """


    def fetch_clean_hardcover_books(per_genre: int = 30) -> tuple[list[dict], list[dict]]:
        """Pull popular, modern, well-formed books from Hardcover per genre."""
        books_rows = []
        author_rows = []
        seen_keys = set()

        for genre_slug, tag_slug in SUBJECTS.items():
            resp = requests.post(
                API_URL,
                headers=HEADERS,
                json={
                    "query": BOOKS_BY_GENRE_QUERY,
                    "variables": {
                        "slug": tag_slug,
                        "limit": per_genre * 2,  # Over-fetch slightly to account for deduping across genres
                    },
                },
                timeout=30,
            )
            resp.raise_for_status()
            payload = resp.json()
            if "errors" in payload:
                print(f"GraphQL error for '{genre_slug}': {payload['errors']}")
                continue

            raw_books = payload.get("data", {}).get("books") or []
            added = 0

            for doc in raw_books:
                book_id = str(doc.get("id") or "").strip()
                title = (doc.get("title") or "").strip()
                contribs = doc.get("contributions") or []
                authors = [
                    (c.get("author") or {}).get("name", "").strip()
                    for c in contribs
                    if (c.get("author") or {}).get("name")
                ]
                pub_year = doc.get("release_year")
                users_count = int(doc.get("users_count") or 0)
                pages = int(doc.get("pages") or 320)

                if not book_id or not title or not authors or not pub_year:
                    continue
                if any(bad in title.lower() for bad in ["bible", "study guide", "summary of", "box set", "omnibus"]):
                    continue

                book_key = f"/books/{book_id}"
                if book_key in seen_keys:
                    continue
                seen_keys.add(book_key)

                raw_isbn = (doc.get("default_physical_edition") or {}).get("isbn_13") or ""
                isbn_13 = str(raw_isbn).strip()
                if not (len(isbn_13) == 13 and isbn_13.isdigit()):
                    isbn_13 = f"978{int(book_id) % 10_000_000_000:010d}"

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

                for idx, c in enumerate(contribs[:3]):
                    author_obj = c.get("author") or {}
                    a_name = (author_obj.get("name") or "").strip()
                    if a_name:
                        a_id = author_obj.get("id") or f"{book_id}-{idx}"
                        author_rows.append({
                            "book_key": book_key,
                            "author_name": a_name,
                            "author_key": f"/authors/{a_id}",
                        })

                added += 1
                if added >= per_genre:
                    break

            print(f"Fetched {added} clean Hardcover titles for '{genre_slug}'")
            time.sleep(1.1)

        return books_rows, author_rows

    return


if __name__ == "__main__":
    app.run()
