"""Shared formatting helpers."""

from __future__ import annotations


def format_duration(ms: int) -> str:
    if ms < 1000:
        return f"{ms} ms"
    return f"{ms / 1000.0:.2f} s"
