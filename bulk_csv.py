import csv
import io

VALID_SOURCES = {"email", "form", "dm", "transcript"}
REQUIRED_COLUMNS = {"source", "raw_text"}
MAX_MESSAGE_LENGTH = 10_000
MAX_ROWS = 50


def read_lead_csv(file_contents: bytes) -> list[dict]:
    try:
        text = file_contents.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("Save the CSV as UTF-8 and try again.") from None

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)

    try:
        headers = [column.strip().lower() for column in next(reader, [])]
    except csv.Error:
        raise ValueError("The CSV header is malformed.") from None

    if not headers:
        raise ValueError("The CSV file is empty.")

    missing_columns = REQUIRED_COLUMNS - set(headers)
    if missing_columns:
        missing = ", ".join(sorted(missing_columns))
        raise ValueError(f"Missing required columns: {missing}.")

    if len(headers) != len(set(headers)):
        raise ValueError("The CSV contains duplicate column names.")

    results = []

    while True:
        row_number = reader.line_num + 1

        try:
            values = next(reader)
        except StopIteration:
            break
        except csv.Error:
            values = None

        if values is not None and not any(cell.strip() for cell in values):
            continue

        if len(results) >= MAX_ROWS:
            raise ValueError(
                f"The CSV has more than {MAX_ROWS} rows. Split it into smaller files."
            )

        if values is None:
            results.append({"row": row_number, "error": "Malformed CSV row."})
            continue

        if len(values) != len(headers):
            results.append({
                "row": row_number,
                "error": "The number of values does not match the header.",
            })
            continue

        row = dict(zip(headers, values))
        source = row["source"].strip().lower()
        message = row["raw_text"].strip()
        external_id = row.get("external_id", "").strip() or None

        if source not in VALID_SOURCES:
            error = "Source must be email, form, dm, or transcript."
        elif not message:
            error = "The lead message is empty."
        elif len(message) > MAX_MESSAGE_LENGTH:
            error = f"The lead message exceeds {MAX_MESSAGE_LENGTH:,} characters."
        else:
            error = None

        if error:
            results.append({"row": row_number, "error": error})
        else:
            results.append({
                "row": row_number,
                "source": source,
                "raw_text": message,
                "external_id": external_id,
            })

    if not results:
        raise ValueError("The CSV has a header but no lead rows.")

    return results