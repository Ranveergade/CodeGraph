"""
archive_handler.py
==================
Safely extract Python source files from an untrusted ZIP archive.

Responsibilities (Phase 3):
- Require an existing, empty destination directory owned by the caller.
- Validate every archive member before writing anything:
  - member paths (no traversal, absolute paths, backslashes, drive/colon,
    control characters, Windows-forbidden characters/reserved names,
    trailing dots/spaces, empty segments, overlong/deep paths, or encoded
    traversal sequences);
  - member types (regular files/directories, plus safe skipping of symbolic
    link entries without reading/extracting their targets; reject devices,
    FIFOs, sockets, and inconsistent directory entries);
  - encryption flags and compression methods (stored/deflate only);
  - duplicate, case-insensitive, and file-vs-directory conflicts.
- Enforce entry, Python-file count, per-file, total extracted size, and
  compression-ratio limits using declared sizes plus live streaming counters.
- Extract only regular `.py` files (case-sensitive extension), with
  `realpath`/`commonpath` checks, and never preserve executable bits. Skipped
  symlink entries are logged with their filename and detected file type.
- On any failure, remove everything written inside the destination directory
  and raise a safe `GitHubImportError` subclass (or clean up and re-raise for
  unexpected programming errors).

Nothing in the archive is imported or executed. Non-Python entries are
validated for safety but never written to disk.
"""
from __future__ import annotations

import logging
import os
import shutil
import stat
import time
import urllib.parse
import zipfile
import zlib
from dataclasses import dataclass

from django.conf import settings

from .github_errors import (
    ArchiveExtractionError,
    ArchiveLimitError,
    ArchiveUnsafeError,
    GitHubImportError,
    NoPythonFilesError,
)

logger = logging.getLogger(__name__)

EXTRACTION_CHUNK_SIZE = 64 * 1024
MAX_PATH_DEPTH = 50
MAX_SEGMENT_BYTES = 255
COMPRESSION_RATIO_FLOOR_BYTES = 1024 * 1024
ALLOWED_COMPRESSION = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
WINDOWS_RESERVED_NAMES = frozenset(
    {'CON', 'PRN', 'AUX', 'NUL'}
    | {f'COM{i}' for i in range(1, 10)}
    | {f'LPT{i}' for i in range(1, 10)}
)
FORBIDDEN_PATH_CHARS = frozenset('\\:<>"|?*')


@dataclass(frozen=True)
class ExtractionResult:
    """Result of a successful safe extraction."""

    extract_dir: str
    file_count: int
    extracted_bytes: int


def _unsafe_path_error() -> ArchiveUnsafeError:
    return ArchiveUnsafeError(
        'That archive contains unsafe file paths or names and was rejected.'
    )


def _validate_segment(segment: str, *, inspect_encoding: bool = True) -> None:
    if segment in ('', '.', '..'):
        raise _unsafe_path_error()
    if segment.endswith('.') or segment.endswith(' '):
        raise _unsafe_path_error()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in segment):
        raise _unsafe_path_error()
    if any(ch in FORBIDDEN_PATH_CHARS for ch in segment):
        raise _unsafe_path_error()
    try:
        byte_length = len(segment.encode('utf-8'))
    except UnicodeEncodeError:
        raise _unsafe_path_error() from None
    if byte_length > MAX_SEGMENT_BYTES:
        raise _unsafe_path_error()
    if segment.split('.', 1)[0].upper() in WINDOWS_RESERVED_NAMES:
        raise _unsafe_path_error()

    if inspect_encoding and '%' in segment:
        decoded = urllib.parse.unquote(segment)
        if decoded != segment:
            # ZIP entry names are never URL-decoded during extraction, but
            # reject encoded traversal/separator/control tricks defensively.
            if '/' in decoded or '\\' in decoded or ':' in decoded:
                raise _unsafe_path_error()
            _validate_segment(decoded, inspect_encoding=False)


def _validate_member_path(info, max_path_length: int):
    """Validate a member name and return its tuple of path segments."""
    raw_name = getattr(info, 'filename', None)
    if not isinstance(raw_name, str) or not raw_name:
        raise _unsafe_path_error()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_name):
        raise _unsafe_path_error()
    if any(ch in FORBIDDEN_PATH_CHARS for ch in raw_name):
        raise _unsafe_path_error()
    if raw_name.startswith('/'):
        raise _unsafe_path_error()
    try:
        raw_length = len(raw_name.encode('utf-8'))
    except UnicodeEncodeError:
        raise _unsafe_path_error() from None
    if raw_length > max_path_length:
        raise ArchiveUnsafeError(
            'That archive contains a path that is longer than the import '
            'limit.'
        )

    is_dir = raw_name.endswith('/')
    name = raw_name[:-1] if is_dir else raw_name
    if not name or name.startswith('/') or name.endswith('/'):
        raise _unsafe_path_error()

    parts = name.split('/')
    if len(parts) > MAX_PATH_DEPTH:
        raise ArchiveUnsafeError(
            'That archive contains paths nested deeper than the import limit.'
        )
    for part in parts:
        _validate_segment(part)
    return tuple(parts)


def _validate_member_type(info) -> bool:
    """
    Validate ZIP external-attribute type bits.

    Return True when the entry is a symbolic link that should be skipped
    without reading or extracting its target. Regular files and directories
    return False. Unsupported special types (FIFOs, devices, sockets, etc.)
    and inconsistent directory entries are rejected.
    """
    mode = info.external_attr >> 16
    file_type = stat.S_IFMT(mode)
    if info.is_dir():
        if file_type not in (0, stat.S_IFDIR):
            raise ArchiveUnsafeError(
                'That archive contains links or special file types and was '
                'rejected.'
            )
        if info.file_size != 0:
            raise ArchiveUnsafeError(
                'That archive contains an invalid directory entry.'
            )
        return False

    if file_type == stat.S_IFLNK:
        return True

    if file_type not in (0, stat.S_IFREG):
        raise ArchiveUnsafeError(
            'That archive contains links or special file types and was '
            'rejected.'
        )
    return False


def _validate_member_encoding(info) -> None:
    if info.flag_bits & 0x41:
        raise ArchiveExtractionError(
            'That archive contains encrypted entries, which are not '
            'supported.'
        )
    if info.compress_type not in ALLOWED_COMPRESSION:
        raise ArchiveExtractionError(
            'That archive uses a compression method that is not supported.'
        )


def _key(parts) -> tuple:
    return tuple(part.casefold() for part in parts)


def _register_directory(seen: dict, parts) -> None:
    for prefix_len in range(1, len(parts) + 1):
        key = _key(parts[:prefix_len])
        existing = seen.get(key)
        if existing == 'file':
            raise ArchiveUnsafeError(
                'That archive contains entries that conflict as both files '
                'and directories.'
            )
        if prefix_len < len(parts):
            if existing is None:
                seen[key] = 'dir'
            continue
        # Full path: an explicit directory entry may match a directory that was
        # only implied by earlier file paths, but two explicit entries for the
        # same path are duplicates.
        if existing == 'explicit_dir':
            raise ArchiveUnsafeError(
                'That archive contains duplicate entries.'
            )
        seen[key] = 'explicit_dir'


def _register_file(seen: dict, parts) -> None:
    for prefix_len in range(1, len(parts)):
        key = _key(parts[:prefix_len])
        existing = seen.get(key)
        if existing == 'file':
            raise ArchiveUnsafeError(
                'That archive contains entries that conflict as both files '
                'and directories.'
            )
        if existing is None:
            seen[key] = 'dir'

    key = _key(parts)
    existing = seen.get(key)
    if existing in ('dir', 'explicit_dir'):
        raise ArchiveUnsafeError(
            'That archive contains entries that conflict as both files and '
            'directories.'
        )
    if existing is not None:
        raise ArchiveUnsafeError('That archive contains duplicate entries.')
    seen[key] = 'file'


def _read_limits() -> dict:
    return {
        'max_entries': int(
            getattr(settings, 'GITHUB_IMPORT_MAX_ENTRIES', 10_000)
        ),
        'max_files': int(
            getattr(settings, 'GITHUB_IMPORT_MAX_FILES', 10_000)
        ),
        'max_single': int(
            getattr(settings, 'GITHUB_IMPORT_MAX_SINGLE_FILE_BYTES', 20 * 1024 * 1024)
        ),
        'max_total': int(
            getattr(settings, 'GITHUB_IMPORT_MAX_EXTRACTED_BYTES', 200 * 1024 * 1024)
        ),
        'max_ratio': getattr(settings, 'GITHUB_IMPORT_MAX_COMPRESSION_RATIO', 200),
        'max_path_length': int(
            getattr(settings, 'GITHUB_IMPORT_MAX_PATH_LENGTH', 512)
        ),
        'max_seconds': int(
            getattr(settings, 'GITHUB_IMPORT_MAX_EXTRACTION_SECONDS', 120)
        ),
    }


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise ArchiveLimitError(
            'That archive took too long to process and exceeded the import '
            'time limit.'
        )


def _validate_archive(
    zf: zipfile.ZipFile, limits: dict, deadline: float | None = None
):
    """
    First pass: validate every entry before writing anything to disk.
    Returns the list of selected `(ZipInfo, parts)` regular `.py` files.
    """
    _check_deadline(deadline)
    infos = zf.infolist()
    if len(infos) > limits['max_entries']:
        raise ArchiveLimitError(
            f'That archive contains more than {limits["max_entries"]} '
            'entries, which exceeds the import limit.'
        )

    seen = {}
    selected = []
    for info in infos:
        _check_deadline(deadline)
        parts = _validate_member_path(info, limits['max_path_length'])
        skip_symlink = _validate_member_type(info)
        _validate_member_encoding(info)

        if info.is_dir():
            _register_directory(seen, parts)
            continue

        _register_file(seen, parts)
        if skip_symlink:
            file_type = stat.S_IFMT(info.external_attr >> 16)
            logger.warning(
                'Skipping symbolic link archive entry %r '
                '(detected file type: S_IFLNK / 0o%o).',
                info.filename,
                file_type,
            )
            continue
        if parts[-1].endswith('.py'):
            selected.append((info, parts))

    if not selected:
        raise NoPythonFilesError()

    if len(selected) > limits['max_files']:
        raise ArchiveLimitError(
            f'That archive contains more than {limits["max_files"]} Python '
            'files, which exceeds the import limit.'
        )

    total_declared = 0
    for info, _parts in selected:
        if info.file_size > limits['max_single']:
            raise ArchiveLimitError(
                'A Python file in that archive is larger than the import '
                'limit.'
            )
        total_declared += info.file_size
        if total_declared > limits['max_total']:
            raise ArchiveLimitError(
                'The Python files in that archive exceed the total '
                'extraction size limit.'
            )
        if info.file_size >= COMPRESSION_RATIO_FLOOR_BYTES:
            compressed = info.compress_size
            if compressed <= 0 or (
                info.file_size / compressed
            ) > limits['max_ratio']:
                raise ArchiveLimitError(
                    'That archive exceeds safe compression ratio limits.'
                )

    return selected


def _is_within(base_real: str, target_real: str) -> bool:
    try:
        common = os.path.commonpath([base_real, target_real])
    except ValueError:
        return False
    return os.path.normcase(common) == os.path.normcase(base_real)


def _extract_files(
    zf, base_real: str, selected, limits: dict, deadline: float | None = None
) -> ExtractionResult:
    """Second pass: stream selected `.py` files into the empty destination."""
    total_written = 0

    for info, parts in selected:
        _check_deadline(deadline)
        target = os.path.realpath(os.path.join(base_real, *parts))
        if target == base_real or not _is_within(base_real, target):
            raise _unsafe_path_error()

        parent = os.path.dirname(target)
        os.makedirs(parent, exist_ok=True)

        # Re-check after creating parent directories (defense in depth).
        target = os.path.realpath(os.path.join(base_real, *parts))
        if target == base_real or not _is_within(base_real, target):
            raise _unsafe_path_error()

        try:
            handle = open(target, 'xb')
        except FileExistsError:
            raise ArchiveUnsafeError(
                'That archive contains duplicate entries.'
            ) from None

        written = 0
        with handle:
            with zf.open(info, 'r') as source:
                while True:
                    _check_deadline(deadline)
                    chunk = source.read(EXTRACTION_CHUNK_SIZE)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > limits['max_single']:
                        raise ArchiveLimitError(
                            'A Python file in that archive is larger than the '
                            'import limit.'
                        )
                    total_written += len(chunk)
                    if total_written > limits['max_total']:
                        raise ArchiveLimitError(
                            'The Python files in that archive exceed the '
                            'total extraction size limit.'
                        )
                    handle.write(chunk)

        if written != info.file_size:
            raise ArchiveExtractionError(
                'An archive entry was truncated or had an invalid size.'
            )

    return ExtractionResult(
        extract_dir=base_real,
        file_count=len(selected),
        extracted_bytes=total_written,
    )


def _cleanup_directory(directory: str) -> None:
    try:
        entries = list(os.scandir(directory))
    except OSError:
        logger.warning(
            'Could not scan archive extraction directory for cleanup.',
            exc_info=True,
        )
        return

    for entry in entries:
        try:
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.unlink(entry.path)
        except OSError:
            logger.warning(
                'Could not remove extracted archive entry during cleanup.',
                exc_info=True,
            )


def extract_archive(zip_path: str, destination_dir: str) -> ExtractionResult:
    """
    Safely extract regular `.py` files from `zip_path` into `destination_dir`.

    `destination_dir` must already exist and be empty; otherwise ValueError is
    raised and the directory is left untouched. On any extraction failure the
    destination is cleaned back to empty and a safe GitHubImportError subclass
    is raised.
    """
    if not destination_dir or not os.path.isdir(destination_dir):
        raise ValueError('destination_dir must be an existing directory')
    base_real = os.path.realpath(destination_dir)
    try:
        existing = os.listdir(base_real)
    except OSError:
        raise ValueError('destination_dir must be an existing directory') from None
    if existing:
        raise ValueError('destination_dir must be empty')

    limits = _read_limits()
    deadline = time.monotonic() + max(int(limits['max_seconds']), 1)

    try:
        try:
            with zipfile.ZipFile(zip_path) as zf:
                selected = _validate_archive(zf, limits, deadline)
                return _extract_files(
                    zf, base_real, selected, limits, deadline
                )
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            RuntimeError,
            OSError,
            EOFError,
            zlib.error,
            NotImplementedError,
        ):
            raise ArchiveExtractionError() from None
    except GitHubImportError:
        _cleanup_directory(base_real)
        raise
    except BaseException:
        _cleanup_directory(base_real)
        raise


def find_effective_root(extracted_dir: str) -> str:
    """
    If the archive extracted to a single top-level folder, scan inside that
    folder instead of the wrapper directory (ignoring macOS metadata).
    """
    entries = [
        entry for entry in os.listdir(extracted_dir)
        if not entry.startswith('__MACOSX')
    ]

    if len(entries) == 1:
        candidate = os.path.join(extracted_dir, entries[0])
        if os.path.isdir(candidate):
            return candidate

    return extracted_dir
