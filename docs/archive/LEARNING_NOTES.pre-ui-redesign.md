# CodeGraph — Learning Notes

This is my running learning log for the GitHub repository import feature.
It is updated at the end of each approved phase.

---

## Phase 1 — GitHub Integration Foundation

### 1. What we implemented

Phase 1 builds the **trust boundary** between user input and GitHub's API. It does
not download repositories yet. It adds:

- Configurable server-side limits and an optional `GITHUB_TOKEN` in
  `codegraph/settings.py`.
- A typed error hierarchy in `analyzer/services/github_errors.py`.
- A URL parser/validator in `analyzer/services/github_service.py` that accepts
  a GitHub repository URL and returns a validated `GitHubRepoRef`.
- A GitHub metadata client that calls only
  `https://api.github.com/repos/{owner}/{repo}` and returns a
  `GitHubRepository` with the resolved branch.
- A redirect policy (`ValidatingRedirectHandler`) that validates every redirect
  host/scheme and strips the `Authorization` header.
- 26 automated tests in `analyzer/tests/test_github_service.py` using mocked
  HTTP responses (no live network required for the suite).

### 2. How the implementation works

**Step A — URL parsing (`parse_github_url`)**

1. Reject non-strings, empty strings, and overly long strings.
2. Use `urllib.parse.urlsplit()` to split scheme, host, port, path.
3. Require `https`, host in `{github.com, www.github.com}`, no username/password,
   and no custom port (443 or omitted is fine).
4. Split the path into segments. Decode each segment separately with
   `unquote()`.
5. Validate owner and repo with whitelist regexes.
6. If segments are `/owner/repo/tree/<branch...>`, validate the branch name
   using git-like rules; otherwise reject extra path segments.
7. Return an immutable `GitHubRepoRef(owner, repo, requested_branch)`.

**Step B — Metadata (`get_repository_metadata`)**

1. Build the API URL from the hardcoded base `https://api.github.com` plus
   validated owner/repo (never from the raw user URL).
2. Build headers: `User-Agent`, `Accept: application/vnd.github+json`,
   `X-GitHub-Api-Version`, and optional `Authorization: Bearer <token>`.
3. Fetch with a timeout, using an opener whose redirect handler allows only
   HTTPS `api.github.com`.
4. Read at most `GITHUB_IMPORT_MAX_METADATA_BYTES + 1` bytes; reject if larger.
5. Translate HTTP errors: 404 → not found, 401 → auth failed, 403/429 → rate
   limit, 5xx/network → unavailable.
6. Parse JSON and **fail closed** for non-public/disabled repositories.
7. Validate `default_branch`; choose `requested_branch` if supplied, else
   `default_branch`.

### 3. Why we implemented it this way

- **Never fetch the user-provided URL.** The user URL is treated only as text
  to extract owner/repo. All outbound URLs are reconstructed against
  `api.github.com`. This removes the main SSRF risk before any request is made.
- **Validate redirects too.** Even a safe initial URL can redirect elsewhere.
  `ValidatingRedirectHandler` re-checks every hop and only allows HTTPS on the
  configured host allowlist. It also strips `Authorization` so a token cannot
  leak to another host.
- **Typed exceptions with user-safe messages.** Views should not display raw
  `HTTPError` text or tracebacks. Each failure mode maps to a safe message.
- **Fail closed on public-only.** Even if a token is configured that can read
  private repositories, the importer rejects them because the requirement is
  public repositories only.
- **Optional token from environment.** Public requests work without a token.
  A token raises GitHub's rate limit. Reading it from the environment avoids
  hardcoding secrets. Values with whitespace/control characters are ignored so
  they cannot inject HTTP headers.
- **Injectable `opener`/`token`/`timeout`.** Tests can simulate GitHub without
  network calls. Production uses the default safe opener/settings.

### 4. Concepts to understand

| Concept | Meaning in this project |
|--------|-------------------------|
| SSRF (Server-Side Request Forgery) | Tricking the server into requesting an internal/attacker URL. Prevented by never fetching the user URL directly and allowlisting outbound hosts. |
| URL parsing with `urlsplit` | Splits `https://github.com/owner/repo?x=1#y` into scheme, netloc/hostname, path, query, fragment. Note `hostname` strips userinfo and lowercases. |
| Userinfo | `https://user:pass@host/...`; rejected because it can confuse host validation and leak credentials. |
| Redirect validation | urllib follows 3xx automatically. A custom `HTTPRedirectHandler` checks each `Location` before following it. |
| Dataclass (`@dataclass(frozen=True)`) | A small immutable value object (`GitHubRepoRef`, `GitHubRepository`). Immutability prevents accidental mutation across pipeline stages. |
| Fail closed | If data is missing or ambiguous (e.g. `private` field absent), reject instead of assuming it is safe. |
| Rate limiting | GitHub limits unauthenticated requests per IP. 403 with `X-RateLimit-Remaining: 0`, `Retry-After`, or 429 means back off. |
| Dependency injection | Passing an `opener` into a function so tests can pass a fake implementation; production passes the real one. |
| `override_settings` | Django test helper that temporarily changes settings such as `GITHUB_TOKEN` or size limits. |
| `SimpleTestCase` | Django test class for tests that do not need a database. |
| Header stripping | Removing `Authorization` from redirected requests so secrets do not travel to another host. |

### 5. Important functions and classes

| Symbol | File | Purpose |
|--------|------|---------|
| `GitHubImportError` and subclasses | `github_errors.py` | Expected failures with `.code` and `.user_message`. |
| `GitHubRepoRef` | `github_service.py` | Validated owner, repo, optional requested branch. |
| `GitHubRepository` | `github_service.py` | Metadata result with `default_branch`, chosen `branch`. |
| `parse_github_url` / `validate_github_url` | `github_service.py` | Strict HTTPS GitHub URL parser. |
| `validate_branch_name` | `github_service.py` | Conservative git branch-name validation. |
| `select_branch` | `github_service.py` | Requested branch if present, otherwise default branch. |
| `_validate_redirect_target` | `github_service.py` | Checks a redirect URL's scheme, host, port, credentials. |
| `ValidatingRedirectHandler` | `github_service.py` | urllib redirect handler that validates hops and drops auth. |
| `get_repository_metadata` | `github_service.py` | Fetch/validate metadata and resolve branch. |

### 6. How the components communicate

```text
Future view (Phase 4)
   │  calls
   ▼
github_service.parse_github_url(raw_url)
   │  returns GitHubRepoRef or raises InvalidGitHubURLError
   ▼
github_service.get_repository_metadata(ref)
   │  builds https://api.github.com/repos/{owner}/{repo}
   │  uses ValidatingRedirectHandler by default
   │  reads capped JSON response
   │  returns GitHubRepository or raises one of github_errors
   ▼
Phase 2 downloader will receive GitHubRepository.branch
```

Settings are read lazily inside functions (`getattr(settings, ...)`), so tests
can override them without reloading modules.

### 7. Practical example

Input:

```text
https://github.com/octocat/Hello-World/tree/feature/foo?tab=readme
```

1. `urlsplit` → scheme `https`, hostname `github.com`, path
   `/octocat/Hello-World/tree/feature/foo`, query `tab=readme` (ignored).
2. Segments → `octocat`, `Hello-World`, `tree`, `feature`, `foo`.
3. Branch → `feature/foo` (valid).
4. `GitHubRepoRef(owner='octocat', repo='Hello-World',
   requested_branch='feature/foo')`.
5. API request → `GET https://api.github.com/repos/octocat/Hello-World`.
6. Suppose metadata says `"default_branch": "master"`, `"private": false`.
7. Chosen branch = `feature/foo` because it was requested.
8. Result:

```python
GitHubRepository(
    owner='octocat',
    repo='Hello-World',
    default_branch='master',
    branch='feature/foo',
)
```

Live smoke check during Phase 1 returned `default=master, branch=master` for
`https://github.com/octocat/Hello-World` and its `/tree/master` form, and
`RepositoryNotFoundError` for a nonexistent repository.

### 8. Common mistakes and debugging techniques

- **Mistake:** calling `urlopen(user_url)` after "validating" it. Validation can
  be bypassed by parser differences. **Instead:** parse into components and
  rebuild the URL from constants.
- **Mistake:** checking `"github.com" in hostname`. `evil-github.com` or
  `github.com.evil.com` would match. **Instead:** compare `parts.hostname`
  against an exact allowlist.
- **Mistake:** forgetting URL-encoded traversal (`%2e%2e`, `%2f`). **Fix:**
  decode each segment and then apply a whitelist regex.
- **Mistake:** trusting `Content-Length` alone. A server can lie or omit it.
  **Fix:** also cap `response.read(max_bytes + 1)`.
- **Mistake:** letting `Authorization` follow redirects. urllib copies headers
  by default. **Fix:** remove it in the redirect handler.
- **Debugging tip:** run a single test with
  `venv\Scripts\python.exe manage.py test analyzer.tests.test_github_service.RepositoryMetadataTests -v 2`.
- **Debugging tip:** when a test fails on an unexpected exception, check whether
  it is a `GitHubImportError` subclass first; the test suite maps each expected
  failure to a specific class and `.code`.

### 9. Questions I should be able to answer independently

1. Why is it safe that `parse_github_url` ignores the URL query string?
2. How does `urlsplit` distinguish a hostname from userinfo, and why do we
   reject userinfo?
3. Why is checking redirects necessary if the initial API URL is hardcoded?
4. What exactly does the redirect handler remove, and why?
5. Why does the metadata check treat a missing `private` field as unsafe?
6. Why do we read `max_bytes + 1` bytes instead of `max_bytes`?
7. How does a requested branch override the default branch, and where is the
   branch's existence actually verified? (Answer: not in Phase 1; the archive
   request in Phase 2 will reveal a missing branch.)
8. How would you write a test that ensures a token never appears in an error
   message?
9. Why are owner/repo and branch validation regexes whitelists instead of
   blacklists?
10. What GitHub API status codes mean not found, auth failure, and rate limit?
11. Where does `GITHUB_TOKEN` come from, and why is it not in `settings.py` as a
    literal value?
12. What is the difference between a `GitHubImportError` and an unexpected
    `ValueError`? Who should see each?

---

## Phase 2 — Secure Repository Download

### 1. What we implemented

- `analyzer/services/repository_downloader.py`:
  - Builds GitHub's zipball URL from a validated `GitHubRepository`.
  - Streams the archive in 64 KB chunks to a unique temp file inside a
    caller-owned workspace.
  - Uses the shared redirect handler with `api.github.com` and
    `codeload.github.com` allowed, stripping `Authorization` on redirects.
  - Enforces per-operation socket timeout, total wall-clock deadline, archive
    byte limit, `Content-Length` pre-check, streaming byte counter, final URL
    validation, status/content-type validation, ZIP magic check, and exact
    `Content-Length` match.
  - Removes partial files on every failure path; success returns
    `DownloadedArchive(path, size_bytes)` for the caller to extract and later
    clean up with its workspace.
- New safe errors: `ArchiveDownloadError`, `ArchiveTooLargeError`,
  `DownloadInterruptedError`, `BranchNotFoundError`, `RepositoryEmptyError`.
- Shared Phase 1 helpers were made public for reuse:
  `validate_redirect_target`, `configured_github_token`,
  `build_github_headers`, `header_value`, `raise_for_github_http_error`.
- 36 new mocked downloader tests (62 total with Phase 1).

### 2. How the implementation works

1. `download_repository_archive(repository, workspace_dir, ...)` validates that
   `workspace_dir` exists, resolves settings, and builds:
   `https://api.github.com/repos/{owner}/{repo}/zipball/{branch}`.
2. Creates a GET request with GitHub headers and optional token. Token is only
   attached to the initial `api.github.com` request; the redirect handler
   removes it before following GitHub's redirect to `codeload.github.com`.
3. Opens the request with `urllib` (`opener.open(..., timeout=...)`). Each
   redirect hop is validated by `ValidatingRedirectHandler`.
4. Before writing:
   - Checks final URL (`response.geturl()`) against allowed hosts.
   - Requires HTTP 200.
   - Accepts only `application/zip`, `application/x-zip-compressed`,
     `application/octet-stream` (or no Content-Type).
   - Rejects `Content-Length > max_bytes` early.
5. Creates a unique temp file with `tempfile.NamedTemporaryFile(delete=False,
   dir=workspace_dir, prefix='github_archive_', suffix='.zip')`.
6. Loops:
   - Checks deadline via `time.monotonic()`.
   - Reads up to 64 KB.
   - Ends on `b''`.
   - Rejects non-bytes chunks.
   - Adds to `size`; aborts if `size > max_bytes`.
   - Collects the first 4 bytes and rejects immediately if they are not a ZIP
     signature.
   - Writes chunk to the temp file.
7. After loop: rejects empty files, short files, or invalid signatures; rejects
   when declared `Content-Length` differs from bytes received.
8. Returns `DownloadedArchive(path, size_bytes)`.
9. On `GitHubImportError` (including our own validations and redirect errors):
   remove partial file and re-raise.
   On `HTTPError`: remove file, close error response, map status using
   repository context.
   On `URLError`/`TimeoutError`/`OSError`/`HTTPException`: remove file and map
   to `DownloadInterruptedError` (timeout message when recognizable).

### 3. Why we implemented it this way

- **Streaming, not `response.read()`**: a repository archive can be large;
  reading it all into memory enables memory exhaustion. Chunks keep memory flat.
- **Server-generated temp filename**: avoids trusting any client-supplied
  filename/path. Unique names prevent collisions.
- **Caller-owned workspace**: the downloader writes one archive and cleans it
  on failure; on success Phase 4's orchestrator will delete the whole workspace
  in `finally`. Ownership of cleanup is explicit and testable.
- **Both Content-Length and streaming limit**: GitHub can omit Content-Length
  (chunked) or a server can lie. The early check saves work; the streaming
  counter is the real cap.
- **Both socket timeout and total deadline**: socket timeout bounds one read;
  a server could still send one byte every few seconds forever. The monotonic
  deadline bounds the whole download.
- **Final URL and content checks**: redirect policy validates hops, but checking
  the final response URL is cheap defense in depth. Content-Type catches HTML
  error pages; ZIP magic catches mislabeled content.
- **Error mapping uses repository context**: live probing showed GitHub's
  archive API returns `302` to codeload even for a nonexistent branch, and
  codeload returns `404`. So a `404` after metadata success means missing
  branch (if requested) or empty/default problem, not "repository not found".
- **No new dependencies**: urllib streaming, tempfile, dataclasses, http.client
  exceptions are all standard library.

### 4. Concepts to understand

| Concept | Meaning in this project |
|--------|-------------------------|
| Streaming download | Reading/writing the response in small chunks instead of loading the whole body into memory. |
| Socket timeout vs total deadline | `timeout=` limits one connect/read/write operation; the monotonic deadline limits the entire download across all chunks. |
| Content-Length | Header declaring body size in bytes. Useful as an early check, but it can be missing or wrong. |
| Chunked transfer | Server sends body in pieces without Content-Length; our streaming counter still caps it. |
| ZIP magic bytes | Files start with a signature: `PK\x03\x04` (normal), `PK\x05\x06` (empty archive), `PK\x07\x08` (spanned). Not proof of safety, but rejects HTML/text. |
| Monotonic clock | `time.monotonic()` never goes backwards, unlike wall-clock time; safe for measuring elapsed deadlines. |
| Unique temp file | `tempfile.NamedTemporaryFile(delete=False, dir=...)` creates an unpredictable name in a controlled directory; caller deletes it. |
| Context manager | `with opener.open(...) as response:` and `with temp_file:` ensure handles close on exceptions. |
| Exception hierarchy catch order | `HTTPError` is a subclass of `URLError`; catch specific first or mapping breaks. Our domain exceptions are caught before transport errors. |
| 404 after redirect | The HTTP error reports the final URL that returned 404 (codeload), so repository context is needed to explain it. |
| Dependency injection in tests | `FakeOpener` and `FakeStreamResponse` simulate success, redirects, slow reads, errors, and truncation without network. |

### 5. Important functions and classes

| Symbol | File | Purpose |
|--------|------|---------|
| `DownloadedArchive` | `repository_downloader.py` | Frozen result: temp archive `path`, `size_bytes`. |
| `build_archive_url` | `repository_downloader.py` | Builds GitHub zipball URL from validated repository fields. |
| `build_download_opener` | `repository_downloader.py` | Production opener with validated redirect handler. |
| `download_repository_archive` | `repository_downloader.py` | Main safe streaming download orchestration. |
| `_validate_download_response` | `repository_downloader.py` | Final URL, status, content type, Content-Length pre-check. |
| `_archive_not_found_error` | `repository_downloader.py` | Chooses `RepositoryEmptyError` vs `BranchNotFoundError`. |
| `_download_network_error` | `repository_downloader.py` | Maps network/read errors to `DownloadInterruptedError`. |
| `_remove_partial` | `repository_downloader.py` | Deletes partial temp file, logs cleanup failure. |
| `ArchiveTooLargeError`, `DownloadInterruptedError`, etc. | `github_errors.py` | Safe domain failures for download stage. |
| `ValidatingRedirectHandler`, `validate_redirect_target` | `github_service.py` | Reused redirect host validation and auth stripping. |
| `raise_for_github_http_error` | `github_service.py` | Shared 401/403/404/429/5xx translation; downloader passes its own 404 error. |

### 6. How the components communicate

```text
github_service.get_repository_metadata(ref)
   │  returns GitHubRepository(owner, repo, default_branch, branch)
   ▼
repository_downloader.download_repository_archive(repo, workspace_dir)
   │  build_archive_url(repo)
   │  GET via opener (ValidatingRedirectHandler)
   │  stream + validate + write temp zip
   │  returns DownloadedArchive OR raises GitHubImportError subclass
   ▼
Phase 3 archive_handler will receive DownloadedArchive.path
   │  and Phase 4 orchestrator deletes workspace_dir in finally
```

The downloader does not parse the ZIP central directory and does not extract
anything. It only ensures the download is bounded, safely fetched, and looks
like a ZIP.

### 7. Practical example

Live smoke check performed in Phase 2:

1. Metadata for `https://github.com/octocat/Hello-World` returned
   `default_branch='master'`, `branch='master'`.
2. `download_repository_archive(repo, workspace, timeout=15, max_seconds=30)`
   requested
   `https://api.github.com/repos/octocat/Hello-World/zipball/master`.
3. GitHub responded `302` to
   `https://codeload.github.com/octocat/Hello-World/legacy.zip/refs/heads/master`.
   The handler allowed codeload and stripped `Authorization`.
4. First 4 bytes were `PK\x03\x04`; archive size 387 bytes; returned a temp file
   in the workspace.
5. Requesting a missing branch `feature/does-not-exist` for the same repo
   produced `BranchNotFoundError` (`branch_not_found`) after codeload's 404.
6. Calling with `max_bytes=10` produced `ArchiveTooLargeError`
   (`archive_too_large`).

Live probes also confirmed the archive API accepted a slash-containing branch
(`stable/5.2.x`) and redirected to codeload with refs/heads/stable/5.2.x.

### 8. Common mistakes and debugging techniques

- **Mistake:** using `response.read()` with no argument. **Fix:** read a fixed
  chunk size in a loop and count bytes.
- **Mistake:** trusting `Content-Length` as the only size guard. **Fix:** also
  enforce while streaming (test with no header and with a lying header).
- **Mistake:** deleting a temp file while it is still open. On Windows this
  fails. **Fix:** close the file (context manager) before unlinking; our
  exception handlers run after the `with` unwinds.
- **Mistake:** catching `URLError` before `HTTPError`. `HTTPError` would be
  treated as a generic network failure and 404/401/429 mapping would be lost.
- **Mistake:** assuming a missing branch returns 404 from `api.github.com`.
  Live probing showed 302 to codeload, then 404 there.
- **Mistake:** only allowing `api.github.com` in the download opener. Valid
  GitHub archive requests redirect to `codeload.github.com`; the allowlist must
  include it (and nothing else).
- **Mistake:** testing `time` with real sleeps. **Fix:** use `override_settings`
  with a zero deadline, or patch `time.monotonic` with a controlled sequence.
- **Mistake:** reusing `FakeOpener` across subtests with a consumed response
  list. **Fix:** construct a fresh response/opener per subtest.
- **Debugging tip:** when a test fails with an unexpected `GitHubImportError`,
  assert `ctx.exception.code` and `.user_message` separately. Codes are stable;
  messages are for users.
- **Debugging tip:** inspect workspace contents in failing tests; a leftover
  partial file usually means cleanup ran while a handle was open or cleanup was
  skipped before the exception escaped.

### 9. Questions I should be able to answer independently

1. Why is streaming better than `response.read()` for this feature?
2. What does `opener.open(..., timeout=30)` actually limit, and what gap does
   the monotonic deadline close?
3. Why do we check both `Content-Length` and the actual streamed byte count?
4. Why is a ZIP magic check not enough to call an archive safe?
5. What happens to the temp archive when download succeeds? When it fails?
6. Why does the downloader take a `workspace_dir` instead of a full file path
   from the user?
7. Why did GitHub's archive request for a missing branch not return 404
   immediately? What did codeload return?
8. How does the downloader distinguish `BranchNotFoundError` from
   `RepositoryEmptyError`?
9. Why must the download opener allow both `api.github.com` and
   `codeload.github.com`, and how is the token kept away from codeload?
10. What happens if a server sends fewer bytes than Content-Length? More bytes
    than the configured maximum? An HTML page with status 200?
11. Which exception types are caught before `OSError`, and why does order
    matter?
12. How would you write a unit test for "read times out after the first chunk
    was written"? What must be true about the workspace afterwards?
13. Why is `DownloadedArchive` a frozen dataclass instead of a dict?
14. What is still missing after Phase 2 that prevents trusting the archive
    contents? (Answer: safe ZIP parsing/extraction limits in Phase 3.)

---

## Phase 3 — Secure Archive Extraction (and Upload Hardening)

### 1. What we implemented

- `analyzer/services/archive_handler.py`:
  - `ExtractionResult(extract_dir, file_count, extracted_bytes)` frozen
    dataclass.
  - `extract_archive(zip_path, destination_dir)` two-pass extractor:
    - requires an existing, empty destination;
    - validates every archive member before writing;
    - extracts only regular `.py` files (case-sensitive);
    - enforces entry/file/size/ratio limits from settings;
    - checks `realpath`/`commonpath`, streams in 64 KB chunks, verifies written
      sizes, and cleans the destination on any failure.
  - `find_effective_root(extracted_dir)` shared helper replacing the old
    view-local `_find_effective_root`.
- New settings in `codegraph/settings.py`:
  - `GITHUB_IMPORT_MAX_PATH_LENGTH = 512`;
  - `UPLOAD_MAX_ARCHIVE_BYTES = 50 * 1024 * 1024`.
- New safe errors in `analyzer/services/github_errors.py`:
  - `ArchiveExtractionError`, `ArchiveUnsafeError`, `ArchiveLimitError`,
    `NoPythonFilesError`.
- Hardened existing upload flow in `analyzer/views.py`:
  - uses `extract_archive` + `find_effective_root`;
  - removes local `_safe_extract` and `_find_effective_root`;
  - rejects `uploaded.size > settings.UPLOAD_MAX_ARCHIVE_BYTES` before
    creating a workspace;
  - writes uploaded bytes to fixed `<tmp>/upload.zip` instead of
    `uploaded.name`;
  - maps `NoPythonFilesError` to the existing user-facing message and other
    `GitHubImportError`s to `exc.user_message`, redirecting safely to index.
- 64 new archive-handler tests and 13 new upload-view tests
  (139 tests total passing).
- Note: removing the existing scanner traceback display in `views.py` remains
  planned for Phase 4; extraction errors now redirect with safe messages and
  never render tracebacks.

### 2. How the implementation works

1. `extract_archive(zip_path, destination_dir)`:
   - Rejects a missing/non-directory/empty-string destination with
     `ValueError`.
   - Rejects a non-empty destination with `ValueError` **before opening the
     archive**, leaving existing files untouched.
   - Resolves the destination with `os.path.realpath` and enforces all limits
     from `GITHUB_IMPORT_MAX_*` settings.
2. **Pass 1 — validate everything (`_validate_archive`):**
   - Reads `zf.infolist()` and rejects archives with more than
     `GITHUB_IMPORT_MAX_ENTRIES` entries (all entries, including dirs and
     non-Python files).
   - For every entry, validates the name:
     - rejects empty names, leading `/`, `//`/empty segments, `.`/`..`
       segments, backslashes, colons, control chars (including NUL/DEL), and
       Windows-forbidden chars `< > " | ? *`;
     - rejects segments ending in `.` or space, Windows reserved names
       (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`, case-insensitive,
       including with extensions before checking the stem);
     - rejects paths over `GITHUB_IMPORT_MAX_PATH_LENGTH` bytes, segments over
       255 UTF-8 bytes, and depth over 50 segments;
     - rejects percent-encoded traversal/separator/control tricks (e.g.
       `%2e%2e`, `%2f`, `%5c`) by inspecting `urllib.parse.unquote(segment)`
       without ever URL-decoding actual paths.
   - Validates entry type from `external_attr >> 16` using `stat.S_IFMT`:
     - accepts zero type bits (common on Windows-created zips), `S_IFREG`
       for files, `S_IFDIR` for names ending `/`;
     - rejects symlinks, FIFOs, devices, sockets, mismatched modes, and
       directory entries with nonzero content size.
   - Rejects flag bits `0x41` (encrypted / strong encryption) and any
     compression method other than stored or deflate.
   - Detects duplicate/case-insensitive conflicts and file-vs-directory
     conflicts by casefolded path segments, including implied parent
     directories (an explicit directory entry matching an implied directory is
     allowed; duplicate explicit entries are rejected).
   - Selects regular files whose name ends exactly in `.py` (uppercase `.PY`
     is not selected). Raises `NoPythonFilesError` if none are selected.
   - Enforces `GITHUB_IMPORT_MAX_FILES` on selected `.py` files only, then
     checks declared per-file size, declared total size, and compression ratio
     (`file_size / compress_size`) for files at or above the 1 MiB floor
     (`>= 1024 * 1024` bytes) against `GITHUB_IMPORT_MAX_COMPRESSION_RATIO`.
3. **Pass 2 — extract only selected `.py` files (`_extract_files`):**
   - Builds target path from validated segments, checks `realpath` against the
     destination via `commonpath`, creates parent directories, re-checks after
     `makedirs`, and opens with `open(target, 'xb')` (no overwrite, no execute
     bits).
   - Streams from `zf.open(info, 'r')` in 64 KB chunks, counting actual bytes
     per file and overall; raises `ArchiveLimitError` if actual data exceeds
     single/total limits.
   - Verifies bytes written equal `ZipInfo.file_size`; mismatch raises
     `ArchiveExtractionError`.
   - Returns `ExtractionResult(extract_dir=<real base>, file_count=...,
     extracted_bytes=...)`.
4. `extract_archive` catches corrupt ZIP/CRC/zlib/Runtime/OSError failures
   and converts them to safe `ArchiveExtractionError`; domain errors retain
   their specific class. On every failure (including unexpected exceptions),
   `_cleanup_directory` removes all files/directories inside the destination,
   logging cleanup failures and re-raising the original failure.
5. `find_effective_root(extracted_dir)` ignores `__MACOSX*` entries and returns
   the single top-level directory if exactly one remains, else the extract dir.
6. Existing upload view:
   - validates presence/extension/size;
   - creates temp workspace, writes to fixed `upload.zip`, creates empty
     `extracted/`;
   - calls `extract_archive` inside try/except; `NoPythonFilesError` uses the
     old no-`.py` message; other `GitHubImportError`s use `exc.user_message`;
   - scans `find_effective_root(...)`, saves `Scan`, redirects to graph;
   - `finally` removes the temp workspace whether upload succeeds or fails.

### 3. Why we implemented it this way

- **Validate before writing**: a malicious archive cannot leave partial files
  or trigger filesystem effects during validation; all entries (including
  directories/non-Python entries) are checked first.
- **Only extract `.py`**: the scanner only parses Python files; skipping
  README/assets/binaries shrinks attack surface, disk usage, and avoids
  writing executable/HTML content. Non-Python entries still count toward
  entry/conflict validation but are never decompressed.
- **Strict path rules**: ZIP-slip, absolute paths, Windows drive/ADS syntax,
  reserved device names, trailing dots/spaces, control chars, and encoded
  traversal are common archive attacks/evasion tricks. Rejecting the whole
  archive is safer than silently skipping entries.
- **Casefold + conflict detection**: Windows/macOS filesystems are commonly
  case-insensitive; `A.py` vs `a.py` or a file used as a parent directory can
  overwrite or fail unpredictably. Detect before writing.
- **Declared limits + streaming counters**: declarations can lie; actual byte
  counts while reading compressed data are the hard cap. Declared-size checks
  fail fast before extraction; streaming checks stop decompression bombs.
- **Ratio floor of 1 MiB**: tiny highly compressible files naturally have huge
  ratios; applying ratio limits only from 1 MiB avoids false positives on small
  source files while still stopping large bombs (e.g., 1 MiB zeros deflates
  >1000:1).
- **`'xb'` + realpath/commonpath**: even with validated names, defense in
  depth ensures targets stay inside the destination and no file is overwritten.
- **Clean destination on failure**: callers get an all-or-nothing result and
  can reuse/remove the workspace; cleanup logs rather than masking the original
  safe error.
- **Shared extractor for uploads**: existing zip upload had path-checks but
  extracted all file types, used `uploaded.name` as a temp filename, had no
  upload size cap, and lacked bomb/symlink/duplicate protections. Reusing the
  same extractor closes those gaps while preserving the user-facing no-`.py`
  message and scan flow.
- **Fixed `upload.zip` filename**: no user-controlled filename ever enters a
  filesystem path; server-generated temp dir + fixed child name.
- **No new dependencies**: `zipfile`, `stat`, `zlib`, `os.path`, `dataclasses`
  are standard library.

### 4. Concepts to understand

| Concept | Meaning in this project |
|---------|-------------------------|
| ZIP-slip | A ZIP entry name like `../evil.py` that tries to escape the extraction directory when joined to it. |
| Two-pass extraction | First pass validates every `ZipInfo` and builds a plan; second pass writes only approved files. |
| `ZipInfo.is_dir()` | True when the entry name ends with `/`; directory entries are validated but not written directly (parents created as needed). |
| `external_attr >> 16` | Upper 16 bits store Unix-style mode bits; `stat.S_IFMT` extracts type (regular, directory, symlink, etc.). |
| General purpose flag bits | `flag_bits & 0x41` detects traditional/strong encryption; data-descriptor (0x08) and UTF-8 (0x800) bits are normal and ignored. |
| Compression methods | ZIP numbers like stored (0), deflate (8), bzip2 (12), lzma (14); only stored/deflate are accepted. |
| Compression ratio | Uncompressed size / compressed size; checked from declared sizes with a 1 MiB floor. |
| Declared vs actual sizes | `ZipInfo.file_size` is metadata that could lie; streaming byte counters enforce real limits while decompressing. |
| `realpath` + `commonpath` | Resolves path and verifies target stays under the destination root, rejecting escapes or different drives. |
| `open(..., 'xb')` | Exclusive create mode: fails if target exists, creates regular file without execute bits. |
| Casefold conflict | Treating `A.py` and `a.py` as the same path for collision checks (case-insensitive filesystems). |
| Cleanup ownership | `extract_archive` cleans its destination contents on failure; the caller/orchestrator deletes the whole workspace in `finally`. |
| `__MACOSX` metadata | Junk top-level folder sometimes added by macOS ZIP tools; ignored by `find_effective_root`. |
| Test fixture quirks (Windows) | `ZipInfo(filename)` on Windows replaces `\` with `/` and truncates at NUL; tests preserve raw names via direct validator tests and understand what `zipfile` exposes. |

### 5. Important functions and classes

| Symbol | File | Purpose |
|--------|------|---------|
| `ExtractionResult` | `archive_handler.py` | Frozen result: `extract_dir`, `file_count`, `extracted_bytes`. |
| `extract_archive` | `archive_handler.py` | Public two-pass safe extractor with destination validation and failure cleanup. |
| `find_effective_root` | `archive_handler.py` | Unwraps a single top-level folder, ignoring `__MACOSX*`. |
| `_validate_archive` | `archive_handler.py` | First pass: entry cap, names, types, encoding, conflicts, `.py` selection, declared limits/ratio. |
| `_validate_member_path` / `_validate_segment` | `archive_handler.py` | Enforces path traversal/Windows/control/encoded/name-length/depth/reserved-name rules. |
| `_validate_member_type` | `archive_handler.py` | Rejects symlinks/special files/inconsistent dirs using `stat.S_IFMT`. |
| `_validate_member_encoding` | `archive_handler.py` | Rejects encrypted entries and unsupported compression methods. |
| `_register_file` / `_register_directory` | `archive_handler.py` | Duplicate/casefold/file-vs-directory conflict detection. |
| `_extract_files` | `archive_handler.py` | Second pass: realpath checks, streaming extraction, actual byte limits, size verification. |
| `_cleanup_directory` | `archive_handler.py` | Removes destination contents after failure; logs cleanup errors. |
| `ArchiveExtractionError` / `ArchiveUnsafeError` / `ArchiveLimitError` / `NoPythonFilesError` | `github_errors.py` | Safe domain errors for extraction, unsafe archive, limits, and no Python files. |
| `_format_upload_limit` | `views.py` | Formats upload cap for the user-facing too-large message. |
| `analyze` (upload branch) | `views.py` | Hardened upload flow using shared extractor, size cap, fixed filename, safe messages. |

### 6. How the components communicate

```text
Phase 2 downloader (DownloadedArchive.path) ──┐
or existing upload request bytes ─────────────┤
                                              ▼
                     workspace/extract_dir (existing, empty)
                                              │
                                              ▼
                        archive_handler.extract_archive(zip_path, dest)
                          ├─ ValueError if dest misuse (untouched)
                          ├─ GitHubImportError subclass (dest cleaned):
                          │    NoPythonFilesError / ArchiveUnsafeError /
                          │    ArchiveLimitError / ArchiveExtractionError
                          └─ ExtractionResult(extract_dir, file_count, extracted_bytes)
                                              │
                                              ▼
                       archive_handler.find_effective_root(result.extract_dir)
                                              │
                                              ▼
                       scan_project(root) → Scan → redirect to graph_detail
                                              │
                                              ▼
                       caller finally: shutil.rmtree(workspace)
```

`extract_archive` knows nothing about Django views or GitHub; it only handles
local ZIP files and the caller's destination. The view/orchestrator maps domain
errors to messages and owns the surrounding temp workspace.

### 7. Practical example

Example archive:

```text
repo-main/
    __init__.py        (empty)
    app.py             ("def run():\n    return 1\n")
    README.md          (ignored)
```

`extract_archive` validates all three entries (entry count 3, paths safe,
regular/dir types, no encryption/compression issues, no conflicts), selects
only `repo-main/__init__.py` and `repo-main/app.py`, rejects nothing, writes
those two files, and returns:

```text
ExtractionResult(
    extract_dir=<realpath of destination>,
    file_count=2,
    extracted_bytes=len(b"def run():\n    return 1\n"),
)
```

`find_effective_root(result.extract_dir)` sees only `repo-main` and returns
`<destination>/repo-main`, so `scan_project` scans inside the wrapper.

If the same archive instead also contained `../evil.py`, pass 1 raises
`ArchiveUnsafeError` before writing anything; the destination stays empty.
If `app.py` compressed to a tiny stream with declared size 5 MiB and ratio
> limit, pass 1 raises `ArchiveLimitError` before decompressing. If declared
sizes look fine but CRC fails during pass 2, the partially written file(s) are
removed and `ArchiveExtractionError` is raised.

### 8. Common mistakes and debugging techniques

- **Mistake:** validating names only while writing files. **Fix:** validate all
  entries in pass 1 before creating any files/directories; a later malicious
  entry must prevent earlier safe files from being written.
- **Mistake:** validating only file entries and skipping directories.
  **Fix:** validate directory names/types too; malicious/conflicting directory
  entries can create bad paths or conflict with files.
- **Mistake:** trusting `info.is_dir()` alone for directory type.
  **Fix:** check `external_attr` mode bits with `stat.S_IFMT`; reject symlinks
  and special files even if named `.py`.
- **Mistake:** assuming `ZipInfo.file_size` is true. **Fix:** enforce limits on
  declared metadata **and** on actual streamed bytes; verify written size
  matches declared size.
- **Mistake:** applying compression-ratio limits to tiny files. **Fix:** use
  the 1 MiB floor (`file_size >= 1024*1024`) so highly compressible small
  source files are not false positives.
- **Mistake:** treating explicit directory entries as duplicates when earlier
  files implied the same directory. **Fix:** track implied dirs vs explicitly
  declared dirs (`dir` vs `explicit_dir`) so normal ZIPs with directory entries
  work in any order, while two explicit duplicates are rejected.
- **Mistake on Windows tests:** constructing `ZipInfo('pkg\\evil.py')` and
  expecting the raw backslash in `info.filename`. **Fix:** understand
  `zipfile` normalizes `\` to `/` on Windows when reading/writing names; test
  the validator directly with a filename object for backslash/NUL rules, and
  keep traversal (`..`) checks platform-independent.
- **Mistake:** directory fixture created with deflate has nonzero
  `compress_size` for empty data. **Fix:** directories only need
  `file_size == 0`; compressed size of an empty deflate stream is not content.
- **Mistake:** opening the destination only after checking archive entries.
  **Fix:** validate destination is an existing empty directory first; raise
  `ValueError` before touching it or reading the ZIP so non-empty user data is
  untouched.
- **Mistake:** deleting the destination directory itself on failure.
  **Fix:** clear its contents (`_cleanup_directory`) and preserve the
  caller-owned directory.
- **Mistake:** leaving partial files if extraction fails mid-way (e.g., CRC
  error on a later file). **Fix:** wrap the whole extraction, clean destination
  contents on `GitHubImportError`, known corruption errors, and unexpected
  exceptions.
- **Mistake:** using `uploaded.name` in `os.path.join(tmp_dir, ...)`.
  **Fix:** write to fixed `<tmp>/upload.zip`; keep user filename only as a
  display label.
- **Test infrastructure gotcha:** Django test client following redirects
  renders `graph.html`, which uses `{% static %}`; with WhiteNoise manifest
  storage enabled this fails unless staticfiles were collected. **Fix in
  tests:** `@override_settings(STORAGES=...)` using plain
  `StaticFilesStorage` and `FileSystemStorage` for test rendering.
- **Debugging tip:** after any failure test, assert `os.listdir(destination)
  == []`; leftover files usually indicate cleanup wasn't reached or an open
  handle prevented deletion (especially Windows).
- **Debugging tip:** check the exception class/code and `user_message`
  separately; safe messages should never include archive entry names, paths,
  tokens, or tracebacks.

### 9. Questions I should be able to answer independently

1. Why does `extract_archive` validate all entries before writing any file?
2. What happens if an archive has one safe `ok.py` followed by `../evil.py`?
   Why must `ok.py` not be extracted?
3. Why validate directory entries too, not just `.py` files?
4. How do you distinguish a regular file, directory, symlink, and FIFO in ZIP
   metadata? Which `stat` masks are involved?
5. Why is checking `info.is_dir()` alone insufficient for safety?
6. What flag bits indicate encryption? Why allow `0x08`/`0x800`?
7. Why do we reject bzip2/lzma compression even if Python can decompress it?
8. Why are both declared sizes and live streaming counters needed?
9. How does the compression-ratio guard use the 1 MiB floor, and why?
10. Why are `.py`-only files counted for file/size/ratio limits while non-.py
    entries still count for the entry limit?
11. Why does the extractor reject `A.py` and `a.py` together?
12. What is the difference between an implied directory and an explicit
    directory entry in conflict tracking? Why does the order matter?
13. Why is the destination required to be empty, and what happens to a
    non-empty destination on `ValueError`?
14. How does `'xb'` + `realpath`/`commonpath` provide defense in depth?
15. Why do we clean destination contents instead of deleting the destination
    directory? What happens if cleanup itself fails?
16. What changed for existing ZIP uploads in Phase 3, and what stayed the
    same? (Answer: shared hardened extractor, size cap, fixed temp filename,
    safe messages; same scan/Save/redirect flow and no-`.py` message.)
17. Why does the upload view still use `uploaded.name` for `Scan.name`/label
    but not for any filesystem path?
18. What remains for Phase 4 before a GitHub import can run end-to-end?
    (Answer: orchestrator owning temp workspace, view/URL, scanner reuse,
    logging/generic error handling, and traceback removal.)

---

## Phase 4 — GitHub Import Orchestration & View

### 1. What we implemented

- `analyzer/services/github_import.py`:
  - `GitHubImportResult(repository, scan_result)` frozen dataclass with
    `scan_name` (`owner/repo`) and `source_label`
    (`github.com/owner/repo@branch`, truncated to 255 characters).
  - `import_github_repository(repo_url)` orchestrates the full pipeline:
    URL validation → metadata fetch → per-import temp workspace → secure
    download → secure extraction → effective root → `scan_project`.
  - Single workspace owner: creates `tempfile.mkdtemp(prefix='codegraph_github_')`
    with `download/` and `extracted/` subdirectories, removes the workspace in
    `finally` via `_remove_workspace`, and logs cleanup failures without masking
    the result or exception. Metadata runs before workspace creation.
- `analyzer/views.py`:
  - New `@login_required`, POST-only `github_import` view reading
    `github_url`; stores imported stats/result in the existing `Scan` model and
    redirects to `graph_detail`.
  - Expected `GitHubImportError`s display `exc.user_message`; unexpected errors
    are logged with `logger.exception(...)` and show a generic safe message.
  - The upload/sample scanner failure path no longer renders the raw traceback:
    it logs server-side and redirects to index with a generic message. Removed
    `traceback` import and raw `scan_error.html` render (template remains on
    disk unused).
- `analyzer/urls.py`: added `import/github/` named `github_import`.
- `codegraph/urls.py`: corrected analyzer mount from `path('analyzer', ...)`
  to `path('analyzer/', ...)` so the route is `/analyzer/import/github/`
  instead of `/analyzerimport/github/`.
- Tests:
  - `analyzer/tests/test_github_import.py` — 11 orchestrator tests.
  - `analyzer/tests/test_github_import_views.py` — 9 view/route tests.
  - `analyzer/tests/test_upload_views.py` — added 1 scanner-failure regression
    test (now 14 tests).
  - Focused run: **34 tests OK**; full suite: **160 tests OK**;
    `manage.py check`: no issues.

### 2. How the implementation works

**Step A — Orchestrator (`import_github_repository`)**

1. Call `parse_github_url(repo_url)` → validated `GitHubRepoRef`.
   Invalid URLs raise `InvalidGitHubURLError` before any network/temp work.
2. Call `get_repository_metadata(ref)` → `GitHubRepository` with resolved
   branch. Expected failures (not found, private, rate limit, network, etc.)
   raise safe `GitHubImportError` subclasses before a workspace exists.
3. Create workspace `tempfile.mkdtemp(prefix='codegraph_github_')` and inside it
   `download/` and `extracted/`.
4. `download_repository_archive(repository, download_dir)` streams the archive
   to a unique temp file.
5. `extract_archive(downloaded.path, extract_dir)` validates and extracts only
   `.py` files into the empty `extracted/` directory.
6. `find_effective_root(extraction.extract_dir)` unwraps a single top-level
   wrapper folder if present.
7. `scan_project(root_path)` runs the existing AST-only scanner.
8. Return `GitHubImportResult(repository, scan_result)`.
9. `finally`: `_remove_workspace(workspace)` removes the entire workspace
   (download + extracted files + archive) on success, expected failure, and
   unexpected failure. `FileNotFoundError` is ignored; other `OSError`s are
   logged as warnings without replacing the returned result or raised error.

**Step B — View (`github_import`)**

1. Non-POST requests redirect to `index`; unauthenticated users are redirected
   to login by `@login_required`.
2. Read `github_url = request.POST.get('github_url', '')`.
3. Call `import_github_repository(repo_url)`.
4. On success, read `stats = imported.scan_result['stats']` and create `Scan`
   owned by `request.user` with:
   - `name = imported.scan_name` (`owner/repo`)
   - `source_label = imported.source_label` (`github.com/owner/repo@branch`)
   - `total_files`, `total_nodes`, `total_edges`, `dead_code_count`,
     `cycle_count` from stats
   - `result_json = imported.scan_result`
5. Redirect to `graph_detail` with the new scan id.
6. On `GitHubImportError`: `messages.error(request, exc.user_message)` and
   redirect to index.
7. On any other `Exception`: log full traceback server-side with
   `logger.exception(...)`, show the generic import error message, redirect to
   index. Never expose exception text or tracebacks to the browser.

**Step C — Upload/sample scanner failure hardening**

- The scanner call in `analyze` now catches `Exception`, calls
  `logger.exception('Unexpected error while scanning a project.')`, adds the
  generic message "Something went wrong while analyzing that project. Try
  again.", and redirects to index. The raw traceback render and `traceback`
  import were removed; temp workspace cleanup still happens in `finally`.

### 3. Why we implemented it this way

- **Single workspace owner:** Each import creates exactly one temp directory
  with two fixed subdirectories. The orchestrator alone deletes it in `finally`,
  so success and every failure path share one cleanup mechanism and partial
  files cannot leak.
- **Metadata before workspace:** Invalid URLs, missing repos, private repos,
  and rate limits fail without creating temp directories; this is faster and
  reduces filesystem churn.
- **Frozen result dataclass:** The view receives a small immutable object with
  the validated repository metadata and scan result; name/label derivation stays
  in one testable place, including the 255-character label cap.
- **Reuse existing model/graph:** `Scan` stores the exact same `result_json`
  and stats shape as sample/upload scans, so `graph_detail` and history work
  unchanged and no schema migration was needed.
- **Expected vs unexpected errors:** `GitHubImportError` subclasses already
  carry safe, actionable user messages from Phases 1–3. Anything else is a
  server bug; logging it server-side and showing a generic message prevents
  leaking internals, tokens, or stack traces.
- **Remove traceback exposure everywhere on analysis paths:** The upload/sample
  path previously rendered `scan_error.html` with a raw traceback. Handling it
  with logging + generic message makes both analysis entry points follow the
  same security rule.
- **URL mount correction:** The pre-existing `path('analyzer', include(...))`
  lacked a trailing slash and concatenated route strings (producing
  `/analyzerimport/github/`). Correcting the mount to `analyzer/` yields clean
  `/analyzer/...` URLs; URL reversing in templates/tests automatically followed.
- **Unexpected errors propagate from orchestrator:** Workspace cleanup still
  runs in `finally`, then the original exception reaches the view, which logs
  it with context. The orchestrator does not swallow bugs or produce duplicate
  logs.

### 4. Concepts to understand

| Concept | Meaning in this project |
|---------|-------------------------|
| Orchestrator | Coordinates several services (metadata, download, extract, scan) without duplicating their logic. |
| Workspace ownership | Exactly one function creates and deletes the temp directory; helpers only use caller-provided directories. |
| `try/finally` cleanup | Guarantees workspace deletion on success, expected domain errors, and unexpected exceptions alike. |
| Cleanup logging without masking | A failed `shutil.rmtree` logs a warning but does not replace the real result/error. |
| Frozen dataclass | `GitHubImportResult` prevents downstream mutation and expresses an immutable pipeline result. |
| POST-only + `@login_required` | State-changing import requires authentication and CSRF-protected POST; GET redirects to index. |
| Django messages | One-shot user notifications stored in the session; safe error strings are passed to `messages.error`. |
| `logger.exception` | Logs an exception message with the full traceback to server logs (not to the HTTP response). |
| Generic user error | Stable message shown to users for unexpected failures; details remain server-side. |
| `reverse` / `{% url %}` | Resolve route names to URLs; avoids hardcoding paths and kept working when the mount slash was fixed. |
| Route include prefix | `path('analyzer/', include('analyzer.urls'))` joins the prefix and child routes; missing trailing slash concatenates them. |
| No code execution | Extraction writes `.py` text only; `scan_project` parses with `ast` and never imports/executes repository code. |
| Test-only storage override | `STORAGES` override uses plain `StaticFilesStorage` so templates render in tests without collected WhiteNoise manifests. |

### 5. Important functions and classes

| Symbol | File | Purpose |
|--------|------|---------|
| `GitHubImportResult` | `github_import.py` | Frozen result holding `repository`, `scan_result`; derives `scan_name` and bounded `source_label`. |
| `import_github_repository` | `github_import.py` | Full pipeline orchestrator with single workspace ownership and `finally` cleanup. |
| `_remove_workspace` | `github_import.py` | Deletes workspace recursively; ignores missing dirs, logs other errors. |
| `github_import` | `views.py` | Login-protected POST view: import, persist `Scan`, redirect to graph, map safe errors. |
| `analyze` | `views.py` | Existing sample/upload flow; upload hardened in Phase 3; scanner errors now logged + generic redirect. |
| `logger` | `views.py` | Module logger used for unexpected import/scan failures. |
| URL route `github_import` | `urls.py` / `codegraph/urls.py` | `/analyzer/import/github/` named `analyzer:github_import`. |
| `scan_error.html` | templates | Now unused legacy traceback template; not rendered by views. |

### 6. How the components communicate

```text
POST /analyzer/import/github/   (github_url, login required, CSRF)
   │
   ▼
views.github_import
   │  calls import_github_repository(repo_url)
   ▼
github_import.import_github_repository
   ├─ parse_github_url → GitHubRepoRef            (safe error on bad URL)
   ├─ get_repository_metadata → GitHubRepository  (safe error; no workspace yet)
   ├─ mkdtemp(workspace)
   │    ├─ download_repository_archive → DownloadedArchive
   │    ├─ extract_archive → ExtractionResult
   │    ├─ find_effective_root → root_path
   │    └─ scan_project(root_path) → scan_result
   │  finally: _remove_workspace(workspace)
   └─ returns GitHubImportResult(repository, scan_result)
   │
   ▼
views.github_import
   ├─ success: Scan.objects.create(...) → redirect graph_detail
   ├─ GitHubImportError: messages.error(exc.user_message) → redirect index
   └─ Exception: logger.exception(...) + generic message → redirect index
```

`github_import.py` knows nothing about HTTP/templates/DB; the view knows nothing
about download hosts, ZIP validation, or temp directory layout. Each service
keeps its own trust boundary and safe errors.

### 7. Practical example

Request:

```text
POST /analyzer/import/github/
github_url=https://github.com/octocat/Hello-World/tree/feature/demo
```

1. `parse_github_url` → `GitHubRepoRef('octocat', 'Hello-World',
   requested_branch='feature/demo')`.
2. Metadata returns public repo with chosen `branch='feature/demo'`.
3. Workspace `/tmp/codegraph_github_xxxx/` gets `download/` and `extracted/`.
4. Downloader writes `download/github_archive_yyyy.zip`; extractor writes only
   `.py` files into `extracted/`; `find_effective_root` unwraps the archive's
   top-level folder if present.
5. Scanner returns nodes/edges/stats.
6. `finally` deletes `/tmp/codegraph_github_xxxx/` entirely.
7. View creates `Scan` with `name='octocat/Hello-World'`,
   `source_label='github.com/octocat/Hello-World@feature/demo'`, stats, and
   `result_json`; redirects to `/analyzer/graph/<pk>/`.
8. If GitHub returns 404, view shows the safe message from
   `RepositoryNotFoundError` and no `Scan` is created; if the scanner raises an
   unexpected `RuntimeError`, the workspace is still removed, the traceback is
   logged server-side, and the user sees only the generic import error.

### 8. Common mistakes and debugging techniques

- **Mistake:** creating a temp workspace before validation/metadata. **Fix:**
  parse/validate URL and fetch metadata first; create workspace only when the
  pipeline will actually download something.
- **Mistake:** cleaning up in multiple `except` branches. **Fix:** one `finally`
  around the whole workspace body; cleanup cannot be skipped by an early return
  or an unexpected exception.
- **Mistake:** letting cleanup failure replace the original error/result.
  **Fix:** catch `OSError` in `_remove_workspace`, log a warning, and continue.
- **Mistake:** catching unexpected exceptions in the orchestrator and returning
  a fake result. **Fix:** let unexpected exceptions propagate after `finally`;
  the view logs them with `logger.exception` and shows a generic message.
- **Mistake:** displaying exception text or tracebacks to users. **Fix:** use
  only `exc.user_message` for expected `GitHubImportError`s and a fixed generic
  string for everything else; raw tracebacks are removed from the upload path
  too.
- **Mistake:** hardcoding `/analyzer/...` assumptions without checking the URL
  mount. **Fix:** test `reverse('analyzer:github_import')`; a missing trailing
  slash on `include` concatenated `/analyzer` + `import/github/` into
  `/analyzerimport/github/`.
- **Mistake:** calling a view with GET to trigger import. **Fix:** view is
  POST-only; GET redirects to index, and tests assert the import function is not
  called.
- **Mistake:** using the raw submitted URL for `scan.name`/`source_label`.
  **Fix:** derive name/label from validated `GitHubRepository`
  (`owner/repo`, `github.com/owner/repo@branch`) with label bounded to 255.
- **Test-infrastructure gotcha:** template rendering tests need
  `@override_settings(STORAGES=...)` with plain `StaticFilesStorage` to avoid
  WhiteNoise manifest lookup errors; production settings are unchanged.
- **Test-infrastructure gotcha:** patching `tempfile.mkdtemp` affects the shared
  stdlib module; tests save the real function, redirect only the temp parent,
  and restore via `addCleanup`/context manager.
- **Debugging tip:** after any orchestrator test, assert the control temp parent
  is empty; a leftover directory means the `finally` cleanup failed or wasn't
  reached (often an open file handle on Windows).
- **Debugging tip:** an unexpected error test response containing the raw
  exception string means the view is leaking details; check that only
  `logger.exception` receives the exception and the browser gets the fixed
  generic message.

### 9. Questions I should be able to answer independently

1. Why does `import_github_repository` fetch metadata before creating the temp
   workspace, and what does that save on invalid/missing repos?
2. What exactly is inside the workspace, and which function is responsible for
   deleting it on success and failure?
3. Why is cleanup in a single `finally` better than cleanup in each `except`
   block?
4. What happens if `shutil.rmtree` raises `OSError` during cleanup? What does
   the user see, and what is logged?
5. Why does an unexpected scanner error propagate out of the orchestrator
   instead of being swallowed there?
6. How does the view distinguish expected `GitHubImportError`s from unexpected
   exceptions, and what does it show/log for each?
7. Why does `github_import` reject GET requests, and what does `@login_required`
   add for unauthenticated POSTs?
8. Where do `Scan.name`, `Scan.source_label`, stats, and `result_json` come
   from in a GitHub import, and why is no schema change needed?
9. Why is the `source_label` truncated, and where is the 255-character bound
   enforced?
10. How did the missing slash in `path('analyzer', include(...))` affect URL
    reversing, and why did fixing it not require template edits?
11. Why is removing raw traceback rendering from the existing upload path a
    security fix as well as a UX change?
12. What did the full view integration test prove about repository code
    execution and temp cleanup? (Answer: a marker-writing `.py` file never ran,
    and the temp parent was empty after the import.)

---

## Phase 5 — GitHub Import Frontend Card & Loading State

### 1. What we implemented

- `analyzer/templates/analyzer/index.html`:
  - Added a third card, "3. Import from GitHub", alongside the existing sample
    and upload cards.
  - Added form posting field `github_url` to
    `{% url 'analyzer:github_import' %}` with CSRF token, `type="url"`,
    `required`, `maxlength="2048"` (matching `MAX_URL_LENGTH`), placeholder
    `https://github.com/owner/repository`, helper hint for public repos and
    `/tree/<branch>`, submit button, and `role="status" aria-live="polite"`
    loading status line.
  - Added `{% load static %}` and deferred `analyzer/js/import.js` script via a
    new `extra_scripts` block.
- `analyzer/templates/analyzer/base.html`:
  - Added an empty `{% block extra_scripts %}{% endblock %}` before `</body>`
    so page-specific scripts can load without affecting other templates.
- `analyzer/static/analyzer/js/import.js`:
  - Finds the GitHub form via `data-github-import-form`.
  - On submit: prevents double submission, disables the button, swaps button
    text using `data-loading-text` (`dataset.loadingText`), adds `is-loading`
    and `aria-busy` to the form, and updates the status line.
  - On `pageshow` with `event.persisted`, resets the loading state for browser
    back/forward-cache navigation.
- `analyzer/static/analyzer/css/style.css`:
  - Updated card grid to `repeat(auto-fit, minmax(250px, 1fr))`.
  - Styled `.github-import-form`, `.github-url-input` (including focus and
    placeholder), `.import-status`, disabled buttons, `.is-loading` input, and
    `.sr-only` label.
- Added `analyzer/tests/test_github_import_ui.py` — 5 tests.

### 2. How the implementation works

1. Logged-in user opens `/analyzer/index/` (or history, which reuses the same
   template). Three cards are rendered: sample, upload, GitHub import.
2. GitHub form submits a normal POST to `/analyzer/import/github/` with
   `github_url` and the CSRF token.
3. Browser native validation checks `type="url"`, `required`, and
   `maxlength="2048"` before submit. JS does not replace server validation.
4. On valid submit, `import.js` immediately switches the button to a disabled
   loading state and announces a status message to assistive technology.
5. The server runs the Phase 4 import flow; on success it redirects directly to
   the graph, on expected error it redirects to index and shows a Django error
   message; on unexpected error it logs server-side and shows a generic message.
6. If the user navigates back via bfcache, `pageshow` resets the button/status
   to its normal state.

### 3. Why we implemented it this way

- **Progressive enhancement:** The form works as a normal POST/redirect form
  without JavaScript; `import.js` only improves feedback during the synchronous
  import request.
- **Same field/route contract:** Field remains `github_url`, action remains
  `analyzer:github_import`; no backend contract changes were needed.
- **Match existing URL limit:** `maxlength="2048"` mirrors the server's
  `MAX_URL_LENGTH` constant as a UX hint; server parsing remains authoritative.
- **Accessible loading feedback:** `role="status"` + `aria-live="polite"` and
  `aria-busy` communicate progress, while disabling the submit button prevents
  accidental double imports.
- **Minimal layout change:** Adding a third card fits the existing dashboard;
  `auto-fit` grid wraps naturally on narrower screens and the existing 760px
  breakpoint collapses to one column.
- **Small base template hook:** `extra_scripts` keeps script inclusion clean
  and page-scoped instead of putting scripts inline or loading `import.js` on
  every page.

### 4. Concepts to understand

| Concept | Meaning in this project |
|---------|-------------------------|
| Progressive enhancement | Core workflow is a plain HTML form; JavaScript adds loading feedback only. |
| Native HTML validation | `type="url"`, `required`, and `maxlength` let the browser block obvious invalid input before POST; server still validates. |
| `defer` script | Downloads script without blocking HTML parsing and runs after the document is parsed. |
| `dataset.loadingText` | JS camelCase property reading the `data-loading-text` attribute from the form. |
| Double-submit guard | `submitting` flag + disabled button prevents duplicate imports from repeated clicks. |
| `aria-busy` / `aria-live` | Accessibility attributes announcing that import is in progress. |
| bfcache / `pageshow` | Browsers may restore a previous page from memory; `event.persisted` detects this and resets loading UI. |
| `auto-fit` grid | CSS grid columns fit as many 250px+ cards as space allows and wrap otherwise. |
| `.sr-only` | Visually hides a label while keeping it available to screen readers. |

### 5. Important functions and classes

| Symbol | File | Purpose |
|--------|------|---------|
| GitHub import card/form | `index.html` | Collects `github_url` and posts to `analyzer:github_import`. |
| `data-github-import-form` / `data-github-import-submit` / `data-github-import-status` | `index.html`, `import.js` | Stable hooks connecting markup and JS without relying on layout classes. |
| `setLoading` | `import.js` | Toggles disabled/loading text, form class, `aria-busy`, and status text. |
| submit handler | `import.js` | Prevents double submit and activates loading state. |
| `pageshow` handler | `import.js` | Restores form state after bfcache navigation. |
| `.github-url-input`, `.import-status`, `.btn:disabled` | `style.css` | Visual styling for the new form and loading state. |
| `extra_scripts` block | `base.html` | Page-scoped script insertion point. |

### 6. How the components communicate

```text
index.html (GitHub card form)
   │  POST /analyzer/import/github/  (github_url + CSRF)
   ▼
import.js (defer)
   │  submit: validate, disable button, show status, set aria-busy
   ▼
views.github_import → Phase 4 pipeline → Scan/graph or safe error redirect
   │
   ▼
back navigation: pageshow(persisted) → reset loading UI
```

### 7. Practical example

1. User logs in and refreshes `/analyzer/index/`; the third card appears with the
   example placeholder and "Import from GitHub" button.
2. User pastes `https://github.com/octocat/Hello-World` and clicks submit.
3. Browser checks `type=url`; JS disables the button, changes it to "Importing
   from GitHub...", sets `aria-busy="true"`, and shows "Downloading and analyzing
   the repository. This may take a moment." in the status line.
4. Server imports, scans, saves `Scan`, and redirects to the graph page.
5. If the repo is missing, server redirects to index with the existing Django
   error message; form is fresh because the page reloaded.

### 8. Common mistakes and debugging techniques

- **Mistake:** disabling the submit button without preventing double submits.
  **Fix:** keep a `submitting` flag and call `event.preventDefault()` on repeat
  submit events.
- **Mistake:** relying only on JS validation. **Fix:** keep server validation
  authoritative; `required`/`type="url"` are only UX hints.
- **Mistake:** writing `form.dataset['data-loading-text']` in JS. **Fix:** DOM
  `dataset` strips `data-` and camelCases the rest, so use
  `form.dataset.loadingText` (the test initially looked for the literal attribute
  string and was corrected).
- **Mistake:** loading `import.js` on every page or before DOM exists. **Fix:**
  include it via the page-scoped `extra_scripts` block with `defer`.
- **Mistake:** assuming a fixed 2-column grid still looks right with 3 cards.
  **Fix:** use `auto-fit`/`minmax` so cards wrap; tests verify stylesheet markers.
- **Debugging tip:** if the button stays disabled after navigating back, check
  the `pageshow`/`event.persisted` handler.
- **Debugging tip:** template-rendering tests still need the test-only
  `StaticFilesStorage` `STORAGES` override to avoid WhiteNoise manifest errors.

### 9. Questions I should be able to answer independently

1. What does "progressive enhancement" mean for this GitHub import form, and
   what works if JavaScript is disabled?
2. Why does the input use `type="url"`, `required`, and `maxlength="2048"`?
   Which of those is enforced server-side?
3. How does `import.js` prevent accidental duplicate imports?
4. What do `aria-busy` and `role="status" aria-live="polite"` communicate, and
   to whom?
5. Why is the script loaded with `defer` through `extra_scripts`?
6. What does `event.persisted` on `pageshow` indicate, and why reset there?
7. How does the CSS grid handle three cards on narrow screens?
8. Where does the form post, what field name does it send, and how is CSRF
   protected?
9. What does the user see for expected versus unexpected import errors, and
   why does it not contain a traceback?
10. Why does the frontend loading state not weaken the security checks from
    Phases 1–4?
11. What tests were added in Phase 5, and what did the full suite report?
    (Answer: 5 UI tests; full suite 165 tests OK; `manage.py check` clean.)

---

## Phase 6 Finding — Git Symlinks in GitHub ZIP Archives

### What happened

Importing `https://github.com/psf/requests` failed with:

> That archive contains links or special file types and was rejected.

Inspecting the live `psf-requests-76dfda3` archive (154 entries) showed exactly
two entries with Unix mode `0o120777` and file type `S_IFMT` = `0o120000`
(`S_IFLNK`):

- `psf-requests-76dfda3/tests/certs/mtls/client/ca` → `../../expired/ca/`
- `psf-requests-76dfda3/tests/certs/valid/ca` → `../expired/ca`

Git stores symbolic links in ZIP archives as regular ZIP entries whose
external attributes contain Unix `S_IFLNK`; the entry's data is the link target
path. `pallets/flask` had no such entries.

### What changed

- `_validate_member_type(info)` now returns `True` only for non-directory
  `S_IFLNK` entries. `_validate_archive` still validates the path and
  encryption/compression metadata, registers conflict/duplicate state, and
  counts the entry toward the global entry cap. It then logs a warning with
  the filename and detected type (`S_IFLNK / 0o120000`) and skips the entry
  without reading target bytes, selecting it as Python, or writing files.
- Unsupported special types (FIFO, char/block device, socket) and symlink
  directory entries are still rejected. Symlink path traversal, encrypted
  symlinks, duplicates, and file-vs-directory conflicts are still rejected.
- Skipped symlinks do not count toward Python file or extracted-size limits;
  regular file limits and all existing ZIP-slip checks are unchanged.

### Tests and verification

- `test_archive_handler.py`: **71 tests OK**; full suite **172 tests OK**;
  `manage.py check` clean.
- Live pipeline verification:
  - `pallets/flask` (`main`): 83 files, 977 nodes, 3,185 edges.
  - `psf/requests` (`main`): 37 files, 724 nodes, 2,339 edges; both skipped
    cert symlinks logged with filename and `S_IFLNK / 0o120000`.

### Lessons

- A GitHub archive is not just files and directories; Git mode `120000` becomes
  a ZIP entry with `S_IFLNK` in `external_attr >> 16`. Check `stat.S_IFMT` type
  bits rather than assuming every non-directory entry is a regular file.
- Skipping an entry does not mean ignoring it: validate its path/encoding and
  reserve its name in conflict tracking, but never read its data, follow its
  target, or create a link on disk.
- Log skipped entries at WARNING with a validated filename + detected type so
  security-relevant decisions are observable without breaking imports of real
  repositories containing symlinks.
- Test both individual entry types (regular, directory, symlink, special) and
  interactions with limits/conflicts/traversal, because the security boundary
  is the combination of checks, not just the skip branch.
