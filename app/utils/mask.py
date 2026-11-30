def mask_name(full_name: str) -> str:
    """«Иван Петров» → «Иван П.»"""
    parts = full_name.split()
    if not parts:
        return "клиент банка"
    if len(parts) == 1:
        return parts[0]
    return f"{parts[0]} {parts[-1][0]}."
