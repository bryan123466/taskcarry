"""Manage one project's Feishu subscription for the signed-in Windows user."""
import argparse
from contextlib import contextmanager
from datetime import datetime
from getpass import getpass
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from taskcarry.feishu.project_watch import ProjectWatch
from taskcarry.feishu.display import names_path
from taskcarry.feishu.sender import send_text, valid_webhook
from taskcarry.feishu.windows_secret import transform
from taskcarry.core import Core
from taskcarry.store import GovernanceError


def local_dir(control):
    key = hashlib.sha256(os.path.normcase(str(control.resolve())).encode()).hexdigest()[:16]
    return Path(os.environ["LOCALAPPDATA"]) / "TaskCarry" / "notifications" / "feishu" / key


@contextmanager
def instance(directory, *, owner=False):
    import msvcrt
    with (directory / "listener.lock").open("a+b") as lock:
        if lock.seek(0, os.SEEK_END) == 0:
            lock.write(b"1")
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
        else:
            try:
                if owner:
                    (directory / "listener.pid").write_text(str(os.getpid()), encoding="ascii")
                yield True
            finally:
                if owner:
                    (directory / "listener.pid").unlink(missing_ok=True)
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def running_pid(directory):
    # Probe a pre-existing OS lock. A stale PID file after a crash is insufficient.
    if not (directory / "listener.lock").is_file():
        return None
    with instance(directory) as alone:
        if alone:
            return None
        try:
            return int((directory / "listener.pid").read_text(encoding="ascii"))
        except (FileNotFoundError, ValueError):
            return 0  # The owner is still starting.


def command(control):
    interpreter = Path(sys.executable).with_name("pythonw.exe")
    if not interpreter.is_file():
        interpreter = Path(sys.executable)  # CREATE_NO_WINDOW also supports console Python.
    return [str(interpreter), "-I", "-X", "utf8", str(Path(__file__).resolve()), "run", str(control)]


def login_start(control, enable):
    import winreg
    name = "TaskCarry-Feishu-" + local_dir(control).name
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                            access=winreg.KEY_SET_VALUE) as key:
        if enable:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, subprocess.list2cmdline(command(control)))
        else:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass


def start(control, directory):
    running = running_pid(directory)
    if running:
        return running
    child = subprocess.Popen(command(control), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True)
    # Reap the launcher if the manager stays open. Closing the manager still
    # leaves the independently launched listener running.
    threading.Thread(target=child.wait, daemon=True).start()
    for _ in range(40):
        time.sleep(0.15)
        running = running_pid(directory)
        if running:
            return running
    raise RuntimeError("后台程序未成功启动；重新打开管理入口可查看状态或再次启动。")


def run(control, directory, send=send_text):
    dbfile = directory / "subscription.sqlite3"
    if not dbfile.exists():
        return
    watch = ProjectWatch(dbfile)
    with instance(directory, owner=True) as alone:
        if not alone:
            return
        generation, credentials = None, None
        while True:
            try:
                config = watch.settings()
                if not config or not config["enabled"]:
                    return
                if generation != config["generation"]:
                    credentials = json.loads(transform(config["sealed"], encrypt=False))
                    generation = config["generation"]
                identity = Core(control).source()
                if identity["source_id"] != config["project"] or identity.get("writer_state", "active") != "active":
                    raise ValueError("Project writer or identity changed.")
                watch.collect(control)
                watch.transmit_one(control, generation,
                                   lambda text: send(credentials["url"], credentials["secret"], text))
                watch.health()
            except (ValueError, OSError, sqlite3.Error, GovernanceError) as error:
                # Never persist exception text: an HTTP client may include the recipient URL.
                watch.health(type(error).__name__)
            time.sleep(3)


def show(directory):
    path = directory / "subscription.sqlite3"
    if not path.exists():
        print("状态：尚未启用。")
        return
    watch = ProjectWatch(path, inspect_only=True)
    cfg = watch.settings()
    running = running_pid(directory)
    print("订阅：", "已开启" if cfg and cfg["enabled"] else "已关闭",
          " | 后台：", f"正在运行（PID {running}）" if running else "已停止")
    if cfg:
        print("项目：", cfg["project"], " | 已检查至事件序号：", cfg["position"])
        if cfg["sealed"]:
            print("本群展示名称文件：", names_path(directory, cfg["sealed"]))
    successful = watch.last_success()
    print("最近成功：", datetime.fromtimestamp(successful).astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
          if successful else "尚无")
    counts = watch.counts()
    print(f"飞书已接受 {counts.get('accepted',0)} 条，排队 {counts.get('pending',0)} 条，"
          f"失败 {counts.get('http_error',0)+counts.get('rejected',0)} 条，结果待核实 {counts.get('unknown',0)} 条。")
    if cfg and cfg["last_error"]:
        print("最近一次读取异常：", cfg["last_error"])


def login_registered(directory):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            return bool(winreg.QueryValueEx(key, "TaskCarry-Feishu-" + directory.name)[0])
    except FileNotFoundError:
        return False
    except OSError:
        return None


def reminder_status(control):
    """Return only operator-facing facts. Never return recipient credentials or paths."""
    if os.name != "nt":
        return {"supported": False}
    directory = local_dir(control)
    path = directory / "subscription.sqlite3"
    watch = ProjectWatch(path, inspect_only=True) if path.is_file() else None
    cfg = watch.settings() if watch else None
    counts = watch.counts() if cfg else {}
    pid = running_pid(directory) if cfg else None
    return {"supported": True, "configured": bool(cfg and cfg["sealed"]),
            "enabled": bool(cfg and cfg["enabled"]), "running": pid is not None, "pid": pid,
            "login_start": login_registered(directory) if cfg else False,
            "position": cfg["position"] if cfg else None,
            "discussions": watch.discussion_mode(cfg["sealed"]) if cfg else "off", "accepted": counts.get("accepted", 0),
            "failed": counts.get("http_error", 0) + counts.get("rejected", 0),
            "unknown": counts.get("unknown", 0), "last_success": watch.last_success() if cfg else None}


def change_reminders(control, action, url="", secret=""):
    """Shared operations for the terminal and local board. Explicit user action only."""
    if os.name != "nt" or action not in ("enable", "resume", "pause", "forget"):
        raise ValueError("This reminder action is unavailable.")
    core = Core(control)
    identity = core.source()
    project = identity["source_id"]
    if identity.get("writer_state", "active") != "active":
        raise ValueError("Reminders are managed on the active project computer.")
    if action == "enable" and not (valid_webhook(url) and 0 < len(secret.strip()) <= 1024):
        raise ValueError("Check the robot address and signing key.")
    directory = local_dir(control)
    path = directory / "subscription.sqlite3"
    if not path.exists() and action != "enable":
        if action == "resume":
            raise ValueError("Configure a robot first.")
        return reminder_status(control)
    directory.mkdir(parents=True, exist_ok=True)
    watch = ProjectWatch(path)
    cfg = watch.settings()
    if cfg and cfg["project"] != project:
        raise ValueError("The saved subscription belongs to a different project.")
    if action in ("pause", "forget"):
        watch.disable(forget=action == "forget")
        login_start(control, False)
        return reminder_status(control)
    sealed = cfg["sealed"] if cfg else None
    if action == "enable":
        credentials = {"url": url, "secret": secret.strip()}
        try:
            saved = json.loads(transform(sealed, encrypt=False)) if sealed else None
        except (ValueError, OSError):
            saved = None
        if credentials != saved:
            sealed = transform(json.dumps(credentials).encode(), encrypt=True)
        try:
            with names_path(directory, sealed).open("x", encoding="utf-8") as names:
                json.dump({"project_id": project, "use_task_titles": True, "use_document_titles": False,
                           "workers": {}, "tasks": {}, "sources": {}}, names, indent=2)
        except FileExistsError:
            pass
    if not sealed:
        raise ValueError("Configure a robot first.")
    replace = bool(cfg and sealed != cfg["sealed"])
    watch.enable(control, project, sealed, replace=replace)
    try:
        login_start(control, True)
    except OSError:
        pass  # The current session can still send; expose actual login registration separately.
    start(control, directory)
    return reminder_status(control)


def manage(control, directory):
    if not sys.stdin.isatty():
        raise ValueError("请在本机交互窗口配置。")
    core = Core(control)
    project = core.source()["source_id"]
    name = core.store.get("config", "project").get("name", "") or control.name
    print(f"TaskCarry · 飞书群通知\n项目：{name}\n治理目录：{control}")
    show(directory)
    print("\n开启后，这个项目中所有成员新共享的资料都会提醒你选定的群。"
          "\n群里显示工作者、任务和成果名称，并附版次与短指纹。Windows 登录后自动启动，关闭窗口仍然有效。"
          "\n1 开启或恢复　 2 暂停　 3 更换机器人或签名　 4 停用并清除已保存的凭据　 Enter 退出")
    selected = input("请选择：").strip()
    if selected not in ("1", "2", "3", "4"):
        return
    action = {"1": "resume", "2": "pause", "3": "enable", "4": "forget"}[selected]
    url = secret = ""
    if action == "enable" or (action == "resume" and not reminder_status(control)["configured"]):
        action = "enable"
        url = getpass("粘贴群机器人的 Webhook 地址，按 Enter（输入隐藏）：").strip()
        secret = getpass("粘贴签名密钥，按 Enter（输入隐藏）：").strip()
    state = change_reminders(control, action, url, secret)
    if state["enabled"] and not state["login_start"]:
        print("本次登录可使用，Windows 登录后自动启动尚未登记。")
    show(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("manage", "run", "status"))
    parser.add_argument("control", type=Path)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("此后台入口适用于 Windows。")
    control = args.control.resolve()
    directory = local_dir(control)
    if args.action == "run":
        run(control, directory)
    elif args.action == "status":
        show(directory)
    else:
        manage(control, directory)


if __name__ == "__main__":
    main()
