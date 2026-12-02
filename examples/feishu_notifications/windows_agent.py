"""Compatibility entry for the packaged TaskCarry notification tools."""
if __name__ == "__main__":
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from taskcarry.feishu.windows_agent import (
    local_dir, instance, running_pid, command, login_start, start, run, show, manage, main,
)

if __name__ == "__main__":
    main()
