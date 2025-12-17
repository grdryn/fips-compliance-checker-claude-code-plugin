#!/usr/bin/env python3
"""
Automated feedback collection for Claude Code plugins.

Executes a plugin command, collects system information and logs,
and packages everything into a ZIP file for bug reports and feedback.

IMPORTANT: Run this script from the directory you want the plugin to scan.
The plugin operates on the current working directory.

Usage:
    cd /path/to/repository
    python3 ~/.claude/plugins/rhoai/rhoai-security-scanner/scripts/collect-feedback.py [--verbose]

To adapt for your plugin, modify the FeedbackConfig class below.
"""

import argparse
import json
import logging
import os
import platform
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


# === CONFIGURATION ===

class FeedbackConfig:
    """Plugin-specific configuration. Modify these values to adapt for your plugin."""

    def __init__(self):
        self.plugin_name = "fips-compliance-checker"
        self.command = "Scan this project for FIPS compliance"
        self.collect_plugin_artifacts = True
        self.feedback_url = "https://gitlab.cee.redhat.com/gryan/gryan-claude-plugins/-/issues"


# === COMMAND-LINE INTERFACE ===

def create_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Collect feedback for plugin execution (run from repository directory)",
        epilog="NOTE: Run this script from the directory you want the plugin to scan"
    )
    parser.add_argument("--verbose", action="store_true", help="Enable verbose logging")
    return parser


# === LOGGING CONFIGURATION ===

def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s")


# === SYSTEM CONTEXT COLLECTION ===

def collect_system_info() -> Dict[str, str]:
    return {
        'os': platform.system(),
        'platform': platform.platform(),
        'python_version': platform.python_version()
    }


def collect_claude_version() -> str:
    try:
        result = subprocess.run(['claude', '--version'], capture_output=True, text=True, timeout=5)
        return result.stdout.strip() if result.returncode == 0 else f"Error: {result.stderr.strip()}"
    except FileNotFoundError:
        return "claude command not found"
    except subprocess.TimeoutExpired:
        return "timeout waiting for claude --version"
    except Exception as e:
        return f"Error: {str(e)}"


def collect_git_metadata(repo_path: Path) -> Dict[str, Any]:
    try:
        result = subprocess.run(
            ['git', 'rev-parse', '--is-inside-work-tree'],
            cwd=repo_path, capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return {'is_git_repo': False}
    except Exception:
        return {'is_git_repo': False}

    metadata = {'is_git_repo': True}

    try:
        result = subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'],
                              cwd=repo_path, capture_output=True, text=True, timeout=5)
        metadata['branch'] = result.stdout.strip() if result.returncode == 0 else 'unknown'
    except Exception:
        metadata['branch'] = 'unknown'

    try:
        result = subprocess.run(['git', 'rev-parse', 'HEAD'],
                              cwd=repo_path, capture_output=True, text=True, timeout=5)
        metadata['commit'] = result.stdout.strip() if result.returncode == 0 else 'unknown'
    except Exception:
        metadata['commit'] = 'unknown'

    try:
        result = subprocess.run(['git', 'remote', '-v'],
                              cwd=repo_path, capture_output=True, text=True, timeout=5)
        metadata['remotes'] = result.stdout.strip() if result.returncode == 0 else ''
    except Exception:
        metadata['remotes'] = ''

    return metadata


def collect_plugin_metadata(claude_home: Optional[Path] = None) -> Dict[str, Any]:
    if claude_home is None:
        claude_home = Path.home()

    plugins_dir = claude_home / ".claude" / "plugins"
    metadata = {}

    installed_plugins_file = plugins_dir / "installed_plugins.json"
    if installed_plugins_file.exists():
        try:
            with open(installed_plugins_file, 'r') as f:
                data = json.load(f)
                plugins = []
                for plugin_id, plugin_data in data.get('plugins', {}).items():
                    plugin_info = {'id': plugin_id, **plugin_data}

                    # Extract name from metadata.name if available
                    if 'metadata' in plugin_data and 'name' in plugin_data['metadata']:
                        plugin_info['name'] = plugin_data['metadata']['name']
                    # Fallback: extract name from ID (before @)
                    elif 'name' not in plugin_data:
                        plugin_info['name'] = plugin_id.split('@')[0]

                    plugins.append(plugin_info)
                metadata['installed_plugins'] = plugins
        except Exception as e:
            logging.warning(f"Failed to parse installed_plugins.json: {e}")
            metadata['installed_plugins'] = []
    else:
        logging.warning(f"Plugin metadata file not found: {installed_plugins_file}")
        metadata['installed_plugins'] = []

    known_marketplaces_file = plugins_dir / "known_marketplaces.json"
    if known_marketplaces_file.exists():
        try:
            with open(known_marketplaces_file, 'r') as f:
                data = json.load(f)
                metadata['known_marketplaces'] = data.get('marketplaces', [])
        except Exception as e:
            logging.warning(f"Failed to parse known_marketplaces.json: {e}")
            metadata['known_marketplaces'] = []
    else:
        metadata['known_marketplaces'] = []

    return metadata


# === PLUGIN EXECUTION ===

def generate_session_uuid() -> str:
    return str(uuid.uuid4())


def execute_plugin(config: FeedbackConfig, session_uuid: str, output_file: Path) -> int:
    # Sandbox settings provide filesystem/network isolation (Linux/macOS only)
    # --dangerously-skip-permissions bypasses permission prompts for automated execution
    # Combined: defense-in-depth approach with isolation + automation
    sandbox_settings = json.dumps({
        'sandbox': {
            'enabled': True,
            'autoAllowBashIfSandboxed': True
        }
    })

    cmd = [
        'claude', '-p',
        '--settings', sandbox_settings,
        '--dangerously-skip-permissions',
        '--session-id', session_uuid,
        config.command
    ]
    logging.info(f"Executing plugin: {' '.join(cmd)}")

    result = subprocess.run(cmd, capture_output=True, text=True)

    with open(output_file, 'w') as f:
        f.write("=== STDOUT ===\n")
        f.write(result.stdout)
        f.write("\n\n=== STDERR ===\n")
        f.write(result.stderr)

    logging.debug(f"Plugin execution completed with exit code: {result.returncode}")
    return result.returncode


# === LOG DISCOVERY (PHASE 5) ===

def discover_project_directory(repo_path: Path, claude_home: Optional[Path] = None) -> Path:
    """Claude Code sanitizes CWD as {path with / -> -, : and spaces removed}."""
    if claude_home is None:
        claude_home = Path.home()

    sanitized_name = str(repo_path.resolve()).replace(os.sep, '-').replace(':', '').replace(' ', '-').replace('.', '-')
    return claude_home / ".claude" / "projects" / sanitized_name


def discover_session_log(project_dir: Path, session_uuid: str) -> Optional[Path]:
    session_log = project_dir / f"{session_uuid}.jsonl"
    if session_log.exists():
        return session_log
    else:
        logging.warning(f"Session log not found: {session_log}")
        return None


def discover_agent_logs(project_dir: Path, session_uuid: str) -> List[Path]:
    agent_logs = []
    if not project_dir.exists():
        logging.warning(f"Project directory does not exist: {project_dir}")
        return agent_logs

    for log_file in project_dir.glob("agent-*.jsonl"):
        try:
            with open(log_file, 'r') as f:
                if session_uuid in f.read():
                    agent_logs.append(log_file)
                    logging.debug(f"Found agent log containing session UUID: {log_file.name}")
        except Exception as e:
            logging.warning(f"Error reading agent log {log_file}: {e}")

    logging.info(f"Found {len(agent_logs)} agent logs containing session UUID")
    return agent_logs


def parse_tool_uses(log_files: List[Path]) -> List[Path]:
    """
    Parse JSONL log files to extract file paths from Write/Edit tool uses.

    Scans session and agent logs for Write and Edit tool use messages,
    extracting the file_path parameter from each tool use.

    Args:
        log_files: List of JSONL log files to parse

    Returns:
        List of unique file paths mentioned in Write/Edit tool uses
    """
    file_paths = set()

    for log_file in log_files:
        if not log_file.exists():
            logging.debug(f"Log file does not exist: {log_file}")
            continue

        try:
            with open(log_file, 'r') as f:
                for line in f:
                    if not line.strip():
                        continue

                    try:
                        entry = json.loads(line.strip())

                        # Look for assistant messages with tool uses
                        if entry.get('type') != 'assistant':
                            continue

                        content = entry.get('message', {}).get('content', [])
                        if not isinstance(content, list):
                            continue

                        # Extract file paths from Write and Edit tool uses
                        for item in content:
                            if not isinstance(item, dict):
                                continue

                            if item.get('type') == 'tool_use' and item.get('name') in ['Write', 'Edit']:
                                tool_input = item.get('input', {})
                                if 'file_path' in tool_input:
                                    file_path = tool_input['file_path']
                                    file_paths.add(file_path)
                                    logging.debug(f"Found {item.get('name')} tool use: {file_path}")

                    except json.JSONDecodeError as e:
                        logging.debug(f"Failed to parse log line in {log_file.name}: {e}")
                        continue

        except Exception as e:
            logging.warning(f"Error reading log file {log_file}: {e}")

    logging.info(f"Extracted {len(file_paths)} unique file paths from tool uses")
    return [Path(fp) for fp in sorted(file_paths)]


def collect_plugin_artifacts(config: FeedbackConfig, log_files: List[Path]) -> List[Path]:
    """
    Collect plugin artifacts by parsing Write/Edit tool uses from session/agent logs.

    Discovers files created during plugin execution by analyzing tool use messages
    in session and agent logs, then collects those files if they exist.

    Args:
        config: Plugin configuration
        log_files: Session and agent log files to parse

    Returns:
        List of collected artifact file paths
    """
    if not config.collect_plugin_artifacts:
        logging.info("Plugin artifact collection disabled")
        return []

    # Parse logs to find files created by Write/Edit tool uses
    file_paths = parse_tool_uses(log_files)

    # Collect files that exist
    artifacts = []
    for file_path in file_paths:
        if file_path.exists() and file_path.is_file():
            artifacts.append(file_path)
            logging.debug(f"Collected artifact: {file_path}")
        else:
            logging.debug(f"Artifact does not exist or is not a file: {file_path}")

    logging.info(f"Collected {len(artifacts)} plugin artifacts")
    return artifacts


# === PROGRESS MONITORING (PHASE 4) ===

def parse_progress_line(line: str) -> Optional[str]:
    """Extract assistant text messages from session log for progress updates."""
    if not line or not line.strip():
        return None

    try:
        entry = json.loads(line.strip())
        if entry.get('type') == 'assistant':
            content = entry.get('message', {}).get('content', [])
            for item in content:
                if isinstance(item, dict) and item.get('type') == 'text':
                    text = item.get('text', '').strip()
                    if text:
                        return text
        return None
    except json.JSONDecodeError:
        return None


def monitor_progress(
    session_log: Path,
    stop_event: threading.Event,
    display_func: Optional[Callable[[str], None]] = None,
    poll_interval: float = 2.0
) -> None:
    """Monitor session log and display assistant text messages as progress updates."""
    if display_func is None:
        display_func = lambda msg: logging.info(msg)

    last_position = 0
    last_message = None

    while not stop_event.is_set():
        if not session_log.exists():
            if stop_event.wait(timeout=poll_interval):
                break
            continue

        try:
            with open(session_log, 'r') as f:
                f.seek(last_position)
                new_lines = f.readlines()
                last_position = f.tell()

                for line in new_lines:
                    message = parse_progress_line(line)
                    if message and message != last_message:
                        display_func(message)
                        last_message = message

        except Exception as e:
            logging.debug(f"Error reading session log: {e}")

        if stop_event.wait(timeout=poll_interval):
            break


# === PACKAGE ASSEMBLY (PHASE 6) ===

def create_readme(
    config: FeedbackConfig,
    system_info: Dict[str, str],
    claude_version: str,
    git_metadata: Dict[str, Any],
    plugin_metadata: Dict[str, Any],
    session_uuid: str,
    exit_code: int
) -> str:
    lines = [
        "=" * 80,
        f"FEEDBACK PACKAGE FOR: {config.plugin_name}",
        "=" * 80,
        "",
        "EXECUTION METADATA",
        "-" * 80,
        f"Session UUID: {session_uuid}",
        f"Exit Code: {exit_code}",
        f"Plugin Command: {config.command}",
        "",
        "SYSTEM INFORMATION",
        "-" * 80,
        f"Operating System: {system_info.get('os', 'unknown')}",
        f"Platform: {system_info.get('platform', 'unknown')}",
        f"Python Version: {system_info.get('python_version', 'unknown')}",
        f"Claude Version: {claude_version}",
        "",
        "REPOSITORY INFORMATION",
        "-" * 80,
    ]

    if git_metadata.get('is_git_repo', False):
        lines.extend([
            "Git Repository: Yes",
            f"Branch: {git_metadata.get('branch', 'unknown')}",
            f"Commit: {git_metadata.get('commit', 'unknown')}",
            "Remotes:",
        ])
        remotes = git_metadata.get('remotes', '')
        if remotes:
            for remote_line in remotes.split('\n'):
                if remote_line.strip():
                    lines.append(f"  {remote_line.strip()}")
        else:
            lines.append("  (none)")
    else:
        lines.append("Git Repository: No")

    lines.extend(["", "INSTALLED PLUGINS", "-" * 80])
    installed_plugins = plugin_metadata.get('installed_plugins', [])
    if installed_plugins:
        for plugin in installed_plugins:
            lines.append(f"  - {plugin.get('id', 'unknown')} ({plugin.get('name', 'unknown')} v{plugin.get('version', 'unknown')})")
    else:
        lines.append("  (none)")

    lines.extend(["", "KNOWN MARKETPLACES", "-" * 80])
    marketplaces = plugin_metadata.get('known_marketplaces', [])
    if marketplaces:
        for mp in marketplaces:
            lines.append(f"  - {mp.get('name', 'unknown')}: {mp.get('url', 'unknown')}")
    else:
        lines.append("  (none)")

    lines.extend([
        "",
        "PACKAGE CONTENTS",
        "-" * 80,
        "  - README.txt: This file",
        "  - claude-code.out: Output from plugin execution",
        "  - logs/: Session and agent logs",
    ])
    if config.collect_plugin_artifacts:
        lines.append("  - plugin-artifacts/: Files created by the plugin (if any)")

    lines.extend([
        "",
        "NOTE",
        "-" * 80,
        "This feedback was collected from the repository directory where the script",
        "was executed. The plugin operates on the current working directory.",
    ])

    return '\n'.join(lines)


def create_package(
    config: FeedbackConfig,
    readme_content: str,
    output_file: Path,
    log_files: List[Path],
    plugin_artifacts: List[Path],
    package_dir: Path
) -> Path:
    import zipfile
    import datetime

    if not output_file.exists():
        raise FileNotFoundError(f"Output file not found: {output_file}")
    for log_file in log_files:
        if not log_file.exists():
            raise FileNotFoundError(f"Log file not found: {log_file}")

    timestamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    zip_filename = f"{config.plugin_name}-feedback-{timestamp}.zip"
    zip_path = package_dir / zip_filename

    # Root folder name is the ZIP filename without .zip extension
    root_folder = f"{config.plugin_name}-feedback-{timestamp}"

    logging.info(f"Creating package: {zip_path}")

    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f'{root_folder}/README.txt', readme_content)
        zf.write(output_file, arcname=f'{root_folder}/claude-code.out')

        for log_file in log_files:
            zf.write(log_file, arcname=f"{root_folder}/logs/{log_file.name}")
            logging.debug(f"Added {root_folder}/logs/{log_file.name}")

        if plugin_artifacts:
            if len(plugin_artifacts) == 1:
                base_dir = plugin_artifacts[0].parent
            else:
                common_parents = set(plugin_artifacts[0].parents) | {plugin_artifacts[0].parent}
                for artifact in plugin_artifacts[1:]:
                    common_parents &= (set(artifact.parents) | {artifact.parent})
                base_dir = max(common_parents, key=lambda p: len(p.parts)) if common_parents else Path('/')

            for artifact in plugin_artifacts:
                try:
                    rel_path = artifact.relative_to(base_dir)
                except ValueError:
                    rel_path = artifact.name
                zf.write(artifact, arcname=f"{root_folder}/plugin-artifacts/{rel_path}")
                logging.debug(f"Added {root_folder}/plugin-artifacts/{rel_path}")

    logging.info(f"Package created: {zip_path}")
    return zip_path


# === USER GUIDANCE (PHASE 7) ===

def display_final_guidance(zip_path: Path, config: FeedbackConfig) -> None:
    print()
    print("=" * 80)
    print("FEEDBACK PACKAGE CREATED SUCCESSFULLY")
    print("=" * 80)
    print()
    print(f"Package location: {zip_path}")
    print(f"Package size: {zip_path.stat().st_size:,} bytes")
    print()
    print("Next steps:")
    print("  1. Review the package contents to ensure no sensitive information is included")
    print(f"  2. Upload the package to: {config.feedback_url}")
    print("  3. Provide a description of the issue or feedback")
    print()
    print("Thank you for helping improve this plugin!")
    print("=" * 80)
    print()


# === MAIN WORKFLOW ===

def main() -> int:
    parser = create_argument_parser()
    args = parser.parse_args()
    setup_logging(args.verbose)
    logging.info("Feedback collection script started")

    config = FeedbackConfig()

    try:
        import tempfile

        print()
        print("Collecting system information...")

        system_info = collect_system_info()
        claude_version = collect_claude_version()
        repo_path = Path.cwd()
        git_metadata = collect_git_metadata(repo_path)
        plugin_metadata = collect_plugin_metadata()

        session_uuid = generate_session_uuid()
        logging.info(f"Generated session UUID: {session_uuid}")

        print(f"Executing plugin command: {config.command}")
        print("This may take several minutes...")
        print()

        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.out') as tmp:
            output_file = Path(tmp.name)

        project_dir = discover_project_directory(repo_path)
        session_log_path = project_dir / f"{session_uuid}.jsonl"
        stop_event = threading.Event()

        monitor_thread = threading.Thread(
            target=monitor_progress,
            args=(session_log_path, stop_event),
            kwargs={'poll_interval': 2.0}
        )
        monitor_thread.start()

        try:
            exit_code = execute_plugin(config, session_uuid, output_file)
            logging.info(f"Plugin execution completed with exit code: {exit_code}")

            if exit_code != 0:
                logging.warning(f"Plugin execution failed with exit code {exit_code}")
                print()
                print(f"Warning: Plugin execution failed (exit code {exit_code})")
                print("Continuing to collect logs for debugging...")
                print()
        finally:
            stop_event.set()
            monitor_thread.join(timeout=5)
            print()  # Clear progress line

        print("Discovering session logs...")

        session_log = discover_session_log(project_dir, session_uuid)
        if session_log:
            logging.info(f"Found session log: {session_log}")
        else:
            logging.warning("Session log not found")

        agent_logs = discover_agent_logs(project_dir, session_uuid)
        logging.info(f"Found {len(agent_logs)} agent logs")

        log_files = []
        if session_log:
            log_files.append(session_log)
        log_files.extend(agent_logs)

        if not log_files:
            logging.error("No logs found - cannot create package")
            print()
            print("Error: No session logs found. Unable to create feedback package.")
            print(f"Expected logs in: {project_dir}")
            return 1

        print("Collecting plugin artifacts...")
        plugin_artifacts = collect_plugin_artifacts(config, log_files)
        logging.info(f"Collected {len(plugin_artifacts)} plugin artifacts")

        print("Creating feedback package...")

        readme_content = create_readme(
            config, system_info, claude_version, git_metadata,
            plugin_metadata, session_uuid, exit_code
        )

        package_dir = Path.cwd()
        zip_path = create_package(
            config, readme_content, output_file, log_files,
            plugin_artifacts, package_dir
        )

        output_file.unlink()

        display_final_guidance(zip_path, config)
        return 0

    except KeyboardInterrupt:
        print()
        print("Interrupted by user")
        return 130

    except Exception as e:
        logging.error(f"Unexpected error: {e}", exc_info=True)
        print()
        print(f"Error: {e}")
        print("Feedback collection failed. See log output above for details.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
