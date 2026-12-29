from datetime import date, datetime, timezone


def display_date(day: date) -> str:
    """A date as the spec shows dates everywhere, "DD Month YYYY": 01 October 2025. Used in error messages."""
    return f'{day:%d %B %Y}'


def display_moment(moment: datetime) -> str:
    """A moment in UTC, as "DD Month YYYY at HH:MM UTC": 03 October 2025 at 14:00 UTC. Used in messages and emails."""
    utc = moment.astimezone(timezone.utc)
    return f'{display_date(utc)} at {utc:%H:%M} UTC'
