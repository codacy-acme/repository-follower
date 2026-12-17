# Codacy Repository Auto-Follow Script

A Python script that automates the process of following repositories in Codacy. It can follow all repositories in an organization or specific ones you select, with comprehensive error handling and logging capabilities.

## Features

- List your repositories and pick which to follow, or follow them non-interactively
- Covers one organization, or every organization you have access to
- Skips repositories you already follow
- Optionally adds repositories that are not in Codacy yet (`--add-missing`)
- Dry-run mode to preview changes
- Automatic pagination

## Prerequisites

- Python 3.7 or later
- `requests` (`pip install requests`)

## Authentication

Create an [account API token](https://app.codacy.com/account/access-management) and set it as `CODACY_API_TOKEN`. You can also pass `--token`, or enter it when prompted.

```bash
export CODACY_API_TOKEN=YOUR_API_TOKEN
```

## Usage

```bash
# Interactive: list repositories across your organizations and choose
python3 codacy_follow.py

# Follow all repositories already added to Codacy, in one organization
python3 codacy_follow.py --provider gh --organization ORG_NAME --all

# Also add the ones that are not in Codacy yet
python3 codacy_follow.py --provider gh --organization ORG_NAME --all --add-missing

# Follow specific repositories
python3 codacy_follow.py --provider gh --organization ORG_NAME --reponames "repo1,repo2"

# Preview without changing anything
python3 codacy_follow.py --provider gh --organization ORG_NAME --all --dry-run
```

With no terminal attached (cron, CI) and no `--all` or `--reponames`, a run with `--provider` and `--organization` follows all repositories.

### Command Line Arguments

- `--token`: API token (default: `CODACY_API_TOKEN`, else prompt)
- `--provider`, `--organization`: limit to one organization; use both together
- `--all`: follow all listed repositories without prompting
- `--reponames`: comma-separated repository names; needs `--provider` and `--organization`
- `--add-missing`: add repositories that are not in Codacy yet, then follow them. This can fail with HTTP 402 if your plan does not allow more repositories
- `--filter`: `Synced` (default, repositories you have access to), `NotSynced` (fetched from the Git provider) or `AllSynced` (all in the organization, admin only)
- `--not-followed-only`: in interactive mode, hide repositories you already follow
- `--dry-run`: print intended actions only
- `--baseurl`: Codacy server address, `https://` only (default: `https://api.codacy.com`)
- `--debug`: debug logging, including API responses

## Upgrading from 1.x

- Run from a terminal without `--all` or `--reponames`, the script now asks instead of following everything.
- Repositories not in Codacy are skipped unless you pass `--add-missing`.
- `--baseurl` must use `https://`.

## Exit Codes

- 0: No operation failed
- 1: Listing or one or more operations failed
- 2: Invalid arguments
- 130: Interrupted

## Security Considerations

- Store API tokens securely
- Use minimal required permissions for API tokens
- Consider using a dedicated service account
- Review logs for sensitive information before sharing

## Troubleshooting

Common issues and solutions:

1. Rate Limiting
   - Reduce concurrent requests
   - Check API quotas
   - Implement retry mechanism

2. Permission Errors
   - Verify API token permissions
   - Check organization access
   - Verify repository visibility

3. Connection Issues
   - Check network connectivity
   - Verify base URL
   - Check proxy settings

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## Support

For issues with:
- Codacy API: Visit the [Codacy API documentation](https://api.codacy.com/api/api-docs)
- This script: Open an issue in the repository

## Changelog

### v2.0.0
- Interactive selection, dry-run, and multi-organization support
- Token from the environment or a prompt
- Adding repositories is opt-in via `--add-missing`
- `--baseurl` restricted to `https://`

### v1.0.0
- Initial release with merged functionality
- Added support for specific repository selection
- Implemented comprehensive error handling
- Added debug mode
- Added success/failure tracking
