#!/usr/bin/env python3
"""
List repositories you have access to on Codacy and follow some or all of them.

Auth: set CODACY_API_TOKEN (an account API token) in the environment, pass
--token, or you will be prompted for it. Generate one at
https://app.codacy.com/account/access-management

Docs: https://api.codacy.com/api/api-docs/swagger.yaml

Examples:
  # Interactive: pick an org, see the list, choose what to follow
  ./codacy_follow.py

  # Non-interactive: follow everything not already followed, for one org
  ./codacy_follow.py --provider gh --organization myorg --all

  # Also add repositories that are not in Codacy yet, then follow them
  ./codacy_follow.py --provider gh --organization myorg --all --add-missing

  # Non-interactive: follow specific repos
  ./codacy_follow.py --provider gh --organization myorg --reponames repo1,repo2

  # See what would happen without making any mutating calls
  ./codacy_follow.py --provider gh --organization myorg --all --dry-run

With no --all or --reponames and no terminal attached (cron, CI), a run scoped
with --provider and --organization follows all repositories, as if --all.
"""

from __future__ import annotations

import argparse
import getpass
import http.client
import json
import logging
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 60


class ApiError(Exception):
    """An API call failed: HTTP error status, network problem or unreadable response."""

    def __init__(self, reason: int | str):
        super().__init__(reason)
        self.reason = reason


def api_request(method: str, base: str, path: str, token: str, params: dict | None = None,
                 body: dict | None = None) -> dict:
    url = f"{base}{path}"
    if params:
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    headers = {"api-token": token, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, method=method, data=data, headers=headers)
    logger.debug("%s %s", method, url)
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            raw = resp.read()
            result = json.loads(raw) if raw else {}
            logger.debug("Response: %s", json.dumps(result, indent=2) if result else "<empty>")
            return result
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        logger.error("HTTP %s calling %s %s: %s", e.code, method, path, detail)
        raise ApiError(e.code) from e
    except (OSError, http.client.HTTPException, ValueError) as e:
        logger.error("Error calling %s %s: %s", method, path, e)
        raise ApiError(str(e)) from e


def paginate(method: str, base: str, path: str, token: str, params: dict | None = None):
    params = dict(params or {})
    while True:
        data = api_request(method, base, path, token, params)
        items = data.get("data", [])
        logger.info("Retrieved %d item(s) from %s", len(items), path)
        yield from items
        cursor = (data.get("pagination") or {}).get("cursor")
        if not cursor:
            break
        params["cursor"] = cursor


def list_organizations(base: str, token: str):
    yield from paginate("GET", base, "/user/organizations", token, {"limit": 100})


def list_org_repositories(base: str, token: str, provider: str, org_name: str, repo_filter: str):
    path = f"/organizations/{provider}/{urllib.parse.quote(org_name, safe='')}/repositories"
    # RepositoryFilter enum: Synced (repos the user has access to), NotSynced (repos
    # fetched live from the provider, not yet synced into Codacy), AllSynced (all org
    # repos, admin only). Defaults to Synced; override with --filter to compare.
    yield from paginate("GET", base, path, token, {"limit": 100, "filter": repo_filter})


def add_repository(base: str, token: str, provider: str, full_path: str) -> dict:
    return api_request("POST", base, "/repositories", token,
                body={"provider": provider, "repositoryFullPath": full_path})


def follow_repository(base: str, token: str, provider: str, org_name: str, repo_name: str) -> None:
    path = (f"/organizations/{provider}/{urllib.parse.quote(org_name, safe='')}"
            f"/repositories/{urllib.parse.quote(repo_name, safe='')}/follow")
    api_request("POST", base, path, token)


def get_token(cli_token: str | None) -> str:
    token = cli_token or os.environ.get("CODACY_API_TOKEN")
    if token:
        return token
    if not sys.stdin.isatty():
        raise SystemExit("No API token provided. Pass --token or set CODACY_API_TOKEN.")
    token = getpass.getpass(
        "Codacy account API token (from https://app.codacy.com/account/access-management): "
    ).strip()
    if not token:
        raise SystemExit("No API token provided.")
    return token


def repo_full_path(repo: dict) -> str:
    return f"{repo['provider']}/{repo['owner']}/{repo['name']}"


def collect_repositories(base: str, token: str, provider: str | None, org_name: str | None,
                          repo_filter: str) -> list[dict]:
    repos: list[dict] = []
    if provider and org_name:
        orgs = [{"provider": provider, "name": org_name}]
    else:
        logger.info("Fetching organizations you have access to...")
        orgs = list(list_organizations(base, token))
        if not orgs:
            return repos

    for org in orgs:
        p = org["provider"]
        name = org.get("name") or org.get("remoteIdentifier")
        logger.info("Fetching repositories for %s/%s (filter=%s)...", p, name, repo_filter)
        repos.extend(list_org_repositories(base, token, p, name, repo_filter))

    repos.sort(key=lambda r: (r["provider"], r["owner"], r["name"]))
    return repos


def status_marker(state: str) -> str:
    return {
        "Following": "[following]",
        "Added": "[added, not followed]",
        "NotAdded": "[not added]",
    }.get(state, f"[{state}]")


def prompt_selection(count: int) -> str:
    print()
    print("Which repositories do you want to follow?")
    print("  [a] All listed repositories")
    print("  [n] None")
    print("  Or enter comma-separated numbers / ranges, e.g. 1,3,5-7")
    return input("> ").strip().lower()


def parse_index_selection(raw: str, count: int) -> set[int]:
    if raw in ("a", "all"):
        return set(range(1, count + 1))
    if raw in ("n", "none", ""):
        return set()
    indices: set[int] = set()
    for chunk in raw.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            start, end = chunk.split("-", 1)
            indices.update(range(int(start), int(end) + 1))
        else:
            indices.add(int(chunk))
    return {i for i in indices if 1 <= i <= count}


def apply_action(base: str, token: str, repo: dict, dry_run: bool,
                 add_missing: bool) -> tuple[str, str]:
    """Returns (outcome, description); outcome is "ok", "skipped" or "failed"."""
    state = repo.get("addedState", "NotAdded")
    full_path = repo_full_path(repo)

    if state == "Following":
        return "skipped", f"already following {full_path}, skipping"

    if state == "NotAdded" and not add_missing:
        return "skipped", f"{full_path} is not added to Codacy, skipping (use --add-missing to add it)"

    action = f"add and follow {full_path}" if state == "NotAdded" else f"follow {full_path}"
    if dry_run:
        return "ok", f"[dry-run] would {action}"

    added = False
    try:
        if state == "NotAdded":
            result = add_repository(base, token, repo["provider"], f"{repo['owner']}/{repo['name']}")
            added = True
            # Adding does not guarantee following; the response says which happened.
            if result.get("addedState") == "Following":
                return "ok", f"{action}: ok"
        follow_repository(base, token, repo["provider"], repo["owner"], repo["name"])
        return "ok", f"{action}: ok"
    except ApiError as e:
        note = " (added, but not followed)" if added else ""
        return "failed", f"{action}: FAILED ({e.reason}){note}"


def run_noninteractive(base: str, token: str, repos: list[dict], reponames: str | None,
                        follow_all: bool, dry_run: bool, add_missing: bool) -> int:
    if reponames:
        wanted = {n.strip() for n in reponames.split(",") if n.strip()}
        found_names = {r["name"] for r in repos}
        missing = wanted - found_names
        if missing:
            logger.warning("These repositories were not found: %s", ", ".join(sorted(missing)))
        targets = [r for r in repos if r["name"] in wanted]
    elif follow_all:
        targets = repos
    else:
        raise SystemExit("Non-interactive mode requires --all or --reponames.")

    counts = {"ok": 0, "skipped": 0, "failed": 0}
    for repo in targets:
        outcome, msg = apply_action(base, token, repo, dry_run, add_missing)
        (logger.error if outcome == "failed" else logger.info)(msg)
        counts[outcome] += 1

    logger.info("Done. %d succeeded, %d skipped, %d failed, %d total.",
                counts["ok"], counts["skipped"], counts["failed"], len(targets))
    return 0 if counts["failed"] == 0 else 1


def run_interactive(base: str, token: str, repos: list[dict], not_followed_only: bool,
                     dry_run: bool, add_missing: bool) -> int:
    if not_followed_only:
        repos = [r for r in repos if r.get("addedState", "NotAdded") != "Following"]

    if not repos:
        print("No matching repositories found.")
        return 0

    print()
    print(f"Found {len(repos)} repositories:")
    for i, repo in enumerate(repos, start=1):
        state = repo.get("addedState", "NotAdded")
        print(f"  {i:3d}. {repo_full_path(repo)} {status_marker(state)}")

    while True:
        try:
            selected = parse_index_selection(prompt_selection(len(repos)), len(repos))
            break
        except ValueError:
            print("Invalid selection, try again.")
        except EOFError:
            selected = set()
            break
    if not selected:
        print("No repositories selected. Nothing to do.")
        return 0

    counts = {"ok": 0, "skipped": 0, "failed": 0}
    for i in sorted(selected):
        outcome, msg = apply_action(base, token, repos[i - 1], dry_run, add_missing)
        print(msg)
        counts[outcome] += 1

    print(f"Done. {counts['ok']} succeeded, {counts['skipped']} skipped, {counts['failed']} failed.")
    return 0 if counts["failed"] == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Follow Codacy repositories.")
    parser.add_argument("--token", help="Codacy account API token (else $CODACY_API_TOKEN or prompt)")
    parser.add_argument("--provider", help="Git provider (gh, gl, bb, ...). Combine with --organization "
                                            "to scope to a single org instead of listing all of them.")
    parser.add_argument("--organization", help="Organization/remote org name. Requires --provider.")
    parser.add_argument("--filter", dest="repo_filter", default="Synced",
                         choices=["Synced", "NotSynced", "AllSynced"],
                         help="RepositoryFilter to send to the listing endpoint (default: Synced). "
                              "Synced = repos the user has access to (per API docs). "
                              "NotSynced = repos fetched live from the provider, not yet synced into "
                              "Codacy's DB. AllSynced = all org repos, requires admin access. Use "
                              "NotSynced to check for repos missing from a Synced listing.")
    parser.add_argument("--baseurl", default="https://api.codacy.com",
                         help="Codacy API server address (default: https://api.codacy.com)")
    parser.add_argument("--reponames", help="Comma-separated repo names to follow (non-interactive)")
    parser.add_argument("--all", action="store_true", help="Follow all repos not already followed (non-interactive)")
    parser.add_argument("--not-followed-only", action="store_true",
                         help="In interactive mode, only list repos that aren't already followed "
                              "(client-side filter on addedState; the API has no server-side filter for this)")
    parser.add_argument("--add-missing", action="store_true",
                         help="Also add repositories that are not in Codacy yet, then follow them. "
                              "Without this they are skipped.")
    parser.add_argument("--dry-run", action="store_true", help="Print intended actions without making any changes")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                         format="%(asctime)s - %(levelname)s - %(message)s")

    if bool(args.provider) != bool(args.organization):
        parser.error("--provider and --organization must be used together")
    if args.reponames and not args.organization:
        parser.error("--reponames requires --provider and --organization")

    follow_all = args.all
    if not (args.all or args.reponames or sys.stdin.isatty()):
        if not args.organization:
            parser.error("no terminal attached: pass --all, or --provider and --organization")
        logger.warning("No terminal attached and no selection given; following all repositories.")
        follow_all = True

    base = args.baseurl.rstrip("/")
    if not base.endswith("/api/v3"):
        base += "/api/v3"
    token = get_token(args.token)

    try:
        repos = collect_repositories(base, token, args.provider, args.organization, args.repo_filter)
    except ApiError as e:
        logger.error("Could not list repositories: %s", e.reason)
        return 1
    if not repos:
        print("No repositories found.")
        return 0

    if follow_all or args.reponames:
        return run_noninteractive(base, token, repos, args.reponames, follow_all, args.dry_run,
                                  args.add_missing)

    return run_interactive(base, token, repos, args.not_followed_only, args.dry_run,
                           args.add_missing)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
