"""Private source-byte cache with explicit acquisition and offline verification.

Cache membership is not editorial approval. Rights and authority labels are
operator-supplied provenance, not a licence determination or source endorsement.
Only metadata reports belong in Git; raw PDF/HTML/XML bytes remain local.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qsl, urldefrag, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.private-source-cache.v1"
MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_TIMEOUT = 60
MIME_FORMATS = {"application/pdf": "pdf", "text/html": "html",
                "application/xhtml+xml": "html", "application/xml": "xml",
                "text/xml": "xml", "application/x-pubmed+xml": "xml"}
AUTHORITIES = {"publisher", "author_repository", "author_organization_repository",
               "institutional_repository", "institutional_author_group",
               "bibliographic_index", "full_text_archive", "authorized_reproduction",
               "licensed_distributor_preview", "user_supplied"}
ACCESS_BASES = {"public_publisher", "author_posted", "institutional_repository",
                "public_bibliographic_index", "public_full_text_archive",
                "authorized_reproduction", "licensed_preview", "user_supplied"}
POLICY = ("Private reproducibility cache only. No content, contributor identity, "
          "page attribution, whole-work review or scientific claim is approved by caching.")


class SourceCacheError(ValueError):
    def __init__(self, code, http_status=None):
        super().__init__(code)
        self.code, self.http_status = code, http_status


def _require(condition, code):
    if not condition:
        raise SourceCacheError(code)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode()


def _stamp(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError, AttributeError):
        raise SourceCacheError("invalid_timestamp") from None
    _require(stamp.tzinfo is not None, "timestamp_requires_timezone")
    return stamp


def _now():
    return datetime.now(timezone.utc).isoformat()


def _url(value):
    _require(isinstance(value, str) and bool(value.strip()), "invalid_source_url")
    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
    except (TypeError, ValueError):
        raise SourceCacheError("invalid_source_url") from None
    _require(parts.scheme == "https" and host and not parts.username and not parts.password
             and port in (None, 443), "invalid_source_url")
    _require(host.casefold() not in {"localhost", "localhost.localdomain"}, "nonpublic_source_url")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    _require(address is None or address.is_global, "nonpublic_source_url")
    secret_keys = {"token", "access_token", "api_key", "apikey", "password", "signature", "sig"}
    _require(not any(key.casefold() in secret_keys for key, _ in parse_qsl(parts.query)),
             "credential_query_not_allowed")
    return urldefrag(value)[0]


def _media_type(value):
    _require(isinstance(value, str), "unsupported_content_type")
    media = value.split(";", 1)[0].strip().lower()
    _require(media in MIME_FORMATS, "unsupported_content_type")
    return media


def _rights(value):
    _require(isinstance(value, dict) and value.get("access_basis") in ACCESS_BASES
             and value.get("redistribution") == "not_granted_by_cache"
             and isinstance(value.get("note"), str) and value["note"].strip(),
             "rights_provenance_required")
    _require(set(value) <= {"access_basis", "redistribution", "note", "license_url"},
             "unknown_rights_field")
    if value.get("license_url"):
        _url(value["license_url"])
    return copy.deepcopy(value)


def _format_check(raw, media):
    _require(bool(raw), "source_empty")
    start = raw.lstrip()[:4096]
    kind = MIME_FORMATS[media]
    if kind == "pdf":
        _require(start.startswith(b"%PDF-"), "source_is_not_pdf")
    elif kind == "html":
        _require(bool(re.search(br"<(?:!doctype\s+html|html|head|body|meta|h[1-6]|p)(?:\s|>)",
                                start, re.I)), "source_is_not_html")
    else:
        _require(start.startswith(b"<") and not re.search(br"<(?:!doctype\s+html|html)(?:\s|>)",
                                                          start, re.I), "source_is_not_xml")
    # This is only a representation guard. Challenge pages and malformed source
    # contents still require the existing identity/locator validators.


def _load_json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _require(key not in result, "manifest_duplicate_key")
            result[key] = value
        return result
    def nonfinite(_):
        raise SourceCacheError("manifest_nonfinite")
    try:
        return json.loads(raw, object_pairs_hook=unique, parse_constant=nonfinite)
    except (UnicodeError, json.JSONDecodeError):
        raise SourceCacheError("invalid_cache_manifest") from None


class _ValidatedHttpsRedirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5
    max_repeats = 3

    def __init__(self):
        self.trace = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = _url(newurl)
        self.trace.append({"from_url": _url(req.full_url), "status": code, "to_url": target})
        return super().redirect_request(req, fp, code, msg, headers, target)


def _download(url, timeout, max_bytes):
    redirects = _ValidatedHttpsRedirects()
    opener = urllib.request.build_opener(redirects)
    request = urllib.request.Request(_url(url), headers={
        "User-Agent": "KEUM-Private-Source-Cache/1.0 (github.com/kotenev/keum-3d-vr)",
        "Accept": "application/pdf,text/html,application/xml,text/xml;q=0.9"})
    deadline = time.monotonic() + timeout
    status = None
    try:
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            if status != 200:
                raise SourceCacheError("unexpected_http_status", status)
            resolved = _url(response.geturl())
            media = _media_type(response.headers.get("Content-Type", ""))
            length = response.headers.get("Content-Length")
            if length and length.isdecimal():
                _require(int(length) <= max_bytes, "source_exceeds_size_limit")
            chunks, size = [], 0
            reader = getattr(response, "read1", response.read)
            while True:
                _require(time.monotonic() < deadline, "source_timeout")
                chunk = reader(min(65536, max_bytes - size + 1))
                _require(time.monotonic() <= deadline, "source_timeout")
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                _require(size <= max_bytes, "source_exceeds_size_limit")
            return b"".join(chunks), resolved, media, status, redirects.trace
    except urllib.error.HTTPError as exc:
        raise SourceCacheError("source_http_error", exc.code) from None
    except TimeoutError:
        raise SourceCacheError("source_timeout", status) from None
    except urllib.error.URLError:
        raise SourceCacheError("source_network_error", status) from None
    except SourceCacheError as exc:
        raise SourceCacheError(exc.code, exc.http_status or status) from None


class SourceCache:
    """One local owner, immutable byte objects, append-only retrieval observations."""

    def __init__(self, root, owner="local-operator", max_bytes=MAX_SOURCE_BYTES):
        _require(type(max_bytes) is int and 0 < max_bytes <= MAX_SOURCE_BYTES, "invalid_size_limit")
        _require(isinstance(owner, str) and bool(owner.strip()), "cache_owner_required")
        candidate = Path(root).expanduser().absolute()
        _require(not candidate.is_symlink(), "cache_root_symlink")
        self.root, self.owner, self.max_bytes = candidate.resolve(), owner, max_bytes
        for parent in (self.root, *self.root.parents):
            if (parent / ".git").exists():
                try:
                    ignored = subprocess.run(["git", "check-ignore", "--no-index", "-q", "--", str(self.root)],
                                             cwd=parent, timeout=5, capture_output=True).returncode == 0
                except (OSError, subprocess.SubprocessError):
                    ignored = False
                _require(ignored, "cache_root_must_be_outside_git_or_ignored")
                break
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        _require(self.root.is_dir(), "cache_root_is_not_directory")
        self.manifest_path = self.root / "manifest.json"
        with self._lock():
            if self.manifest_path.exists() or self.manifest_path.is_symlink():
                self._load()
            else:
                _require(not any(p.name != ".write-lock" for p in self.root.iterdir()),
                         "unowned_nonempty_cache_directory")
                self._save({"schema": SCHEMA, "cache_scope": "local_private", "owner": owner,
                            "created_at": _now(), "policy": POLICY, "entries": {}, "attempts": []})
        # Restrict our dedicated directory where POSIX permissions apply. This
        # does not assert that a Windows ACL or a remote filesystem is private.
        self.root.chmod(0o700)

    @contextmanager
    def _lock(self):
        lock = self.root / ".write-lock"
        try:
            lock.mkdir(mode=0o700)
        except FileExistsError:
            raise SourceCacheError("cache_busy") from None
        try:
            yield
        finally:
            lock.rmdir()

    def _path(self, relative):
        _require(isinstance(relative, str) and not Path(relative).is_absolute()
                 and ".." not in Path(relative).parts, "cache_path_outside_root")
        path = self.root / relative
        _require(path.resolve().is_relative_to(self.root), "cache_path_outside_root")
        for parent in (path, *path.parents):
            if parent == self.root:
                break
            _require(not parent.is_symlink(), "cache_symlink_not_allowed")
        return path

    def _load(self):
        path = self._path("manifest.json")
        _require(path.stat().st_size <= MAX_MANIFEST_BYTES, "manifest_exceeds_size_limit")
        value = _load_json(path.read_bytes())
        _require(isinstance(value, dict) and value.get("schema") == SCHEMA
                 and value.get("cache_scope") == "local_private"
                 and value.get("owner") == self.owner, "cache_manifest_identity_mismatch")
        _require(set(value) == {"schema", "cache_scope", "owner", "created_at", "policy", "entries", "attempts"}
                 and value["policy"] == POLICY, "invalid_cache_manifest")
        _stamp(value["created_at"])
        _require(isinstance(value.get("entries"), dict) and isinstance(value.get("attempts"), list),
                 "invalid_cache_manifest")
        for key, entry in value["entries"].items():
            self._validate_entry(key, entry)
        return value

    def _validate_entry(self, key, entry):
        _require(isinstance(entry, dict) and isinstance(key, str), "invalid_cache_entry")
        _require(set(entry) == {"source_url", "resolved_url", "retrieved_at", "cached_at", "content_type", "bytes",
                                "sha256", "relative_path", "source_authority", "rights", "acquisition",
                                "private_ownership"}, "unknown_cache_entry_field")
        _require(_sha(_canonical(entry)) == key, "cache_entry_digest_mismatch")
        _require(re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256", ""))) is not None,
                 "invalid_source_hash")
        media = _media_type(entry.get("content_type"))
        expected = "objects/" + entry["sha256"] + "." + MIME_FORMATS[media]
        _require(entry.get("relative_path") == expected, "cache_path_does_not_match_hash")
        self._path(expected)
        _require(type(entry.get("bytes")) is int and 0 < entry["bytes"] <= MAX_SOURCE_BYTES,
                 "invalid_source_size")
        _url(entry.get("source_url"))
        _url(entry.get("resolved_url"))
        _stamp(entry.get("retrieved_at"))
        _stamp(entry.get("cached_at"))
        _rights(entry.get("rights"))
        _require(entry.get("source_authority") in AUTHORITIES, "unknown_source_authority")
        _require(entry.get("private_ownership") == {"owner": self.owner, "scope": "local_private",
                                                   "raw_redistribution": False}, "cache_ownership_mismatch")
        _require(entry.get("acquisition") in {"operator_supplied_existing_bytes", "explicit_https_fetch"},
                 "unknown_acquisition_mode")

    def _save(self, document):
        raw = json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False).encode() + b"\n"
        _require(len(raw) <= MAX_MANIFEST_BYTES, "manifest_exceeds_size_limit")
        self._atomic(self._path("manifest.json"), raw)

    @staticmethod
    def _atomic(path, raw):
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(raw)
        try:
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def _attempt(self, attempt):
        with self._lock():
            document = self._load()
            document["attempts"].append(attempt)
            self._save(document)

    def _store(self, raw, *, source_url, resolved_url, retrieved_at, content_type,
               source_authority, rights, acquisition, expected_sha256=None, attempt=None):
        source_url, resolved_url = _url(source_url), _url(resolved_url)
        _stamp(retrieved_at)
        content_type = _media_type(content_type)
        _require(source_authority in AUTHORITIES, "unknown_source_authority")
        rights = _rights(rights)
        _require(len(raw) <= self.max_bytes, "source_exceeds_size_limit")
        _format_check(raw, content_type)
        digest = _sha(raw)
        _require(expected_sha256 is None or digest == expected_sha256, "source_sha256_mismatch")
        entry = {"source_url": source_url, "resolved_url": resolved_url,
                 "retrieved_at": retrieved_at, "cached_at": _now(), "content_type": content_type,
                 "bytes": len(raw), "sha256": digest,
                 "relative_path": "objects/" + digest + "." + MIME_FORMATS[content_type],
                 "source_authority": source_authority, "rights": rights, "acquisition": acquisition,
                 "private_ownership": {"owner": self.owner, "scope": "local_private", "raw_redistribution": False}}
        key = _sha(_canonical(entry))
        with self._lock():
            document = self._load()
            path = self._path(entry["relative_path"])
            if path.exists():
                _require(path.stat().st_size == len(raw) and _sha(path.read_bytes()) == digest,
                         "existing_cache_object_corrupt")
            else:
                self._atomic(path, raw)
            document["entries"][key] = entry
            document["attempts"].append({**(attempt or {}), "operation": acquisition,
                                         "source_url": source_url, "completed_at": _now(),
                                         "status": "stored", "entry_key": key,
                                         "sha256": digest, "bytes": len(raw)})
            self._save(document)
        return {"entry_key": key, **copy.deepcopy(entry), "content_approved": False}

    def import_file(self, path, *, source_url, retrieved_at, content_type, source_authority,
                    rights, resolved_url=None, expected_sha256=None):
        """Import already obtained bytes; retrieval time is explicitly supplied."""
        url = _url(source_url)
        attempt = {"operation": "operator_supplied_existing_bytes", "source_url": url, "started_at": _now()}
        try:
            with Path(path).open("rb") as handle:
                raw = handle.read(self.max_bytes + 1)
            return self._store(raw, source_url=url, resolved_url=resolved_url or url,
                               retrieved_at=retrieved_at, content_type=content_type,
                               source_authority=source_authority, rights=rights,
                               acquisition="operator_supplied_existing_bytes",
                               expected_sha256=expected_sha256, attempt=attempt)
        except (SourceCacheError, OSError) as exc:
            self._attempt({**attempt, "completed_at": _now(), "status": "blocked",
                           "error": exc.code if isinstance(exc, SourceCacheError) else "local_source_io_error"})
            raise

    def fetch(self, source_url, *, online=False, content_type, source_authority, rights,
              timeout=30, expected_sha256=None):
        """One explicit credential-free HTTPS request, never used by offline adapters.

        The operator and environment own hostname/network authorization. URL
        syntax and literal-IP checks are not a DNS or SSRF isolation boundary.
        """
        _require(online is True, "explicit_online_opt_in_required")
        _require(isinstance(timeout, (int, float)) and not isinstance(timeout, bool)
                 and 0 < timeout <= MAX_TIMEOUT, "invalid_timeout")
        url, expected_type = _url(source_url), _media_type(content_type)
        _rights(rights)
        _require(source_authority in AUTHORITIES, "unknown_source_authority")
        attempt = {"operation": "explicit_https_fetch", "source_url": url, "started_at": _now()}
        try:
            raw, resolved, actual_type, status, redirects = _download(url, timeout, self.max_bytes)
            attempt.update(http_status=status, redirects=redirects)
            _require(MIME_FORMATS[actual_type] == MIME_FORMATS[expected_type], "source_content_type_mismatch")
            return self._store(raw, source_url=url, resolved_url=resolved, retrieved_at=_now(),
                               content_type=actual_type, source_authority=source_authority,
                               rights=rights, acquisition="explicit_https_fetch",
                               expected_sha256=expected_sha256, attempt=attempt)
        except (SourceCacheError, OSError) as exc:
            self._attempt({**attempt, "completed_at": _now(), "status": "blocked",
                           "error": exc.code if isinstance(exc, SourceCacheError) else "local_cache_io_error",
                           "http_status": getattr(exc, "http_status", None) or attempt.get("http_status")})
            raise

    def verified_bytes(self, *, source_url=None, sha256=None, entry_key=None, expected_format=None):
        """Offline lookup requires a single version; every use rehashes the bytes."""
        document = self._load()
        url = _url(source_url) if source_url is not None else None
        _require(any(value is not None for value in (url, sha256, entry_key)), "source_selector_required")
        selected = [(key, entry) for key, entry in document["entries"].items()
                    if (entry_key is None or key == entry_key) and (url is None or entry["source_url"] == url)
                    and (sha256 is None or entry["sha256"] == sha256)
                    and (expected_format is None or MIME_FORMATS[entry["content_type"]] == expected_format)]
        _require(bool(selected), "offline_cache_missing")
        _require(len({entry["sha256"] for _, entry in selected}) == 1, "cache_source_version_ambiguous")
        key, entry = max(selected, key=lambda pair: _stamp(pair[1]["retrieved_at"]))
        path = self._path(entry["relative_path"])
        _require(path.stat().st_size <= self.max_bytes, "source_exceeds_size_limit")
        with path.open("rb") as handle:
            raw = handle.read(self.max_bytes + 1)
        _require(len(raw) == entry["bytes"], "cached_source_size_mismatch")
        _require(_sha(raw) == entry["sha256"], "cached_source_sha256_mismatch")
        _format_check(raw, entry["content_type"])
        return raw, path, {"entry_key": key, **copy.deepcopy(entry)}

    def metadata_source_bytes(self, evidence_entries):
        """Supply the existing primary-metadata importer hash-to-bytes interface."""
        result = {}
        for evidence in evidence_entries:
            _require(isinstance(evidence, dict) and re.fullmatch(r"[0-9a-f]{64}",
                     str(evidence.get("raw_source_sha256", ""))) is not None, "metadata_source_hash_required")
            kind = {"raw_html": "html", "raw_pdf": "pdf", "raw_pubmed_xml": "xml"}.get(evidence.get("source_representation"))
            _require(kind is not None, "unsupported_metadata_representation")
            source_url = _url(evidence.get("source_url"))
            raw, _, entry = self.verified_bytes(source_url=source_url,
                                                sha256=evidence["raw_source_sha256"], expected_format=kind)
            if evidence.get("source_authority") is not None:
                _require(evidence["source_authority"] == entry["source_authority"], "source_authority_binding_mismatch")
            result[evidence["raw_source_sha256"]] = raw
        return result

    def check_metadata(self, evidence):
        """Reuse the unchanged typed HTML/PDF/NLM verifier with a safe relative path."""
        if __package__:
            from .metadata_conflicts import verify_review_evidence
        else:
            from metadata_conflicts import verify_review_evidence
        self.metadata_source_bytes([evidence])
        _, _, entry = self.verified_bytes(source_url=evidence["source_url"], sha256=evidence["raw_source_sha256"])
        checked = copy.deepcopy(evidence)
        checked["raw_source_path"] = entry["relative_path"]
        proof = verify_review_evidence(checked, root=self.root, mode="raw_source")
        return {"schema": "keum.cached-metadata-check.v1", "mode": "offline", "cache_entry_key": entry["entry_key"],
                "source_sha256": entry["sha256"], "cache_source_authority": entry["source_authority"],
                "verification": proof, "content_approved": False, "ledger_modified": False, "policy": POLICY}

    def check_pages(self, document, catalog, references, timeout=30):
        """Check each cached version with the PDF/HTML/JATS locator checker."""
        if __package__:
            from .check_page_sources import cache_path, check_sources
            from .page_review import validate_reviews
        else:
            from check_page_sources import cache_path, check_sources
            from page_review import validate_reviews
        _require(isinstance(timeout, (int, float)) and not isinstance(timeout, bool)
                 and 0 < timeout <= MAX_TIMEOUT, "invalid_timeout")
        _require(isinstance(document, dict) and document.get("schema") == "keum.page-attributions.v1"
                 and isinstance(document.get("reviews"), list), "invalid_passage_ledger")
        reviews = validate_reviews(document["reviews"], catalog, references)
        groups = {}
        for position, row in enumerate(reviews):
            key = (_url(row["source_url"]), row["locator"]["kind"], row.get("source_sha256"))
            groups.setdefault(key, []).append((position, row))
        results, blocked_versions = [], 0
        for group in groups.values():
            error = None
            row = group[0][1]
            with tempfile.TemporaryDirectory(prefix="page-adapter-", dir=self.root) as temporary:
                try:
                    kind = {"pdf_page": "pdf", "html_section": "html", "jats_table": "xml"}[row["locator"]["kind"]]
                    raw, _, _ = self.verified_bytes(source_url=row["source_url"], sha256=row.get("source_sha256"),
                                                   expected_format=kind)
                    self._atomic(cache_path(temporary, row), raw)
                except (SourceCacheError, OSError) as exc:
                    error = exc.code if isinstance(exc, SourceCacheError) else "local_cache_io_error"
                    blocked_versions += 1
                report = check_sources({"schema": "keum.page-attributions.v1", "reviews": [r for _, r in group]},
                                       catalog, references, temporary, online=False, timeout=timeout)
                for (position, _), result in zip(group, report["results"]):
                    if error:
                        result.update(status="blocked", error=error)
                    else:
                        result["source_origin"] = "verified_private_cache"
                    results.append((position, result))
        rows = [r for _, r in sorted(results, key=lambda pair: pair[0])]
        return {"schema": "keum.page-source-checks.v1", "mode": "offline", "policy": POLICY,
                "checked_reviews": len(rows), "results": rows,
                "status_counts": dict(sorted(Counter(r["status"] for r in rows).items())),
                "unique_source_representations": len(groups), "representation_unit": "URL, format and pinned source version",
                "failed_source_representations": blocked_versions, "max_source_bytes": self.max_bytes,
                "matched_count": sum(r["status"].startswith("matched_") for r in rows),
                "blocked_count": sum(r["status"] == "blocked" for r in rows),
                "ledger_modified": False, "scientific_claims_approved": 0, "new_passage_reviews": 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "build/private-source-cache")
    parser.add_argument("--owner", default="local-operator")
    parser.add_argument("--max-bytes", type=int, default=MAX_SOURCE_BYTES)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    for action in ("import", "fetch"):
        command = commands.add_parser(action)
        command.add_argument("--url", required=True)
        command.add_argument("--content-type", required=True, choices=sorted(MIME_FORMATS))
        command.add_argument("--authority", required=True, choices=sorted(AUTHORITIES))
        command.add_argument("--access-basis", required=True, choices=sorted(ACCESS_BASES))
        command.add_argument("--rights-note", required=True)
        command.add_argument("--license-url")
        command.add_argument("--sha256")
        if action == "import":
            command.add_argument("--file", required=True, type=Path)
            command.add_argument("--retrieved-at", required=True)
            command.add_argument("--resolved-url")
        else:
            command.add_argument("--online", action="store_true")
            command.add_argument("--timeout", type=float, default=30)
    verify = commands.add_parser("verify")
    verify.add_argument("--sha256")
    verify.add_argument("--url")
    verify.add_argument("--entry-key")
    metadata = commands.add_parser("check-metadata")
    metadata.add_argument("--evidence", required=True, type=Path)
    pages = commands.add_parser("check-pages")
    pages.add_argument("--reviews", type=Path, default=ROOT / "data/page_attributions.json")
    pages.add_argument("--catalog", type=Path, default=ROOT / "data/catalog.json")
    pages.add_argument("--references", type=Path, default=ROOT / "data/references.json")
    pages.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args(argv)
    try:
        cache = SourceCache(args.cache, args.owner, args.max_bytes)
        if args.command == "init":
            report = {"schema": SCHEMA, "cache_scope": "local_private", "initialized": True, "policy": POLICY}
        elif args.command in {"import", "fetch"}:
            rights = {"access_basis": args.access_basis, "redistribution": "not_granted_by_cache", "note": args.rights_note}
            if args.license_url:
                rights["license_url"] = args.license_url
            options = dict(source_url=args.url, content_type=args.content_type, source_authority=args.authority,
                           rights=rights, expected_sha256=args.sha256)
            report = (cache.import_file(args.file, retrieved_at=args.retrieved_at, resolved_url=args.resolved_url, **options)
                      if args.command == "import" else cache.fetch(online=args.online, timeout=args.timeout, **options))
        elif args.command == "verify":
            _, _, entry = cache.verified_bytes(source_url=args.url, sha256=args.sha256, entry_key=args.entry_key)
            report = {"status": "bytes_revalidated", "entry": entry, "content_approved": False, "policy": POLICY}
        elif args.command == "check-metadata":
            report = cache.check_metadata(_load_json(args.evidence.read_bytes()))
        else:
            report = cache.check_pages(_load_json(args.reviews.read_bytes()), _load_json(args.catalog.read_bytes()),
                                       _load_json(args.references.read_bytes()), args.timeout)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2 if report.get("blocked_count") else 0
    except (SourceCacheError, OSError, ValueError) as exc:
        code = exc.code if isinstance(exc, SourceCacheError) else str(exc)
        if not re.fullmatch(r"[a-z][a-z0-9_]{2,100}", code):
            code = "local_cache_or_evidence_error"
        print(json.dumps({"status": "blocked", "error": code, "http_status": getattr(exc, "http_status", None),
                          "content_approved": False}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
