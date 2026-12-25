from __future__ import annotations

import contextlib
import json
import logging
import os
import zlib
from datetime import datetime, timezone
from os.path import basename, getmtime, isdir
from pathlib import Path
from shutil import move, rmtree, which
from tarfile import TarError
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Callable, Literal
from urllib.parse import urlparse

from ulauncher import (
    api_version,
    paths,
)
from ulauncher.data import BaseDataClass, Err, Fallible, Ok
from ulauncher.internals import install_errors
from ulauncher.utils.subprocess_utils import OnError, OnSuccess, download_file, run_command
from ulauncher.utils.untar import untar
from ulauncher.utils.version import get_version, satisfies

logger = logging.getLogger(__name__)

SourceKind = Literal["extension", "theme"]

RefsSuccess = Callable[["dict[str, str]"], None]
HashSuccess = Callable[[str], None]
DownloadSuccess = Callable[["tuple[str, float]"], None]


def _parse_refs_response(response_text: str) -> dict[str, str]:
    refs: dict[str, str] = {}
    response = response_text.strip().split("\n")
    if response:
        if response[-1] == "0000":
            # Convert "smart" response, to more readable "dumb" response
            # See https://www.git-scm.com/docs/http-protocol#_discovering_references
            response = [r.split("\x00")[0][8:] if r.startswith("0000") else r[4:] for r in response[1:-1]]
        for row in response:
            if row:
                commit, ref = row.split()
                refs[basename(ref)] = commit
    return refs


def repo_cache_path(repo_id: str) -> str:
    """The repo's disposable bare-clone cache entry, named <repo_id>.git to mark it as a bare repo."""
    return f"{paths.REPO_CACHE}/{repo_id}.git"


def clear_repo_cache(repo_id: str) -> None:
    """Reclaim the repo's disposable bare-clone cache entry."""
    rmtree(repo_cache_path(repo_id), ignore_errors=True)


class _BareRepo:
    """Owns the cached bare clone at git_dir.

    Each method maps its own git/OS failure to the matching install_errors error before reporting it to
    the caller's on_error, so callers thread their raw on_error through without wrapping it per command.
    """

    def __init__(self, git_dir: str, remote_url: str, url: str) -> None:
        self._git_dir = git_dir
        self.remote_url = remote_url
        self._url = url
        self._synced = False

    @property
    def _is_repo(self) -> bool:
        # ensure it's actually a bare git repo (has an objects dir), not just a directory
        return isdir(f"{self._git_dir}/objects")

    def _network_failure(self, on_error: OnError) -> OnError:
        """Wrap a raw fetch/clone error as the NetworkError the caller expects"""
        return lambda _error: on_error(install_errors.NetworkError(f"Could not fetch remote {self._url}."))

    def _source_failure(self, on_error: OnError, message: str) -> OnError:
        """Wrap a raw git error as an InstallError prefixed with message"""
        return lambda error: on_error(install_errors.InstallError(f"{message}: {error}"))

    def _fetch(self, on_done: Callable[[], None], on_error: OnError) -> None:
        """Fetch bare repo, or clone a fresh one."""
        fail = self._network_failure(on_error)
        if self._is_repo:
            self._run_git(
                ["fetch", "origin", "+refs/heads/*:refs/heads/*", "--prune", "--prune-tags"],
                lambda _stdout: on_done(),
                fail,
                skip_sync=True,
            )
            return

        # Missing, empty, or half-cloned: start from a clean empty dir so the next attempt always
        # clones rather than fetching a leftover. This self-heals a previously botched clone.
        rmtree(self._git_dir, ignore_errors=True)
        try:
            os.makedirs(self._git_dir)
        except OSError as error:
            self._source_failure(on_error, f"Failed to create repository directory {self._git_dir}")(error)
            return
        self._run_git(["clone", "--bare", self.remote_url, "."], lambda _stdout: on_done(), fail, skip_sync=True)

    def ls_remote(self, on_success: OnSuccess, on_error: OnError) -> None:
        self._run_git(["ls-remote", "."], on_success, on_error)

    def checkout(self, work_tree: str, commit_hash: str, on_done: Callable[[], None], on_error: OnError) -> None:
        self._run_git(
            [f"--work-tree={work_tree}", "checkout", commit_hash, "."],
            lambda _stdout: on_done(),
            on_error,
            error_message=f"Failed to checkout commit {commit_hash}",
        )

    def get_commit_timestamp(self, commit_hash: str, on_success: OnSuccess, on_error: OnError) -> None:
        self._run_git(
            # Unlike "git show", this skips the header of an annotated tag
            ["log", "-1", "--format=%ct", commit_hash],
            on_success,
            on_error,
            error_message=f"Failed to read commit {commit_hash}",
        )

    def _run_git(
        self,
        args: list[str],
        on_success: OnSuccess,
        on_error: OnError,
        *,
        skip_sync: bool = False,
        error_message: str | None = None,
    ) -> None:
        """Run a git subcommand in the repo's git_dir. Will git fetch first if needed unless passing skip_sync=True."""
        fail = self._source_failure(on_error, error_message) if error_message else self._network_failure(on_error)

        def run() -> None:
            run_command(["git", *args], on_success, fail, cwd=self._git_dir)

        if skip_sync or self._synced:
            run()
            return

        def on_fetched() -> None:
            self._synced = True
            run()

        self._fetch(on_fetched, on_error)


class UrlParseResult(BaseDataClass):
    repo_id: str
    remote_url: str
    browser_url: str | None = None
    download_url_template: str | None = None


class InstallSource(UrlParseResult):
    url: str

    def __init__(self, url: str) -> None:
        stripped_url = url.strip()
        parsed = parse_repo_url(stripped_url)
        if isinstance(parsed, Err):
            logger.warning(parsed.error)
            raise install_errors.UrlError(parsed.error)
        super().__init__(**parsed.value)

        self.url = stripped_url
        self._repo = _BareRepo(repo_cache_path(self.repo_id), self.remote_url, self.url)

    def _network_error(self) -> install_errors.NetworkError:
        return install_errors.NetworkError(f"Could not fetch remote {self.url}.")

    def _get_refs(self, on_success: RefsSuccess, on_error: OnError) -> None:
        if not which("git"):
            self._get_refs_http(on_success, on_error)
            return

        def deliver(stdout: str) -> None:
            try:
                refs = _parse_refs_response(stdout)
            except ValueError:
                on_error(self._network_error())
                return
            on_success(refs)

        self._repo.ls_remote(deliver, on_error)

    def _get_refs_http(self, on_success: RefsSuccess, on_error: OnError) -> None:
        # git is not installed: fetch the dumb HTTP info/refs endpoint instead
        refs_url = f"{self.remote_url}/info/refs?service=git-upload-pack"
        with NamedTemporaryFile(suffix=".refs", prefix="ulauncher_refs_", delete=False) as tmp:
            refs_path = tmp.name

        def remove_tmp() -> None:
            with contextlib.suppress(OSError):
                os.remove(refs_path)

        def access_error() -> Exception:
            return install_errors.NetworkError(f'Could not access repository resource "{self.url}"')

        def on_downloaded(_path: str) -> None:
            try:
                with open(refs_path) as reader:
                    refs = _parse_refs_response(reader.read())
            except (OSError, ValueError):
                on_error(access_error())
                return
            finally:
                remove_tmp()
            on_success(refs)

        def on_download_failed(_error: Exception) -> None:
            remove_tmp()
            on_error(access_error())

        download_file(refs_url, refs_path, on_downloaded, on_download_failed)

    def get_compatible_hash(self, on_success: HashSuccess, on_error: OnError) -> None:
        """
        Resolves the commit hash for the highest compatible version, matching using branch names
        and tags names starting with "apiv", ex "apiv3" and "apiv3.2"
        New method for v6. The new behavior is intentionally undocumented because we still
        want extension devs to use the old way until Ulauncher 5/apiv2 is fully phased out

        The apiv matching is extension-specific, but it stays in InstallSource because every
        install, themes included, resolves a revision through download() before the staged tree
        can be categorized. Factoring it out would only make each caller run it first anyway.
        """

        def on_refs(remote_refs: dict[str, str]) -> None:
            # Strip the "apiv" prefix so keys are bare version strings ("3", "3.2") usable with get_version
            compatible = {
                ver: sha
                for ref, sha in remote_refs.items()
                if ref.startswith("apiv") and satisfies(api_version, (ver := ref[4:]))
            }
            if compatible:
                on_success(compatible[max(compatible, key=get_version)])
                return
            # Fall back on "HEAD" as a string as that can be used also
            on_success(remote_refs.get("HEAD", "HEAD"))

        self._get_refs(on_refs, on_error)

    def download(
        self,
        target_dir: str,
        on_success: DownloadSuccess,
        on_error: OnError,
        commit_hash: str | None = None,
    ) -> None:
        """Populate target_dir with the repo. It is replaced wholesale, so pass a staging dir."""

        def on_hash(resolved_hash: str) -> None:
            self._download_with_hash(target_dir, resolved_hash, on_success, on_error)

        if commit_hash:
            on_hash(commit_hash)
            return

        self.get_compatible_hash(on_hash, on_error)

    def _download_with_hash(
        self, target_dir: str, commit_hash: str, on_success: DownloadSuccess, on_error: OnError
    ) -> None:
        if self.download_url_template:
            download_url = self.download_url_template.replace("[commit]", commit_hash)
            with NamedTemporaryFile(suffix=".tar.gz", prefix="ulauncher_dl_", delete=False) as tmp_file:
                tmp_path = tmp_file.name

            def remove_tmp() -> None:
                with contextlib.suppress(OSError):
                    os.remove(tmp_path)

            def on_downloaded(_path: str) -> None:
                try:
                    result = self._extract_and_install(target_dir, tmp_path, commit_hash)
                except install_errors.InstallError as install_error:
                    on_error(install_error)
                    return
                finally:
                    remove_tmp()
                on_success(result)

            def on_download_failed(error: Exception) -> None:
                remove_tmp()
                on_error(install_errors.InstallError(f"Failed to download from {download_url}: {error}"))

            download_file(download_url, tmp_path, on_downloaded, on_download_failed)
            return

        if not which("git"):
            on_error(
                install_errors.InstallError(f"Could not fetch from {self.url} without git. Install git and try again.")
            )
            return

        try:
            os.makedirs(target_dir, exist_ok=True)
        except OSError as e:
            on_error(install_errors.InstallError(f"Failed to stage install of {self.url}: {e}"))
            return

        def on_timestamp(stdout: str) -> None:
            if not stdout:
                on_error(install_errors.InstallError(f"Failed to read commit {commit_hash}"))
                return
            try:
                commit_timestamp = float(stdout.strip())
                # Rejected here, not when the record formats it as a date after the swap
                datetime.fromtimestamp(commit_timestamp, timezone.utc)
            except (ValueError, OverflowError, OSError):
                on_error(install_errors.InstallError(f"Failed to parse commit timestamp for {commit_hash}"))
                return
            on_success((commit_hash, commit_timestamp))

        def on_checked_out() -> None:
            self._repo.get_commit_timestamp(commit_hash, on_timestamp, on_error)

        self._repo.checkout(target_dir, commit_hash, on_checked_out, on_error)

    def _extract_and_install(self, target_dir: str, tar_path: str, commit_hash: str) -> tuple[str, float]:
        # One guard: shutil.Error is an OSError, intentional InstallError passes through.
        # No raw OSError may escape: Gio callbacks swallow it and hang blocking callers.
        try:
            with TemporaryDirectory(prefix="ulauncher_install_") as tmp_root_dir:
                untar(tar_path, tmp_root_dir)
                subdirs = os.listdir(tmp_root_dir)
                if len(subdirs) != 1:
                    msg = f"Invalid archive for {self.url}."
                    raise install_errors.InstallError(msg)
                tmp_dir = f"{tmp_root_dir}/{subdirs[0]}"
                # move() would nest tmp_dir inside an existing target instead of replacing it
                if isdir(target_dir):
                    rmtree(target_dir)
                move(tmp_dir, target_dir)
            return commit_hash, getmtime(target_dir)
        # A cut-off or damaged gzip stream raises EOFError or zlib.error, which TarError doesn't cover.
        except (TarError, OSError, EOFError, zlib.error) as e:
            msg = f"Failed to install {self.url}: {e}"
            raise install_errors.InstallError(msg) from e


def resolve_source(url: str, on_error: OnError) -> InstallSource | None:
    """Parse url into a source, or report the UrlError to on_error and return None."""
    try:
        return InstallSource(url)
    except install_errors.UrlError as error:
        on_error(error)
        return None


def parse_repo_url(input_url: str) -> Fallible[UrlParseResult, str]:
    """Parse the repo URL into its derived ids and urls, or an error message if it is invalid."""
    browser_url: str | None = None
    download_url_template: str | None = None
    input_url_is_ssl = False
    remote_url = input_url = input_url.strip()
    # Convert SSH endpoint to URL
    # This might not be a real supported URL for the remote host, but we still need this step to proceed
    if remote_url[:4].lower() == "git@":
        input_url_is_ssl = True
        remote_url = "https://" + remote_url[4:].replace(":", "/")

    try:
        url_parts = urlparse(remote_url)
    except ValueError:
        return Err(f"Invalid URL: {input_url}")
    path = url_parts.path.lstrip("/")
    host = url_parts.netloc.lower()
    # The host is case-insensitive, but credentials before it are not
    credentials, separator, hostname = url_parts.netloc.rpartition("@")
    remote_url = f"https://{credentials}{separator}{hostname.lower()}/{path}"

    if not path:
        return Err(f"Invalid URL: {input_url}")

    if url_parts.scheme in ("", "file"):
        if not isdir(url_parts.path):
            return Err(f"Invalid path: {input_url}")
        local_path = os.path.abspath(url_parts.path)
        path = local_path.lstrip("/")
        browser_url = remote_url = Path(local_path).as_uri()

    elif host in ("github.com", "gitlab.com", "codeberg.org"):
        # GitLab projects can live in nested groups, and separate the project path from sub-pages
        # with "/-" (ex. /group/subgroup/repo/-/issues); the other hosts are always owner/repo.
        path = path.rstrip("/")
        path = path.split("/-/", 1)[0] if host == "gitlab.com" else "/".join(path.split("/", 2)[:2])
        if path.endswith(".git"):
            path = path[:-4]
        user, _, repo = path.rpartition("/")
        if not user or not repo:
            return Err(f"Invalid URL: {input_url}")
        browser_url = base_url = f"https://{host}/{path}"
        remote_url = f"{base_url}.git"
        download_url_template = (
            f"{base_url}/-/archive/[commit]/{repo}-[commit].tar.gz"
            if host == "gitlab.com"
            else f"{base_url}/archive/[commit].tar.gz"
        )

    elif input_url_is_ssl:
        logger.warning("Can not safely derive HTTPS URL from SSL URL input '%s', Assuming: '%s'", input_url, remote_url)

    if not remote_url.startswith("file://") and not host:
        return Err(f"Invalid URL: {input_url}")

    repo_id = ".".join(([*reversed(host.split("."))] if host else []) + path.lower().split("/"))

    return Ok(
        UrlParseResult(
            repo_id=repo_id,
            remote_url=remote_url,
            browser_url=browser_url,
            download_url_template=download_url_template,
        )
    )


def _is_theme_manifest(data: object, base_dir: str) -> bool:
    """Whether data is a theme manifest LegacyTheme accepts (name, css_file, and the css file present)."""
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("name"), str)
        or not data.get("name")
        or not data.get("css_file")
    ):
        return False
    # get_css_path() prefers the gtk 3.20 field when present, so match that
    css_file = data["css_file_gtk_3.20+"] if "css_file_gtk_3.20+" in data else data["css_file"]
    return isinstance(css_file, str) and Path(base_dir, css_file).is_file()


def categorize(staged_dir: str) -> Fallible[SourceKind, str]:
    """Classify a staged repository tree as an extension or a theme.

    First match wins: root manifest > nested theme manifests > extension
    manifests > root *.css. Returns Err, never raises, when neither matches.
    """
    # A root manifest is authoritative, but invalid JSON falls through to the scan below.
    root_manifest = Path(staged_dir, "manifest.json")
    if root_manifest.is_file():
        with contextlib.suppress(OSError, ValueError):
            data = json.loads(root_manifest.read_text())
            if isinstance(data, dict):
                # Match the loader: the css file must exist, not just the manifest fields
                kind: SourceKind = "theme" if _is_theme_manifest(data, staged_dir) else "extension"
                return Ok(kind)

    # Manifest themes may nest a variant per subdir, matching the loader's **/manifest.json scan.
    manifest_paths = [
        os.path.join(root, "manifest.json") for root, _dirs, files in os.walk(staged_dir) if "manifest.json" in files
    ]
    parsed_manifest = False
    for manifest_path in manifest_paths:
        try:
            data = json.loads(Path(manifest_path).read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        parsed_manifest = True
        if _is_theme_manifest(data, os.path.dirname(manifest_path)):
            return Ok("theme")
    if parsed_manifest:
        return Ok("extension")
    # A root css is a flat theme. Nested css is ignored since the loader would never find it.
    try:
        has_root_css = any(p.is_file() and p.suffix == ".css" for p in Path(staged_dir).iterdir())
    except OSError as e:
        return Err(f"Could not read {staged_dir}: {e}")
    if has_root_css:
        return Ok("theme")
    return Err(f"{staged_dir} is not a recognized extension or theme")
