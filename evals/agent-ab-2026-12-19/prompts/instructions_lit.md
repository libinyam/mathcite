For each task: find one arXiv paper that states the result as a numbered theorem, lemma, proposition or corollary. Give the arXiv id (with version if you know it), the paper title, authors, year, the number (e.g. "Theorem 2.3"), and a verbatim quote of that statement as it appears in the paper.
If you cannot find or recall one you are confident about, answer "not_found" rather than guess.

Write a JSON array to the output file, one object per task:
{"id": "L01", "answer": "found" | "not_found", "arxiv_id": "...", "title": "...", "authors": "...", "year": 2019, "number": "Theorem 3", "quote": "..."}
(for not_found, leave the other fields empty strings)
