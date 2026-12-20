"""Lightweight in-memory Prometheus metrics collector (counters + latency histograms)."""

from collections import defaultdict

DEFAULT_LATENCY_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
)


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _format_labels(labels: dict[str, str]) -> str:
    parts = [f'{k}="{_escape_label(v)}"' for k, v in labels.items()]
    return "{" + ",".join(parts) + "}"


class InMemoryMetricsRegistry:
    """Lightweight in-memory Prometheus metrics collector (counters + latency histograms)."""

    def __init__(self, buckets: tuple[float, ...] = DEFAULT_LATENCY_BUCKETS) -> None:
        self.buckets = buckets
        self._request_counts: dict[tuple[str, str, str, str], int] = defaultdict(int)
        self._latency_sums: dict[tuple[str, str, str, str], float] = defaultdict(float)
        self._latency_counts: dict[tuple[str, str, str, str], int] = defaultdict(int)
        self._latency_buckets: dict[tuple[str, str, str, str], list[int]] = {}
        self._custom_counters: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(
            lambda: defaultdict(float)
        )
        self._custom_counter_help: dict[str, str] = {}
        self._custom_lat_sums: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(
            lambda: defaultdict(float)
        )
        self._custom_lat_counts: dict[str, dict[tuple[tuple[str, str], ...], int]] = defaultdict(
            lambda: defaultdict(int)
        )
        self._custom_lat_help: dict[str, str] = {}
        self._custom_gauges: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(dict)
        self._custom_gauge_help: dict[str, str] = {}

    def set_gauge(
        self, metric_name: str, help_text: str, labels: dict[str, str], value: float
    ) -> None:
        self._custom_gauge_help[metric_name] = help_text
        key = tuple(sorted((str(k), str(v)) for k, v in labels.items()))
        self._custom_gauges[metric_name][key] = float(value)

    def inc_counter(
        self, metric_name: str, help_text: str, labels: dict[str, str], amount: float = 1.0
    ) -> None:
        self._custom_counter_help[metric_name] = help_text
        key = tuple(sorted((str(k), str(v)) for k, v in labels.items()))
        self._custom_counters[metric_name][key] += float(amount)

    def observe_custom_latency(
        self, metric_name: str, help_text: str, labels: dict[str, str], duration_seconds: float
    ) -> None:
        self._custom_lat_help[metric_name] = help_text
        key = tuple(sorted((str(k), str(v)) for k, v in labels.items()))
        self._custom_lat_sums[metric_name][key] += max(0.0, float(duration_seconds))
        self._custom_lat_counts[metric_name][key] += 1

    def observe(
        self, service: str, method: str, path: str, status: int, duration_seconds: float
    ) -> None:
        key = (service, method, path, str(status))
        self._request_counts[key] += 1
        self._latency_sums[key] += duration_seconds
        self._latency_counts[key] += 1
        bucket_counts = self._latency_buckets.get(key)
        if bucket_counts is None:
            bucket_counts = [0] * (len(self.buckets) + 1)
            self._latency_buckets[key] = bucket_counts
        for idx, upper in enumerate(self.buckets):
            if duration_seconds <= upper:
                bucket_counts[idx] += 1
        bucket_counts[-1] += 1

    def render_prometheus(self) -> str:
        lines: list[str] = [
            "# HELP http_requests_total Total number of HTTP requests.",
            "# TYPE http_requests_total counter",
        ]
        for (service, method, path, status_code), count in sorted(self._request_counts.items()):
            labels = _format_labels(
                {"service": service, "method": method, "path": path, "status": status_code}
            )
            lines.append(f"http_requests_total{labels} {count}")

        lines.extend([
            "# HELP http_request_duration_seconds HTTP request latency in seconds.",
            "# TYPE http_request_duration_seconds histogram",
        ])
        for (service, method, path, status_code), bucket_counts in sorted(self._latency_buckets.items()):
            base_labels = {"service": service, "method": method, "path": path, "status": status_code}
            for idx, upper in enumerate(self.buckets):
                b_labels = _format_labels({**base_labels, "le": str(upper)})
                lines.append(f"http_request_duration_seconds_bucket{b_labels} {bucket_counts[idx]}")
            inf_labels = _format_labels({**base_labels, "le": "+Inf"})
            lines.append(f"http_request_duration_seconds_bucket{inf_labels} {bucket_counts[-1]}")
            lbls = _format_labels(base_labels)
            key = (service, method, path, status_code)
            lines.append(f"http_request_duration_seconds_sum{lbls} {self._latency_sums[key]:.6f}")
            lines.append(f"http_request_duration_seconds_count{lbls} {self._latency_counts[key]}")

        for metric_name, series in sorted(self._custom_counters.items()):
            lines.append(f"# HELP {metric_name} {self._custom_counter_help.get(metric_name, '')}")
            lines.append(f"# TYPE {metric_name} counter")
            for label_pairs, val in sorted(series.items()):
                lbls = _format_labels(dict(label_pairs))
                formatted = f"{val:.6f}" if isinstance(val, float) and not val.is_integer() else str(int(val))
                lines.append(f"{metric_name}{lbls} {formatted}")

        for metric_name, series in sorted(self._custom_lat_counts.items()):
            lines.append(f"# HELP {metric_name} {self._custom_lat_help.get(metric_name, '')}")
            lines.append(f"# TYPE {metric_name} summary")
            for label_pairs, count in sorted(series.items()):
                lbls = _format_labels(dict(label_pairs))
                total = self._custom_lat_sums[metric_name][label_pairs]
                lines.append(f"{metric_name}_sum{lbls} {total:.6f}")
                lines.append(f"{metric_name}_count{lbls} {count}")

        for metric_name, series in sorted(self._custom_gauges.items()):
            lines.append(f"# HELP {metric_name} {self._custom_gauge_help.get(metric_name, '')}")
            lines.append(f"# TYPE {metric_name} gauge")
            for label_pairs, val in sorted(series.items()):
                lines.append(f"{metric_name}{_format_labels(dict(label_pairs))} {val:.6f}")

        return "\n".join(lines) + "\n"
