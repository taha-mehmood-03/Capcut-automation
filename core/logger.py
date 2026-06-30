import time
from pathlib import Path
from datetime import datetime


class AgentLogger:
    def __init__(self, log_file=None):
        self.log_file = Path(log_file) if log_file else None
        self.messages = []
        if self.log_file:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)

    def log(self, message, level="INFO"):
        timestamp = datetime.now().strftime("%H:%M:%S")
        entry = f"[{timestamp}] [{level}] {message}"
        self.messages.append(entry)
        print(entry)
        if self.log_file:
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
