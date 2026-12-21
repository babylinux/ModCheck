"""The "Servers" window: point Mod Check at a private server and pick what to manage."""
import shlex

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHeaderView, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)

import modcheck
import settings

# One line per server folder: id, kind guessed from its files, a name to start from.
FIND = r"""
cd {dir}/servers || exit 1
for d in */; do
  d=${{d%/}}
  if [ -f "$d/Server/HytaleServer.jar" ]; then kind=hytale name=Hytale
  elif [ -f "$d/server.properties" ]; then
    kind=mods
    name=$(head -1 "$d/README.txt" 2>/dev/null | tr -d '\r\t')
    [ -n "$name" ] || name=$(sed -n 's/^motd=//p' "$d/server.properties" | head -1 | tr -d '\r\t')
    case "$name" in *Homestead*) kind=homestead name=Homestead;; esac
  else continue; fi
  printf '%s\t%s\t%s\n' "$d" "$kind" "$name"
done
"""


class ServersDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Servers")
        self.resize(820, 520)
        now = settings.load()
        self.known = {s["id"]: s for s in now["servers"].values()}
        layout = QVBoxLayout(self)
        intro = QLabel("Only for a private server of your own: a Linux machine you can reach with SSH "
                       "(with a key, no password prompt), managed by Crafty Controller. Leave the address "
                       "empty to check only this computer's mods.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.host = QLineEdit(now["host"], placeholderText="name, address or user@address")
        self.folder = QLineEdit(now["crafty_dir"])
        self.token = QLineEdit(echoMode=QLineEdit.Password)
        self.token.setPlaceholderText("saved; leave empty to keep it" if modcheck.secret("crafty-token")
                                      else "from Crafty, needed to stop and start servers")
        form.addRow("SSH address", self.host)
        form.addRow("Crafty folder on the server", self.folder)
        form.addRow("Crafty API key", self.token)
        layout.addLayout(form)
        find = QPushButton("Find servers")
        find.setAutoDefault(False)
        find.clicked.connect(self.find)
        layout.addWidget(find, 0, Qt.AlignLeft)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Manage", "Name", "Type", "Crafty server ID"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setColumnWidth(2, 260)
        self.table.setColumnWidth(3, 190)
        layout.addWidget(self.table, 1)
        self.message = QLabel(wordWrap=True)
        layout.addWidget(self.message)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for entry in self.known.values():
            self.add(entry["id"], entry["kind"], entry["name"], True)

    def add(self, ident, kind, name, ticked):
        row = self.table.rowCount()
        self.table.insertRow(row)
        box = QCheckBox()
        box.setChecked(ticked)
        choice = QComboBox()
        for value, label in settings.KINDS.items():
            choice.addItem(label, value)
        choice.setCurrentIndex(choice.findData(kind))
        cell = QTableWidgetItem(ident)
        cell.setFlags(Qt.ItemIsEnabled)
        self.table.setCellWidget(row, 0, box)
        self.table.setItem(row, 1, QTableWidgetItem(name or ident[:8]))
        self.table.setCellWidget(row, 2, choice)
        self.table.setItem(row, 3, cell)

    def entries(self):
        return [{"name": self.table.item(r, 1).text().strip(), "id": self.table.item(r, 3).text(),
                 "kind": self.table.cellWidget(r, 2).currentData()}
                for r in range(self.table.rowCount()) if self.table.cellWidget(r, 0).isChecked()]

    def typed(self):
        """The address and folder as typed, or None with the reason shown."""
        host, folder = self.host.text().strip(), self.folder.text().strip().rstrip("/")
        if settings.clean({"host": host, "crafty_dir": folder})["host"]:
            return host, folder
        self.message.setText("Enter an SSH address without spaces, and a folder starting with /.")

    def find(self):
        typed = self.typed()
        if not typed:
            return
        self.message.setText("Looking...")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        old, modcheck.HOST = modcheck.HOST, typed[0]
        try:
            out = modcheck.ssh(FIND.format(dir=shlex.quote(typed[1])), timeout=30).decode(errors="replace")
        except Exception as error:
            self.message.setText(f"{error}\nIf this is the first connection, run  ssh {typed[0]}  once "
                                 "in a terminal and accept the server's key.")
            return
        finally:
            modcheck.HOST = old
            QApplication.restoreOverrideCursor()
        found = [line.split("\t", 2) for line in out.splitlines() if line.count("\t") >= 2]
        self.table.setRowCount(0)
        for ident, kind, name in found:
            mine = self.known.get(ident)
            self.add(ident, mine["kind"] if mine else kind, mine["name"] if mine else name, bool(mine))
        self.message.setText(f"Found {len(found)} server(s). Tick the ones to manage and give them names."
                             if found else "No Hytale or Minecraft servers in that folder.")

    def save(self):
        if not self.host.text().strip():
            settings.save("", self.folder.text().strip(), [])
            return self.accept()
        typed = self.typed()
        if not typed:
            return
        entries = self.entries()
        kept = settings.clean({"host": typed[0], "crafty_dir": typed[1], "servers": entries})["servers"]
        if len(kept) != len(entries):
            self.message.setText("Each server needs its own name, and only one can be Hytale and one Homestead.")
            return
        settings.save(*typed, entries, self.token.text().strip())
        self.accept()
