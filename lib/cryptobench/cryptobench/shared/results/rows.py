"""benchmark.json's rows by case id."""


def row_ids(document):
    """The ids benchmark.json gives a row; none for a document that could not be read (None)."""
    return {case.get("id") for case in (document or {}).get("cases") or [] if isinstance(case, dict)}
