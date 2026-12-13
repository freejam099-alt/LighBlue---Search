# Plugins

This directory contains installable agent plugin packages published from this repository.

The repository root is the marketplace for both supported clients:

- Claude Code reads `.claude-plugin/marketplace.json`
- OpenAI Codex reads `.agents/plugins/marketplace.json`

The marketplace catalogs expose two plugin packages:

- `plugins/open-search-batalion` registers the hosted MCP server.
- `plugins/open-search-batalion-skills` ships the standalone agent skill and CLI helpers.

## Install

Claude Code:

```bash
claude plugin marketplace add YOUR_GITHUB_USER/open-search-batalion --scope user
claude plugin install open-search-batalion@opensearchbatalion --scope user
claude plugin install open-search-batalion-skills@opensearchbatalion --scope user
```

OpenAI Codex:

```bash
codex plugin marketplace add YOUR_GITHUB_USER/open-search-batalion --ref main
codex plugin add open-search-batalion@open-search-batalion-marketplace
codex plugin add open-search-batalion-skills@open-search-batalion-marketplace
```

The MCP plugin registers the hosted OpenSearchBatalion server at `http://localhost:8000/batalion/mcp`.
The skills plugin installs agent instructions and CLI helpers. Users do not need to clone this repository or run the server locally.
