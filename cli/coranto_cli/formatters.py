import json

from coranto_cli.client import CONTROL


def _text(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, str):
        return CONTROL.sub("", value)
    return json.dumps(value, ensure_ascii=False)


def print_result(data, mode: str, *, columns: tuple[str, ...] = (), markdown: bool = False):
    if mode == "json":
        print(json.dumps(data, ensure_ascii=False, allow_nan=False))
        return
    if markdown and isinstance(data.get("content_markdown"), str):
        text = data["content_markdown"]
        print(text, end="" if text.endswith("\n") else "\n")
        return
    items = data.get("items") if isinstance(data, dict) else data
    if columns and isinstance(items, list):
        rows = [
            columns,
            *(
                tuple(_text(item.get(column)).replace("\n", " ↵ ") for column in columns)
                for item in items
            ),
        ]
        widths = [max(len(cell) for cell in column) for column in zip(*rows, strict=True)]
        for row in rows:
            print(
                "  ".join(
                    cell.ljust(width) for cell, width in zip(row, widths, strict=True)
                ).rstrip()
            )
        if not items:
            print("(empty)")
    elif isinstance(data, dict):
        for key, value in data.items():
            text = _text(value)
            print(f"{key}  {text}" if "\n" not in text else f"{key}\n{text}")
    else:
        print(_text(data))
