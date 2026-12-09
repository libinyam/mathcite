import json
from pathlib import Path

from theorem_cards.schema import SCHEMA_VERSION, card_json_schema

SCHEMA_FILE = Path(__file__).parents[1] / "schema" / f"{SCHEMA_VERSION.replace('/', '-')}.json"


def test_published_schema_matches_the_code():
    published = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    assert published == card_json_schema(), (
        "schema.py changed: run `python -m theorem_cards export-schema` and commit the file; "
        "bump SCHEMA_VERSION if existing cards would no longer validate"
    )
