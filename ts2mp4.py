import sys
import os
import subprocess
import threading
import time
import psutil
from pathlib import Path
from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import *

# =========================================================
# THEME SYSTEM
# =========================================================

PRIMARY = "#0052CC"
SUCCESS = "#36B37E"
ERROR = "#FF5630"
INFO = "#2684FF"

LIGHT_THEME = """
QMainWindow { background-color: #F4F6F8; }
QFrame { background-color: white; border-radius: 8px; border: 1px solid #DFE1E6; }
QPushButton {
    background-color: #0052CC;
    color: white;
    padding: 8px 16px;
    border-radius: 6px;
    font-weight: 600;
}
QPushButton:hover { background-color: #003F9E; }
QPushButton:pressed { background-color: #002F6C; }
QLabel { color: #172B4D; }
QTableWidget { background: white; border-radius: 6px; }
QTextEdit { background: #F9FAFB; border-radius: 6px; }
"""

DARK_THEME = """
QMainWindow { background-color: #1E1E1E; }
QFrame { background-color: #2D2D2D; border-radius: 8px; border: 1px solid #444; }
QPushButton {
    background-color: #0052CC;
    color: white;
    padding: 8px 16px;
    border-radius: 6px;
}
QPushButton:hover { background-color: #003F9E; }
QLabel { color: #EAEAEA; }
QTableWidget { background: #2D2D2D; }
QTextEdit { background: #1E1E1E; }
"""

# =========================================================
# CONVERSION WORKER (Threaded)
# =========================================================

class ConverterThread(QThread):
    progress = Signal(int, float)
    log = Signal(str, str)
    finished = Signal(int)

    def __init__(self, row, input_file):
        super().__init__()
        self.row = row
        self.input_file = input_file
        self.running = True

    def run(self):
        output_file = str(Path(self.input_file).with_suffix(".mp4"))

        commands = [
            # 1. Clean remux with recovery
            ["ffmpeg", "-fflags", "+genpts+igndts", "-err_detect", "ignore_err",
            "-i", self.input_file, "-c", "copy", "-map", "0", "-y", output_file],

            # 2. Remove data stream
            ["ffmpeg", "-i", self.input_file,
            "-map", "0:v", "-map", "0:a",
            "-c", "copy", "-y", output_file],

            # 3. Fix audio only
            ["ffmpeg", "-i", self.input_file,
            "-c:v", "copy", "-c:a", "aac",
            "-y", output_file],

            # 4. Full fallback
            ["ffmpeg", "-i", self.input_file,
            "-c:v", "libx264", "-c:a", "aac",
            "-y", output_file],
        ]

        for i, cmd in enumerate(commands):
            self.log.emit(f"Trying method {i+1}...", "info")

            process = subprocess.run(cmd, stderr=subprocess.PIPE, text=True)

            if process.returncode == 0:
                self.log.emit(f"Success using method {i+1}", "success")
                self.finished.emit(self.row)
                return
            else:
                self.log.emit("Failed attempt, trying next...", "error")

        self.log.emit("All methods failed.", "error")
        self.finished.emit(self.row)

    def _get_duration(self, line):
        try:
            if "Duration" not in line:
                return 0.0

            t = line.split("Duration:")[1].split(",")[0].strip()

            if t == "N/A":
                return 0.0

            return self._time_to_seconds(t)

        except:
            return 0.0

    def _get_time(self, line):
        try:
            if "time=" not in line:
                return 0.0

            t = line.split("time=")[1].split(" ")[0].strip()

            if t == "N/A":
                return 0.0

            return self._time_to_seconds(t)

        except:
            return 0.0

    def _time_to_seconds(self, t):
        try:
            parts = t.split(":")
            
            if len(parts) == 3:
                h, m, s = parts
                return float(h) * 3600 + float(m) * 60 + float(s)
            
            elif len(parts) == 2:
                m, s = parts
                return float(m) * 60 + float(s)
            
            elif len(parts) == 1:
                return float(parts[0])  # already seconds
            
            else:
                return 0.0

        except:
            return 0.0


# =========================================================
# MAIN WINDOW
# =========================================================

class EnterpriseConverter(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Enterprise TS → MP4 Studio Converter")
        self.setMinimumSize(900, 600)
        self.setAcceptDrops(True)

        self.threads = {}
        self.dark_mode = False

        self.init_ui()
        self.apply_theme()

        self.timer = QTimer()
        self.timer.timeout.connect(self.update_resources)
        self.timer.start(1000)

    # ===================== UI =====================

    def init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setSpacing(16)
        main_layout.setContentsMargins(16, 16, 16, 16)

        # Header
        header = QHBoxLayout()
        title = QLabel("TS → MP4 Professional Converter")
        title.setFont(QFont("Segoe UI", 20, QFont.Bold))
        header.addWidget(title)

        header.addStretch()

        theme_btn = QPushButton("Toggle Theme")
        theme_btn.clicked.connect(self.toggle_theme)
        header.addWidget(theme_btn)

        main_layout.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(16)

        # Sidebar
        self.sidebar = QFrame()
        self.sidebar.setFixedWidth(180)
        side_layout = QVBoxLayout(self.sidebar)

        add_file = QPushButton("Add Files")
        add_file.clicked.connect(self.add_files)

        add_folder = QPushButton("Add Folder")
        add_folder.clicked.connect(self.add_folder)

        start_btn = QPushButton("Start Conversion")
        start_btn.clicked.connect(self.start_conversion)

        side_layout.addWidget(add_file)
        side_layout.addWidget(add_folder)
        side_layout.addWidget(start_btn)
        side_layout.addStretch()

        # Center - File Table
        self.center = QFrame()
        center_layout = QVBoxLayout(self.center)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["File Name", "Size", "Status", "Progress"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)

        center_layout.addWidget(self.table)

        # Right - Logs
        self.right = QFrame()
        self.right.setFixedWidth(260)
        right_layout = QVBoxLayout(self.right)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)

        right_layout.addWidget(QLabel("Real-time Logs"))
        right_layout.addWidget(self.log_view)

        body.addWidget(self.sidebar)
        body.addWidget(self.center)
        body.addWidget(self.right)

        main_layout.addLayout(body)

        # Status Bar
        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.cpu_label = QLabel()
        self.mem_label = QLabel()
        self.status.addPermanentWidget(self.cpu_label)
        self.status.addPermanentWidget(self.mem_label)

    # ===================== FILE HANDLING =====================

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Select TS Files", "", "TS Files (*.ts)")
        for f in files:
            self.add_to_table(f)

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Folder")
        if folder:
            for file in Path(folder).glob("*.ts"):
                self.add_to_table(str(file))

    def add_to_table(self, file):
        row = self.table.rowCount()
        self.table.insertRow(row)

        size = f"{round(os.path.getsize(file)/1024/1024,2)} MB"

        self.table.setItem(row, 0, QTableWidgetItem(file))
        self.table.setItem(row, 1, QTableWidgetItem(size))
        self.table.setItem(row, 2, QTableWidgetItem("Queued"))

        progress = QProgressBar()
        progress.setValue(0)
        self.table.setCellWidget(row, 3, progress)

    # ===================== CONVERSION =====================

    def start_conversion(self):
        for row in range(self.table.rowCount()):
            file = self.table.item(row, 0).text()
            thread = ConverterThread(row, file)
            thread.progress.connect(self.update_progress)
            thread.log.connect(self.add_log)
            thread.finished.connect(self.mark_finished)
            self.threads[row] = thread
            thread.start()
            self.table.item(row, 2).setText("Processing")

    def update_progress(self, row, value):
        self.table.cellWidget(row, 3).setValue(value)

    def mark_finished(self, row):
        self.table.item(row, 2).setText("Completed")

    # ===================== LOGGING =====================

    def add_log(self, message, level):
        color = INFO
        if level == "success":
            color = SUCCESS
        elif level == "error":
            color = ERROR

        self.log_view.append(f'<span style="color:{color}">{message}</span>')

    # ===================== RESOURCES =====================

    def update_resources(self):
        cpu = psutil.cpu_percent()
        mem = psutil.virtual_memory().percent
        self.cpu_label.setText(f"CPU: {cpu}%")
        self.mem_label.setText(f"RAM: {mem}%")

    # ===================== DRAG & DROP =====================

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            file = url.toLocalFile()
            if file.endswith(".ts"):
                self.add_to_table(file)

    # ===================== THEME =====================

    def toggle_theme(self):
        self.dark_mode = not self.dark_mode
        self.apply_theme()

    def apply_theme(self):
        if self.dark_mode:
            self.setStyleSheet(DARK_THEME)
        else:
            self.setStyleSheet(LIGHT_THEME)


# =========================================================
# RUN
# =========================================================

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = EnterpriseConverter()
    window.show()
    sys.exit(app.exec())