"""Zero-Trust sandboxed file drop executors (extension allowlist, traversal guard, 15 MB cap)."""

from __future__ import annotations

import base64
import hashlib
import os
import re
from pathlib import Path

from shared.schemas_file_relay import (
    ALLOWED_DROP_EXTENSIONS,
    BLOCKED_DROP_EXTENSIONS,
    MAX_DROP_BYTES,
    FileDropEntry,
    FileDropResult,
)

_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")


def get_drop_root(override: str | Path | None = None) -> Path:
    """Resolve the allowlisted drop folder (DEVWORKSPACE_DROP_DIR or Downloads/DevWorkspace-Drop)."""
    if override is not None:
        return Path(override).expanduser().resolve(strict=False)
    env_dir = os.getenv("DEVWORKSPACE_DROP_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve(strict=False)
    return (Path.home() / "Downloads" / "DevWorkspace-Drop").resolve(strict=False)


def _sha256_prefix(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12] if data else ""


def validate_drop_filename(filename: str, drop_root: Path) -> tuple[Path | None, str, str | None]:
    """Validate single-segment filename against traversal, drive letters, symlinks & extensions."""
    raw = str(filename or "").strip()
    if not raw or "\x00" in raw:
        return None, "", "invalid_filename"
    if (
        ".." in raw
        or "/" in raw
        or "\\" in raw
        or raw.startswith("~")
        or _DRIVE_PREFIX_RE.match(raw)
    ):
        return None, "", "path_traversal_blocked"
    ext = Path(raw).suffix.lower()
    if ext in BLOCKED_DROP_EXTENSIONS or ext not in ALLOWED_DROP_EXTENSIONS:
        return None, ext, "extension_not_allowed"

    resolved_root = drop_root.resolve(strict=False)
    candidate = (resolved_root / raw).resolve(strict=False)
    if not candidate.is_relative_to(resolved_root) or candidate == resolved_root:
        return None, ext, "path_traversal_blocked"
    raw_path = resolved_root / raw
    if raw_path.exists() and raw_path.is_symlink():
        if not raw_path.resolve(strict=True).is_relative_to(resolved_root):
            return None, ext, "path_traversal_blocked"
    return candidate, ext, None


def list_drop_files(*, drop_root: Path | None = None, limit: int = 50) -> FileDropResult:
    """List metadata-only files currently stored in the allowlisted drop root."""
    root = get_drop_root(drop_root)
    if not root.exists():
        return FileDropResult(ok=True, action="list", direction="list", status="ok", files=[])
    entries: list[FileDropEntry] = []
    for item in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if len(entries) >= max(1, min(limit, 200)):
            break
        if not item.is_file() or item.is_symlink():
            continue
        ext = item.suffix.lower()
        if ext not in ALLOWED_DROP_EXTENSIONS:
            continue
        size = item.stat().st_size
        entries.append(FileDropEntry(filename=item.name, extension=ext, byte_size=size))
    return FileDropResult(ok=True, action="list", direction="list", status="ok", files=entries)


def save_drop_file(
    filename: str,
    content_base64: str,
    *,
    drop_root: Path | None = None,
    index_in_rag: bool = False,
    dry_run: bool = True,
) -> FileDropResult:
    """Validate and save a file into the drop sandbox (metadata-only audit)."""
    root = get_drop_root(drop_root)
    target, ext, err = validate_drop_filename(filename, root)
    if err is not None or target is None:
        code = 400 if err in ("path_traversal_blocked", "invalid_filename") else 403
        return FileDropResult(
            ok=False, action="push", direction="push", status="blocked",
            status_code=code, filename=filename, extension=ext, error=err,
            detail=f"Rejected drop file '{filename}': {err}",
        )
    try:
        raw_bytes = base64.b64decode((content_base64 or "").encode("ascii"), validate=False)
    except Exception:
        return FileDropResult(
            ok=False, action="push", direction="push", status="blocked",
            status_code=400, filename=filename, extension=ext, error="invalid_base64",
        )
    if len(raw_bytes) > MAX_DROP_BYTES:
        return FileDropResult(
            ok=False, action="push", direction="push", status="blocked",
            status_code=413, filename=filename, extension=ext, byte_size=len(raw_bytes),
            error="file_too_large", detail=f"File exceeds {MAX_DROP_BYTES} bytes.",
        )
    sha_prefix = _sha256_prefix(raw_bytes)
    indexed = bool(index_in_rag and ext in {".pdf", ".txt", ".md", ".csv", ".json", ".png", ".jpg", ".jpeg"})
    if dry_run:
        return FileDropResult(
            ok=True, action="push", direction="push", status="dry_run",
            filename=target.name, extension=ext, byte_size=len(raw_bytes),
            sha256_prefix=sha_prefix, indexed=indexed, detail="dry_run_validated",
        )
    root.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw_bytes)
    return FileDropResult(
        ok=True, action="push", direction="push", status="ok",
        filename=target.name, extension=ext, byte_size=len(raw_bytes),
        sha256_prefix=sha_prefix, indexed=indexed, detail="saved_to_drop_dir",
    )


def read_drop_file(
    filename: str,
    *,
    drop_root: Path | None = None,
    hitl_approved: bool = False,
    dry_run: bool = True,
) -> FileDropResult:
    """Pull a validated file from the drop sandbox (requires HITL approval when live)."""
    root = get_drop_root(drop_root)
    target, ext, err = validate_drop_filename(filename, root)
    if err is not None or target is None:
        return FileDropResult(
            ok=False, action="pull", direction="pull", status="blocked",
            status_code=403, filename=filename, extension=ext, error=err,
        )
    if not dry_run and not hitl_approved:
        return FileDropResult(
            ok=True, action="pull", direction="pull", status="hitl_required",
            filename=target.name, extension=ext, hitl_required=True,
            detail="HITL approval required before pulling file to Telegram.",
        )
    if not target.exists() or not target.is_file():
        return FileDropResult(
            ok=False, action="pull", direction="pull", status="not_found",
            status_code=404, filename=target.name, extension=ext, error="file_not_found",
        )
    raw = target.read_bytes()
    if len(raw) > MAX_DROP_BYTES:
        return FileDropResult(
            ok=False, action="pull", direction="pull", status="blocked",
            status_code=413, filename=target.name, extension=ext, byte_size=len(raw), error="file_too_large",
        )
    return FileDropResult(
        ok=True, action="pull", direction="pull", status="dry_run" if dry_run else "ok",
        filename=target.name, extension=ext, byte_size=len(raw),
        sha256_prefix=_sha256_prefix(raw),
        content_base64=None if dry_run else base64.b64encode(raw).decode("ascii"),
    )
