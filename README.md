# Claude Plugin Marketplace

A collection of specialized Claude Code plugins providing domain-specific capabilities through agent-based workflows.

## Quick Start

1. **Add the marketplace** to Claude Code:
   ```
   claude plugin marketplace add https://gitlab.cee.redhat.com/gryan/gryan-claude-plugins.git
   ```

2. **Install the FIPS compliance checker plugin**:
   ```
   claude plugin install fips-compliance-checker@gryan-claude-plugins
   ```

3. **Run a scan**:
   ```
   claude "Scan this project for FIPS compliance"
   ```

4. **Collect feedback to report issues**:
   ```
   python3 ~/.claude/plugins/marketplaces/gryan-claude-plugins/fips-compliance-checker/scripts/collect-feedback.py
   ```

## Adding This Marketplace

From within a Claude Code session, add this marketplace using the following slash command:

```
/plugin marketplace add https://gitlab.cee.redhat.com/gryan/gryan-claude-plugins.git
```

Verify the marketplace was added:

```
/plugin marketplace list
```

## Installing Plugins

### Interactive Installation (Recommended)

Browse and install plugins interactively:

```
/plugin
```

### Direct Installation

Install a specific plugin from this marketplace:

```
/plugin install <plugin-name>@<marketplace-name>
```

Example:

```
/plugin install fips-compliance-checker@gryan-claude-plugins
```

## Available Plugins

### fips-compliance-checker

FIPS 140-3 compliance auditing for containerized applications on RHEL 9+.

**Usage:**
- Natural language: "Check if my app is FIPS compliant"
- Slash command: `/fips-compliance-checker:fips-scan` or `/fips-compliance-checker:fips-scan quay.io/myorg/myapp:v1.2.3`

See [fips-compliance-checker/README.md](./fips-compliance-checker/README.md) for detailed documentation.

## Verification

View installed plugins and their status:

```
/plugin
```

## Documentation

For detailed plugin documentation and development information, see [CLAUDE.md](./CLAUDE.md).
