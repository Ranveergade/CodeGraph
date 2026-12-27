"""
github_import.py
================
Orchestrate a GitHub repository import.

Responsibilities (Phase 4):
- Validate the submitted GitHub URL and resolve repository metadata/branch.
- Create a temporary workspace owned by this function and always remove it in
  `finally` (success, expected failure, or unexpected error).
- Coordinate the secure downloader, hardened extractor, effective-root helper,
  and the existing AST scanner.
- Return the repository metadata and scanner result for the view layer to store
  as an existing `Scan` row. This module never imports or executes repository
  code.
"""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
from dataclasses import dataclass

from .archive_handler import extract_archive, find_effective_root
from .code_scanner import scan_project
from .github_service import (
    GitHubRepository,
    get_repository_metadata,
    parse_github_url,
)
from .repository_downloader import download_repository_archive

logger = logging.getLogger(__name__)

MAX_SOURCE_LABEL_LENGTH = 255


@dataclass(frozen=True)
class GitHubImportResult:
    """Result of a successful GitHub import pipeline run."""

    repository: GitHubRepository
    scan_result: dict

    @property
    def scan_name(self) -> str:
        return self.repository.full_name

    @property
    def source_label(self) -> str:
        label = (
            f'github.com/{self.repository.full_name}@{self.repository.branch}'
        )
        return label[:MAX_SOURCE_LABEL_LENGTH]


def _remove_workspace(workspace: str) -> None:
    if not workspace:
        return
    try:
        shutil.rmtree(workspace)
    except FileNotFoundError:
        return
    except OSError:
        logger.warning(
            'Failed to remove GitHub import temporary workspace.',
            exc_info=True,
        )


def import_github_repository(repo_url: str) -> GitHubImportResult:
    """
    Run the full GitHub import pipeline for a validated public repository URL.

    Expected failures raise safe `GitHubImportError` subclasses from the
    underlying services. Unexpected errors propagate after workspace cleanup so
    the view can log them server-side and show a generic message.
    """
    ref = parse_github_url(repo_url)
    repository = get_repository_metadata(ref)

    workspace = tempfile.mkdtemp(prefix='codegraph_github_')
    try:
        download_dir = os.path.join(workspace, 'download')
        extract_dir = os.path.join(workspace, 'extracted')
        os.makedirs(download_dir)
        os.makedirs(extract_dir)

        downloaded = download_repository_archive(repository, download_dir)
        extraction = extract_archive(downloaded.path, extract_dir)
        root_path = find_effective_root(extraction.extract_dir)
        scan_result = scan_project(root_path)

        return GitHubImportResult(
            repository=repository,
            scan_result=scan_result,
        )
    finally:
        _remove_workspace(workspace)
