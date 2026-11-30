"""Native folder selection on the machine running the local workbench."""
import subprocess
import sys
import threading

PICKER_LOCK = threading.Lock()
SCRIPT = '''on run argv
    try
        set selectedFolder to choose folder with prompt "选择要导入的 Git 仓库目录" default location (POSIX file (item 1 of argv))
        return POSIX path of selectedFolder
    on error number -128
        return ""
    end try
end run'''


class PickerError(RuntimeError):
    def __init__(self, message, status=503):
        super().__init__(message)
        self.status = status


def supported():
    return sys.platform == 'darwin'


def choose_directory(root):
    if not supported():
        raise PickerError('当前系统暂不支持原生目录选择，请填写本地仓库路径', 501)
    if not PICKER_LOCK.acquire(blocking=False):
        raise PickerError('目录选择窗口已打开，请先完成或取消选择', 409)
    try:
        result = subprocess.run(['/usr/bin/osascript', '-e', SCRIPT, str(root)],
                                capture_output=True, text=True, timeout=180)
        if result.returncode:
            raise PickerError('无法打开系统目录窗口，请检查桌面权限，或直接填写路径')
        return result.stdout.strip() or None
    except subprocess.TimeoutExpired as exc:
        raise PickerError('目录选择已超时，请重新打开') from exc
    except OSError as exc:
        raise PickerError('无法启动系统目录窗口，请直接填写路径') from exc
    finally:
        PICKER_LOCK.release()
