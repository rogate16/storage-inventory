"""Storage Inventory — Windows, Python 3.10+, PySide6.
Run with --self-test to test inventory operations without Windows or Qt.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

FIELDS = ["id", "alias", "model", "serial", "unique_id", "bus", "media",
          "capacity_bytes", "free_bytes", "measurement", "volumes", "online",
          "first_seen", "last_seen"]
STORAGE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$physical = @()
try { $physical = @(Get-PhysicalDisk -ErrorAction Stop) } catch {}
$results = @()
foreach ($disk in @(Get-Disk -ErrorAction Stop)) {
    $bus = [string]$disk.BusType
    if ($bus -in @('File Backed Virtual','Virtual','Spaces','Storage Spaces')) { continue }
    $serial = ([string]$disk.SerialNumber).Trim()
    $media = ''
    if ($serial) {
        $matches = @($physical | Where-Object {
            ([string]$_.SerialNumber).Trim() -eq $serial
        })
        if ($matches.Count -eq 1) { $media = [string]$matches[0].MediaType }
    }
    $free = [Int64]0
    $readable = 0
    $unreadable = 0
    $labels = @()
    $quality = 'unknown'
    if (-not $disk.IsOffline) {
        try {
            $parts = @(Get-Partition -DiskNumber $disk.Number -ErrorAction Stop)
            foreach ($p in $parts) {
                # Do not count reserved, EFI, recovery or hidden system partitions.
                $gpt = ([string]$p.GptType).Trim('{}').ToLowerInvariant()
                if (($p.IsSystem -and -not $p.DriveLetter) -or $p.IsHidden -or
                    $gpt -in @('c12a7328-f81f-11d2-ba4b-00a0c93ec93b',
                               'e3c9e316-0b5c-4db8-817d-f92df00215ae',
                               'de94bba4-06d1-4d40-a16a-bfd50179d6ac') -or
                    [string]$p.Type -in @('Reserved','System','Recovery')) { continue }
                try {
                    $v = Get-Volume -Partition $p -ErrorAction Stop
                    if ($null -eq $v -or $null -eq $v.SizeRemaining -or
                        $null -eq $v.Size -or $v.Size -le 0 -or
                        -not $v.FileSystem -or [string]$v.FileSystem -in @('RAW','Unknown')) {
                        $unreadable++
                        continue
                    }
                    $free += [Int64]$v.SizeRemaining
                    $readable++
                    $letter = if ($v.DriveLetter) { "$($v.DriveLetter):" } else { '(no letter)' }
                    $labels += ($letter + ' ' + [string]$v.FileSystemLabel).Trim()
                } catch { $unreadable++ }
            }
            if ($readable -gt 0) {
                $quality = if ($unreadable -gt 0) { 'partial' } else { 'complete' }
            } elseif ($unreadable -eq 0) {
                $quality = 'complete'
            }
        } catch {}
    }
    $results += [pscustomobject]@{
        model = [string]$disk.FriendlyName
        serial = $serial
        unique_id = ([string]$disk.UniqueId).Trim()
        bus = $bus
        media = $media
        capacity_bytes = [string]$disk.Size
        free_bytes = if ($quality -eq 'unknown') { '' } else { [string]$free }
        measurement = $quality
        volumes = ($labels -join '; ')
    }
}
ConvertTo-Json -InputObject @($results) -Compress -Depth 4
"""

def timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")

def normalized(value):
    return str(value or "").strip().casefold()

def identifier(value):
    v = normalized(value)
    if v in {"", "unknown", "none", "n/a", "not specified", "default string",
             "00000000", "123456789", "0123456789"}:
        return ""
    if v.replace("-", "").replace(" ", "").strip("0") == "":
        return ""
    return v

def number(value):
    try:
        n = int(value)
        return n if n >= 0 else None
    except (ValueError, TypeError):
        return None

def fmt(value):
    n = number(value)
    if n is None:
        return "—"
    for divisor, unit in [(10**12, "TB"), (10**9, "GB"), (10**6, "MB"), (10**3, "KB")]:
        if n >= divisor:
            return f"{n/divisor:,.2f} {unit}"
    return f"{n:,} B"

def read_inventory(path):
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or not set(FIELDS).issubset(reader.fieldnames):
            raise ValueError("CSV columns are missing or invalid. Restore the original header before scanning.")
        records = [{k: row.get(k, "") or "" for k in FIELDS} for row in reader]
    ids = [r["id"] for r in records]
    if any(not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("CSV contains missing or duplicate inventory IDs. Repair it before scanning.")
    for row in records:
        if number(row["capacity_bytes"]) is None or (row["free_bytes"] and number(row["free_bytes"]) is None):
            raise ValueError("CSV contains invalid byte counts. No changes were made.")
        if row["measurement"] not in {"complete", "partial", "unknown"} or row["online"] not in {"yes", "no"}:
            raise ValueError("CSV contains invalid measurement or connection status.")
    return records

def write_inventory(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic replacement: a failed or locked write leaves the existing CSV intact.
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="",
                                         dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows({k: row.get(k, "") for k in FIELDS} for row in records)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp and tmp.exists():
            tmp.unlink()

def scan_windows():
    if sys.platform != "win32":
        raise RuntimeError("Live scanning requires Windows. Use --demo for sample data.")
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", STORAGE_SCRIPT],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf-8", errors="replace").strip() or
                           "Windows storage query failed.")
    output = proc.stdout.decode("utf-8-sig", errors="strict").strip()
    if not output:
        raise RuntimeError("Windows returned no scan result; previous inventory was preserved.")
    data = json.loads(output)
    if not isinstance(data, list) or not all(isinstance(d, dict) for d in data):
        raise RuntimeError("Unexpected Windows storage response.")
    return data

def reconcile(previous, detected, now=None):
    """Match strong identifiers only; never guess from model, size or drive letter."""
    now = now or timestamp()
    records = [dict(r, online="no") for r in previous]
    used = set()
    warnings = []
    serial_counts = Counter(identifier(d.get("serial")) for d in detected)
    uid_counts = Counter(identifier(d.get("unique_id")) for d in detected)
    for d in detected:
        model = str(d.get("model") or "Unknown disk")
        serial = identifier(d.get("serial"))
        uid = identifier(d.get("unique_id"))
        cap = number(d.get("capacity_bytes"))
        free = number(d.get("free_bytes"))
        quality = d.get("measurement", "unknown")
        if cap is None or cap == 0:
            warnings.append(f"{model}: invalid capacity; not registered.")
            continue
        if free is not None and free > cap:
            free, quality = None, "unknown"
        if free is None:
            quality = "unknown"
        if quality not in {"complete", "partial", "unknown"}:
            quality = "unknown"
        if quality == "unknown":
            free = None
        serial_valid = bool(serial and serial_counts[serial] == 1)
        uid_valid = bool(uid and uid_counts[uid] == 1)
        sc = [r for r in records if serial_valid and identifier(r["serial"]) == serial]
        uc = [r for r in records if uid_valid and identifier(r["unique_id"]) == uid]
        # Prefer a unique serial; use unique ID to disambiguate and detect conflicts.
        match = None
        if len(sc) == 1:
            match = sc[0]
            if uid_valid and identifier(match["unique_id"]) and identifier(match["unique_id"]) != uid:
                warnings.append(f"{model}: serial matches but Windows unique ID changed; skipped to prevent a wrong merge.")
                continue
            if uc and match not in uc:
                warnings.append(f"{model}: serial and unique ID refer to different records; skipped.")
                continue
        elif len(uc) == 1 and (not sc or uc[0] in sc):
            match = uc[0]
        elif sc or uc:
            warnings.append(f"{model}: ambiguous identifier; skipped.")
            continue
        if match is not None and match["id"] in used:
            warnings.append(f"{model}: duplicate scan match; skipped.")
            continue
        if match is None:
            if not (serial_valid or uid_valid):
                warnings.append(f"{model}: no trustworthy unique identifier; not counted.")
                continue
            # A collision on a serial with no matching unique ID can be an adapter
            # or a genuinely different physical drive. Do not silently double count.
            if serial and any(identifier(r["serial"]) == serial for r in records):
                if not uid_valid or any(not identifier(r["unique_id"]) for r in records
                                        if identifier(r["serial"]) == serial):
                    warnings.append(f"{model}: reused serial without reliable disambiguation; skipped.")
                    continue
            match = {k: "" for k in FIELDS}
            match.update(id=str(uuid.uuid4()), first_seen=now)
            records.append(match)
        used.add(match["id"])
        match.update(model=model, capacity_bytes=str(cap),
                     free_bytes="" if free is None else str(free),
                     measurement=quality, volumes=str(d.get("volumes") or ""),
                     online="yes", last_seen=now,
                     bus=str(d.get("bus") or ""), media=str(d.get("media") or ""))
        # Preserve a previously known identity when an adapter omits it.
        if serial_valid:
            match["serial"] = str(d.get("serial")).strip()
        if uid_valid:
            match["unique_id"] = str(d.get("unique_id")).strip()
    return records, warnings

def summarize(records):
    known = [r for r in records if number(r["free_bytes"]) is not None]
    online = [r for r in records if r["online"] == "yes"]
    return {
        "capacity": sum(number(r["capacity_bytes"]) or 0 for r in records),
        "free": sum(number(r["free_bytes"]) or 0 for r in known),
        "online_free": sum(number(r["free_bytes"]) or 0 for r in known if r["online"] == "yes"),
        "offline_free": sum(number(r["free_bytes"]) or 0 for r in known if r["online"] != "yes"),
        "online": len(online), "count": len(records),
        "incomplete": sum(r["measurement"] != "complete" or number(r["free_bytes"]) is None for r in records),
    }

def demo_disk(serial, size, free, model="Test Drive", uid=None, **kw):
    return dict(serial=serial, unique_id=uid or ("UID-" + serial), model=model,
                capacity_bytes=str(size), free_bytes=str(free), media="SSD",
                bus="SATA", measurement="complete", volumes="D: Data", **kw)

def self_test():
    import unittest
    class InventoryTests(unittest.TestCase):
        def test_new_update_offline_and_totals(self):
            a, b = demo_disk("S1", 1000, 600), demo_disk("S2", 2000, 900)
            rows, w = reconcile([], [a,b], "first")
            self.assertFalse(w)
            rows[0]["alias"] = "Backup"
            original = rows[0]["id"]
            rows, w = reconcile(rows, [dict(a, free_bytes="400", volumes="G: New"), demo_disk("S3",3000,1500)], "second")
            self.assertFalse(w)
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0]["id"], original)
            self.assertEqual(rows[0]["alias"], "Backup")
            self.assertEqual(rows[1]["online"], "no")
            self.assertEqual(rows[1]["last_seen"], "first")
            self.assertEqual(summarize(rows)["free"], 2800)
            self.assertEqual(summarize(rows)["online_free"], 1900)
            self.assertEqual(summarize(rows)["capacity"], 6000)
        def test_fallback(self):
            d = demo_disk("S1", 1000, 500)
            rows, _ = reconcile([], [d])
            rows, w = reconcile(rows, [dict(d, serial="")])
            self.assertFalse(w)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["serial"],"S1")
        def test_duplicate_serial(self):
            d1 = demo_disk("same",1000,500,uid="U1")
            d2 = demo_disk("same",1000,200,uid="U2")
            rows, w = reconcile([], [d1,d2])
            self.assertFalse(w)
            self.assertEqual(len(rows),2)
            rows, w = reconcile(rows,[d2,d1])
            self.assertFalse(w)
            self.assertEqual(len(rows),2)
        def test_unidentified_and_conflict(self):
            rows, w = reconcile([], [dict(demo_disk("",1000,500),unique_id="")])
            self.assertEqual(len(rows),0)
            self.assertTrue(w)
            rows, _ = reconcile([], [demo_disk("S1",1000,500), demo_disk("S2",1000,500)])
            result, w = reconcile(rows,[demo_disk("S1",1000,500,uid="UID-S2")])
            self.assertTrue(w)
            self.assertEqual(len(result),2)
            result, w = reconcile(rows,[demo_disk("S1",1000,500,uid="DIFFERENT")])
            self.assertTrue(w)
            self.assertEqual(len(result),2)
        def test_csv_round_trip_and_unknown(self):
            rows, _ = reconcile([], [dict(demo_disk("S1",1000,500),free_bytes="",measurement="unknown")])
            self.assertEqual(summarize(rows)["incomplete"],1)
            self.assertEqual(summarize(rows)["free"],0)
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp)/"drives.csv"
                rows[0]["alias"]="Backup, archive"
                write_inventory(path, rows)
                self.assertEqual(read_inventory(path),rows)
        def test_no_guess_on_model(self):
            rows,_=reconcile([], [demo_disk("A",1000,200)])
            rows,_=reconcile(rows,[demo_disk("B",1000,500)])
            self.assertEqual(len(rows),2)
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(InventoryTests)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1

def run_gui(path, demo=False):
    try:
        from PySide6.QtCore import Qt, QThread, Signal, QTimer, QUrl
        from PySide6.QtGui import QDesktopServices, QColor
        from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
            QHBoxLayout, QGridLayout, QLabel, QPushButton, QFrame, QTableWidget,
            QTableWidgetItem, QHeaderView, QMessageBox, QInputDialog, QAbstractItemView,
            QProgressBar, QSizePolicy)
    except ImportError:
        print("Install PySide6 first: python -m pip install PySide6")
        return 1

    class Worker(QThread):
        result = Signal(object)
        failed = Signal(str)
        def run(self):
            try:
                if demo:
                    data = [demo_disk("DEMO-1",10**12,350*10**9,"Samsung NVMe"),
                            dict(demo_disk("DEMO-2",2*10**12,10**12,"WD Blue"),
                                 media="HDD", bus="USB", volumes="E: Media; F: Archive")]
                else:
                    data = scan_windows()
                self.result.emit(data)
            except Exception as exc:
                self.failed.emit(str(exc))

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.rows = []
            self.worker = None
            self.dirty = False
            self.valid = True
            self.setWindowTitle("Storage Inventory" + (" — Demo" if demo else ""))
            self.resize(1120, 690)
            self.setMinimumSize(760, 540)
            root = QWidget()
            self.setCentralWidget(root)
            layout=QVBoxLayout(root); layout.setContentsMargins(24,22,24,18); layout.setSpacing(14)
            header=QHBoxLayout()
            headline=QVBoxLayout()
            title=QLabel("Storage Inventory"); title.setObjectName("heading")
            sub=QLabel("Physical disks • connected and last-known offline storage"); sub.setObjectName("muted")
            headline.addWidget(title); headline.addWidget(sub)
            header.addLayout(headline); header.addStretch()
            self.refresh=QPushButton("Refresh"); self.refresh.setObjectName("primary")
            self.refresh.clicked.connect(self.start_scan); header.addWidget(self.refresh)
            self.csv_btn=QPushButton("Open CSV"); self.csv_btn.clicked.connect(self.open_csv); header.addWidget(self.csv_btn)
            layout.addLayout(header)
            hero=QFrame(); hero.setObjectName("hero")
            hero_l=QVBoxLayout(hero); hero_l.setContentsMargins(20,13,20,16); hero_l.setSpacing(4)
            hero_l.addWidget(QLabel("TOTAL AVAILABLE STORAGE"))
            self.total=QLabel("—"); self.total.setObjectName("big"); hero_l.addWidget(self.total)
            self.total_note=QLabel("Known free space across your inventory"); self.total_note.setWordWrap(True); hero_l.addWidget(self.total_note)
            self.bar=QProgressBar(); self.bar.setRange(0,1000); self.bar.setTextVisible(False); self.bar.setFixedHeight(10); hero_l.addWidget(self.bar)
            layout.addWidget(hero)
            grid=QGridLayout(); grid.setSpacing(10)
            self.metrics={}
            for i,(key,label) in enumerate([("capacity","Physical capacity"),("online_free","Connected free"),("offline_free","Offline free • last known"),("count","Connected / registered")]):
                frame=QFrame(); frame.setObjectName("metric")
                l=QVBoxLayout(frame); l.setContentsMargins(12,10,12,10); l.setSpacing(4)
                a=QLabel(label); a.setObjectName("muted"); a.setWordWrap(True); l.addWidget(a)
                v=QLabel("—"); v.setObjectName("metricValue"); l.addWidget(v)
                self.metrics[key]=v; grid.addWidget(frame,0,i)
            layout.addLayout(grid)
            strip=QHBoxLayout(); t=QLabel("Registered drives"); t.setObjectName("section"); strip.addWidget(t); strip.addStretch()
            self.rename_btn=QPushButton("Rename"); self.rename_btn.clicked.connect(self.rename); strip.addWidget(self.rename_btn)
            self.remove_btn=QPushButton("Remove"); self.remove_btn.clicked.connect(self.remove); strip.addWidget(self.remove_btn)
            self.save_btn=QPushButton("Retry save"); self.save_btn.clicked.connect(self.retry_save); self.save_btn.hide(); strip.addWidget(self.save_btn)
            layout.addLayout(strip)
            self.table=QTableWidget(0,7)
            self.table.setHorizontalHeaderLabels(["Drive / alias","Type","Volumes","Capacity","Available","Status","Last seen"])
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.table.verticalHeader().hide()
            self.table.setAlternatingRowColors(True)
            self.table.setWordWrap(False)
            self.table.setSortingEnabled(True)
            self.table.setShowGrid(False)
            h=self.table.horizontalHeader()
            for col in [1,3,4,5,6]: h.setSectionResizeMode(col,QHeaderView.ResizeMode.ResizeToContents)
            for col in [0,2]: h.setSectionResizeMode(col,QHeaderView.ResizeMode.Stretch)
            self.table.itemSelectionChanged.connect(self.update_buttons)
            self.table.itemDoubleClicked.connect(lambda _:self.rename())
            layout.addWidget(self.table,1)
            self.status=QLabel("Loading inventory…"); self.status.setWordWrap(True); self.status.setObjectName("muted"); layout.addWidget(self.status)
            try:
                self.rows=read_inventory(path)
            except Exception as exc:
                self.valid=False
                self.status.setText(f"Cannot read inventory: {exc}")
                QMessageBox.critical(self,"Inventory unavailable",str(exc))
            self.render()
            if self.valid: QTimer.singleShot(0,self.start_scan)

        def start_scan(self):
            if not self.valid or self.worker is not None: return
            self.refresh.setEnabled(False); self.status.setText("Scanning Windows storage…")
            self.worker=Worker(self)
            self.worker.result.connect(self.scanned)
            self.worker.failed.connect(self.scan_error)
            self.worker.finished.connect(self.scan_finished)
            self.update_buttons()
            self.worker.start()

        def scan_finished(self):
            worker=self.worker; self.worker=None
            if worker: worker.deleteLater()
            self.refresh.setEnabled(self.valid); self.update_buttons()

        def scan_error(self, msg):
            self.status.setText("Scan failed. Showing saved records; connection status and free space may be stale.")
            QMessageBox.warning(self,"Scan failed",msg)

        def scanned(self,data):
            # An empty successful result normally cannot happen on a Windows machine.
            if not data and not demo:
                self.scan_error("No supported physical disks returned. Existing records were not changed.")
                return
            self.rows,warnings=reconcile(self.rows,data)
            self.dirty=True
            saved=self.persist()
            self.render()
            if saved:
                self.status.setText(f"Updated {datetime.now().strftime('%d %b %Y, %H:%M')}  •  {len(warnings)} identification warning(s)" if warnings else
                                    f"Updated {datetime.now().strftime('%d %b %Y, %H:%M')}  •  CSV saved")
            if warnings:
                if saved: self.status.setText(self.status.text()+" — some disks skipped; totals may be incomplete.")
                QMessageBox.warning(self,"Some drives could not be matched","\n".join(warnings)+"\n\nThese disks were not automatically registered. Totals may be incomplete.")

        def persist(self):
            try:
                write_inventory(path,self.rows)
                self.dirty=False; self.save_btn.hide(); return True
            except OSError as exc:
                self.dirty=True; self.save_btn.show()
                self.status.setText("Changes not saved. Close the CSV in Excel, then choose Retry save.")
                QMessageBox.warning(self,"CSV not saved",f"{exc}\n\nYour previous CSV remains intact. Close any spreadsheet using it, then retry.")
                return False

        def retry_save(self):
            if self.persist(): self.status.setText("CSV saved.")

        def selected(self):
            items=self.table.selectedItems()
            if not items: return None
            item=self.table.item(items[0].row(),0)
            if not item: return None
            rid=item.data(Qt.ItemDataRole.UserRole)
            return next((r for r in self.rows if r["id"]==rid),None)

        def update_buttons(self):
            ready=self.valid and self.worker is None and self.selected() is not None
            self.rename_btn.setEnabled(ready); self.remove_btn.setEnabled(ready)
            self.csv_btn.setEnabled(path.exists()); self.refresh.setEnabled(self.valid and self.worker is None)

        def rename(self):
            if self.worker is not None: return
            row=self.selected()
            if not row: return
            name, ok=QInputDialog.getText(self,"Rename drive","Custom alias (leave blank to use model):",text=row["alias"])
            if ok:
                row["alias"]=name.strip(); self.dirty=True; self.persist(); self.render()

        def remove(self):
            if self.worker is not None: return
            row=self.selected()
            if not row: return
            note="\nIf it is connected during a later scan, it will be added again." if row["online"]=="yes" else ""
            ans=QMessageBox.question(self,"Remove record",f"Remove {row['alias'] or row['model']} from the inventory? No disk files will be changed.{note}")
            if ans==QMessageBox.StandardButton.Yes:
                self.rows.remove(row); self.dirty=True; self.persist(); self.render()

        def open_csv(self):
            if path.exists():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

        def render(self):
            s=summarize(self.rows)
            self.total.setText((fmt(s["free"]) + (" +" if s["incomplete"] else "")) if self.rows and any(number(r["free_bytes"]) is not None for r in self.rows) else "—")
            note="Connected plus offline last-known free space. Includes readable data volumes only."
            if s["incomplete"]: note+=f"  •  {s['incomplete']} drive(s) with incomplete measurements."
            self.total_note.setText(note)
            self.bar.setValue(min(1000,round(s["free"]/s["capacity"]*1000)) if s["capacity"] else 0)
            for k in ("capacity","online_free","offline_free"):
                self.metrics[k].setText(fmt(s[k]))
            self.metrics["count"].setText(f"{s['online']} / {s['count']}")
            self.table.setSortingEnabled(False)
            self.table.setRowCount(len(self.rows))
            for i,r in enumerate(self.rows):
                online=r["online"]=="yes"
                typ="NVMe" if r["bus"].casefold()=="nvme" else (r["media"] if r["media"] not in ("","Unspecified") else r["bus"] or "Unknown")
                if r["bus"] and r["bus"].casefold() != typ.casefold(): typ+=f" / {r['bus']}"
                free=fmt(r["free_bytes"])+(" +" if r["measurement"]=="partial" else "")
                last=r["last_seen"][:16].replace("T"," ")
                vals=[r["alias"] or r["model"],typ,r["volumes"] or "—",fmt(r["capacity_bytes"]),free,"Connected" if online else "Offline",last]
                for j,v in enumerate(vals):
                    item=QTableWidgetItem(v)
                    if j in (3,4):
                        item=NumericItem(v,number(r["capacity_bytes"] if j==3 else r["free_bytes"]))
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                    if j==0:
                        item.setData(Qt.ItemDataRole.UserRole,r["id"])
                        item.setToolTip(f"Model: {r['model']}\nSerial: {r['serial'] or 'Not available'}\nUnique ID: {r['unique_id'] or 'Not available'}\nInventory ID: {r['id']}")
                    if j==2: item.setToolTip(r["volumes"])
                    if j==5: item.setForeground(QColor("#147d63" if online else "#64748b"))
                    if j==4: item.setToolTip("Last recorded value" if not online else "Current scan; + means some volumes could not be measured")
                    self.table.setItem(i,j,item)
            self.table.setSortingEnabled(True)
            self.update_buttons()

        def closeEvent(self,event):
            if self.worker is not None:
                QMessageBox.information(self,"Scan in progress","Please wait for the current scan to finish.")
                event.ignore(); return
            if self.dirty:
                answer=QMessageBox.question(self,"Unsaved changes","Changes are not saved. Close anyway?",
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
                if answer!=QMessageBox.StandardButton.Yes: event.ignore(); return
            event.accept()

    class NumericItem(QTableWidgetItem):
        def __init__(self,label,value):
            super().__init__(label); self.value=-1 if value is None else value
        def __lt__(self,other):
            return self.value < other.value if isinstance(other,NumericItem) else super().__lt__(other)

    app=QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet("""
        QWidget { font-family: 'Segoe UI', sans-serif; font-size: 13px; color: #203043; background: #f3f5f8; }
        QLabel { background: transparent; }
        #heading { font-size: 25px; font-weight: 700; }
        #muted { color: #64748b; }
        #section { font-size: 16px; font-weight: 600; }
        #hero { background: #e3f2ed; border: 1px solid #c5e6db; border-radius: 12px; }
        #hero QLabel { color: #185a49; }
        #big { font-size: 42px; font-weight: 700; color: #12634e; }
        #metric { background: white; border: 1px solid #dae1e8; border-radius: 9px; }
        #metricValue { font-size: 22px; font-weight: 700; color: #23354a; }
        QPushButton { background: white; border: 1px solid #ccd5df; padding: 8px 14px; border-radius: 6px; font-weight: 600; }
        QPushButton:hover { background: #e8eff7; }
        QPushButton:disabled { color: #9ba8b4; }
        #primary { background: #176b58; color: white; border: 1px solid #176b58; }
        #primary:hover { background: #125744; }
        #primary:disabled { background: #80a79d; }
        QTableWidget { background: white; alternate-background-color: #f8fafc; border: 1px solid #dae1e8; border-radius: 7px; selection-background-color: #d8ece5; selection-color: #1e3b32; }
        QTableWidget::item { padding: 7px 5px; }
        QHeaderView::section { background: #e9eef4; color: #516174; padding: 9px 5px; border: none; font-weight: 600; }
        QProgressBar { background: #c9dfd7; border: none; border-radius: 5px; }
        QProgressBar::chunk { background: #23896e; border-radius: 5px; }
        QLineEdit { background: white; border: 1px solid #a4b3c3; padding: 5px; }
    """)
    window=Window(); window.show()
    return app.exec()

def main():
    p=argparse.ArgumentParser(description="Persistent Windows storage inventory")
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--demo",action="store_true",help="Use sample drives and a separate demo CSV.")
    p.add_argument("--csv",type=Path,help="Custom inventory path")
    args=p.parse_args()
    if args.self_test: return self_test()
    path=(args.csv or Path(__file__).resolve().with_name("demo_drives.csv" if args.demo else "drives.csv")).resolve()
    return run_gui(path,args.demo)

if __name__=="__main__":
    sys.exit(main())
