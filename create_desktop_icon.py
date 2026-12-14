"""
create_desktop_icon.py
----------------------
Detects OS (Windows or macOS) and creates a one-click Desktop launcher shortcut
named `AI Stock Scanner` that activates the local Python virtual environment
and executes `app.py`.
"""

from __future__ import annotations

import base64
import logging
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("create_desktop_icon")

BASE_DIR = Path(__file__).resolve().parent
APP_NAME = "AI Stock Scanner"


def _run_powershell_utf16(script: str) -> subprocess.CompletedProcess[str]:
    """Run a PowerShell script via Base64 UTF-16LE -EncodedCommand to preserve Unicode paths."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return subprocess.run(
        ["powershell", "-NoProfile", "-EncodedCommand", encoded],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


def _get_windows_desktop_dir() -> Path:
    """Resolve user's Desktop folder on Windows (handles OneDrive and localized folder names)."""
    try:
        ps = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; [Environment]::GetFolderPath('Desktop')"
        result = _run_powershell_utf16(ps)
        desktop_str = result.stdout.strip()
        if desktop_str:
            p = Path(desktop_str)
            if p.exists():
                return p
    except Exception:
        pass
    return Path.home() / "Desktop"


def _create_windows_shortcut() -> Path:
    """Create a batch launcher + Windows `.lnk` Desktop shortcut named `AI Stock Scanner`."""
    launcher_bat = BASE_DIR / "launch_scanner.bat"
    venv_activate = BASE_DIR / ".venv" / "Scripts" / "activate.bat"
    venv_python = BASE_DIR / ".venv" / "Scripts" / "python.exe"

    if venv_python.exists():
        activate_line = f'"{venv_python}" "{BASE_DIR / "app.py"}"'
    else:
        activate_line = f'"{sys.executable}" "{BASE_DIR / "app.py"}"'

    bat_content = (
        "@echo off\n"
        f'cd /d "{BASE_DIR}"\n'
        "echo Starting a fresh full-market Thai Stock AI Screener run...\n"
        f"{activate_line}\n"
        "echo.\n"
        "echo Scanner finished. Review output\\daily_report.html above.\n"
        "pause\n"
    )
    launcher_bat.write_text(bat_content, encoding="utf-8")

    desktop_dir = _get_windows_desktop_dir()
    desktop_dir.mkdir(parents=True, exist_ok=True)
    shortcut_path = desktop_dir / f"{APP_NAME}.lnk"

    # WScript.Shell COM Save() uses legacy ANSI path encoding on Windows, which fails
    # when the Desktop path contains non-ASCII characters (e.g. Thai folder names).
    # Create the .lnk in an ASCII temp path first, then move it via Unicode-safe shutil.move.
    with tempfile.TemporaryDirectory(prefix="ai_scanner_lnk_") as tmp_dir:
        tmp_lnk = Path(tmp_dir) / f"{APP_NAME}.lnk"
        lnk_ps = str(tmp_lnk).replace("'", "''")
        bat_ps = str(launcher_bat).replace("'", "''")
        dir_ps = str(BASE_DIR).replace("'", "''")

        ps_script = (
            "$WshShell = New-Object -ComObject WScript.Shell; "
            f"$Shortcut = $WshShell.CreateShortcut('{lnk_ps}'); "
            f"$Shortcut.TargetPath = '{bat_ps}'; "
            f"$Shortcut.WorkingDirectory = '{dir_ps}'; "
            "$Shortcut.Description = 'Launch Thai Stock AI Screener'; "
            "$Shortcut.IconLocation = 'shell32.dll,23'; "
            "$Shortcut.Save()"
        )
        _run_powershell_utf16(ps_script)
        shutil.move(str(tmp_lnk), str(shortcut_path))
    return shortcut_path


def _create_macos_shortcut() -> Path:
    """Create an executable `.command` file on macOS Desktop."""
    desktop_dir = Path.home() / "Desktop"
    desktop_dir.mkdir(parents=True, exist_ok=True)
    shortcut_path = desktop_dir / f"{APP_NAME}.command"

    venv_activate = BASE_DIR / ".venv" / "bin" / "activate"
    if venv_activate.exists():
        run_cmd = f'source "{venv_activate}"\npython "{BASE_DIR / "app.py"}"'
    else:
        run_cmd = f'"{sys.executable}" "{BASE_DIR / "app.py"}"'

    script_content = (
        "#!/bin/bash\n"
        f'cd "{BASE_DIR}" || exit 1\n'
        'echo "Starting Thai Stock AI Screener..."\n'
        f"{run_cmd}\n"
        'echo ""\n'
        'read -n 1 -s -r -p "Press any key to close..."\n'
    )
    shortcut_path.write_text(script_content, encoding="utf-8")
    current_mode = shortcut_path.stat().st_mode
    shortcut_path.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return shortcut_path


def create_desktop_icon() -> Path:
    """Create the Desktop launcher shortcut for Windows or macOS."""
    system = platform.system()
    if system == "Windows":
        path = _create_windows_shortcut()
        logger.info("Created Windows Desktop shortcut: %s", path)
        return path
    elif system == "Darwin":
        path = _create_macos_shortcut()
        logger.info("Created macOS Desktop launcher: %s", path)
        return path
    else:
        raise NotImplementedError(f"Unsupported OS for Desktop shortcut creation: {system}")


if __name__ == "__main__":
    created = create_desktop_icon()
    print(f"Desktop shortcut created successfully: {created}")
