# Open Search Batalion Skills Plugin

This is the standalone skill plugin for OpenSearchBatalion.

It packages the `open-search-batalion` agent skill, reference docs, and CLI helper scripts without registering an MCP server. Install this when you want workflow guidance and CLI access separately from the MCP plugin.

## Package Files

- `.claude-plugin/plugin.json` is the Claude Code plugin manifest.
- `.codex-plugin/plugin.json` is the OpenAI Codex plugin manifest.
- `skills/open-search-batalion/` contains the skill, resources, and CLI.

## Install

Claude Code:

```bash
claude plugin marketplace add YOUR_GITHUB_USER/open-search-batalion --scope user
claude plugin install open-search-batalion-skills@opensearchbatalion --scope user
```

OpenAI Codex:

```bash
codex plugin marketplace add YOUR_GITHUB_USER/open-search-batalion --ref main
codex plugin add open-search-batalion-skills@open-search-batalion-marketplace
```

For MCP tool registration, install the separate `open-search-batalion` plugin.
