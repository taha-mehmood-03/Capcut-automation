import threading
import time
from pathlib import Path
from datetime import datetime

# Shared across all AgentLogger instances, even ones pointed at different
# files — voice and image generation can now run concurrently (real threads),
# so appends to the same agent_log.txt need to stay non-interleaved.
_log_lock = threading.Lock()


class AgentLogger:
    def __init__(self, log_file=None):
        self.log_file = Path(log_file) if log_file else None
        self.messages = []
        if self.log_file:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)

    def log(self, message, level="INFO"):
        import sys
        timestamp = datetime.now().strftime("%H:%M:%S")
        entry = f"[{timestamp}] [{level}] {message}"
        self.messages.append(entry)
        try:
            print(entry)
        except UnicodeEncodeError:
            try:
                enc = sys.stdout.encoding or "utf-8"
                print(entry.encode(enc, errors="replace").decode(enc))
            except Exception:
                try: print(message)
                except Exception: pass
        if self.log_file:
            with _log_lock:
                with open(self.log_file, "a", encoding="utf-8") as f:
                    f.write(entry + "\n")
        return entry

    def info(self, message):
        return self.log(message, "INFO")

    def warn(self, message):
        return self.log(message, "WARN")

    def error(self, message):
        return self.log(message, "ERROR")

    def success(self, message):
        return self.log(message, "OK")

    def get_recent(self, count=50):
        return self.messages[-count:]

    def clear(self):
        self.messages = []
