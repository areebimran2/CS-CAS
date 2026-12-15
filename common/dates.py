from datetime import date


def display_date(day: date) -> str:
    """A date as the spec shows dates everywhere, "DD Month YYYY": 01 October 2025. Used in error messages."""
    return f'{day:%d %B %Y}'
