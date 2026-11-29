from dataclasses import dataclass
from datetime import UTC, datetime

_FIELD_SPECS: tuple[tuple[str, int, int], ...] = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("day_of_month", 1, 31),
    ("month", 1, 12),
    ("day_of_week", 0, 7),
)


class CronError(ValueError):
    """Raised when a 5-field cron expression is syntactically or semantically invalid."""


@dataclass(frozen=True)
class ParsedCron:
    raw: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days_of_month: frozenset[int]
    months: frozenset[int]
    days_of_week: frozenset[int]


def _parse_int(token: str, field_name: str) -> int:
    if not token or not token.isdigit():
        raise CronError(f"Invalid integer '{token}' in cron field '{field_name}'")
    return int(token)


def _parse_field(field_expr: str, field_name: str, min_val: int, max_val: int) -> frozenset[int]:
    if not field_expr:
        raise CronError(f"Empty cron field '{field_name}'")

    values: set[int] = set()
    for part in field_expr.split(","):
        if not part:
            raise CronError(f"Empty list item in cron field '{field_name}': '{field_expr}'")

        step = 1
        base = part
        if "/" in part:
            pieces = part.split("/")
            if len(pieces) != 2 or not pieces[0] or not pieces[1]:
                raise CronError(f"Invalid step syntax '{part}' in cron field '{field_name}'")
            base, step_str = pieces
            step = _parse_int(step_str, field_name)
            if step <= 0:
                raise CronError(f"Step must be positive in cron field '{field_name}': '{part}'")

        if base == "*":
            range_end = 6 if field_name == "day_of_week" else max_val
            values.update(range(min_val, range_end + 1, step))
        elif "-" in base:
            bounds = base.split("-")
            if len(bounds) != 2 or not bounds[0] or not bounds[1]:
                raise CronError(f"Invalid range '{base}' in cron field '{field_name}'")
            start = _parse_int(bounds[0], field_name)
            end = _parse_int(bounds[1], field_name)
            if start < min_val or end > max_val or start > end:
                raise CronError(
                    f"Range '{base}' out of bounds [{min_val}-{max_val}] in cron field '{field_name}'"
                )
            values.update(range(start, end + 1, step))
        else:
            val = _parse_int(base, field_name)
            if val < min_val or val > max_val:
                raise CronError(
                    f"Value '{val}' out of bounds [{min_val}-{max_val}] in cron field '{field_name}'"
                )
            if "/" in part:
                range_end = 6 if field_name == "day_of_week" else max_val
                values.update(range(val, range_end + 1, step))
            else:
                values.add(val)

    if field_name == "day_of_week" and 7 in values:
        values.discard(7)
        values.add(0)

    if not values:
        raise CronError(f"No valid values parsed for cron field '{field_name}'")

    return frozenset(values)


def parse_cron(expression: str) -> ParsedCron:
    """Parse and validate a standard 5-field cron expression.

    Fields: minute hour day_of_month month day_of_week
    Supports: *, */n, a-b, a-b/n, a,b, and single values.
    In day_of_week, both 0 and 7 represent Sunday (0=Sun .. 6=Sat).
    """
    if not isinstance(expression, str):
        raise CronError("Cron expression must be a string")

    cleaned = " ".join(expression.strip().split())
    parts = cleaned.split(" ") if cleaned else []
    if len(parts) != 5:
        raise CronError(
            f"Cron expression must have exactly 5 fields (got {len(parts)}): '{expression}'"
        )

    parsed_fields = [
        _parse_field(raw_field, name, min_val, max_val)
        for raw_field, (name, min_val, max_val) in zip(parts, _FIELD_SPECS, strict=True)
    ]

    return ParsedCron(
        raw=cleaned,
        minutes=parsed_fields[0],
        hours=parsed_fields[1],
        days_of_month=parsed_fields[2],
        months=parsed_fields[3],
        days_of_week=parsed_fields[4],
    )


def validate_cron(expression: str) -> str:
    """Validate a 5-field cron expression and return its normalized string."""
    return parse_cron(expression).raw


def is_valid_cron(expression: str) -> bool:
    """Return True if expression is a valid 5-field cron expression, False otherwise."""
    try:
        parse_cron(expression)
        return True
    except CronError:
        return False


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def cron_matches(expression: str, dt: datetime) -> bool:
    """Return True if the given datetime matches the 5-field cron expression."""
    parsed = parse_cron(expression)
    utc_dt = _ensure_utc(dt)
    # Python weekday(): Monday=0..Sunday=6 -> Cron day_of_week: Sunday=0..Saturday=6
    cron_dow = (utc_dt.weekday() + 1) % 7
    return (
        utc_dt.minute in parsed.minutes
        and utc_dt.hour in parsed.hours
        and utc_dt.day in parsed.days_of_month
        and utc_dt.month in parsed.months
        and cron_dow in parsed.days_of_week
    )


def is_cron_due(expression: str, now: datetime, last_run_at: datetime | None) -> bool:
    """Return True if the cron expression matches `now` and has not already run this minute."""
    now_utc = _ensure_utc(now)
    if not cron_matches(expression, now_utc):
        return False
    if last_run_at is None:
        return True
    last_utc = _ensure_utc(last_run_at)
    return (
        last_utc.year,
        last_utc.month,
        last_utc.day,
        last_utc.hour,
        last_utc.minute,
    ) != (
        now_utc.year,
        now_utc.month,
        now_utc.day,
        now_utc.hour,
        now_utc.minute,
    )
