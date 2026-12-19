STORAGE INVENTORY 1.0
=====================
Windows 10/11 | Python 3.10 or newer | PySide6

QUICK START
1. Extract this ZIP to a normal writable folder, e.g. Documents\Storage Inventory.
2. Double-click Start Storage Inventory.bat.
   The first launch creates a local Python virtual environment and installs
   PySide6 from PyPI. Internet is required for that first setup only.
3. Subsequent launches reuse the environment and automatically scan.
   Close the app to stop it completely. There is no background service.

If you already have PySide6 installed, you can instead open a terminal
in this folder and run:
    python storage_inventory.py

<img width="1114" height="717" alt="storage1" src="https://github.com/user-attachments/assets/fcd89631-0774-444a-8f72-c03ae4057aff" />

The app creates drives.csv beside the script. Open it with the Open CSV
button, or any spreadsheet app. Preserve the headers, ID columns, and
byte-count fields. Close Excel before rescanning or saving modifications.
Back up drives.csv when moving the app or reinstalling Windows.
No data leaves your PC during scanning.

<img width="264" height="242" alt="storage2" src="https://github.com/user-attachments/assets/9d1b8974-0341-4faa-8325-b9069f8e0a57" />

WHAT THE NUMBERS MEAN
- Physical capacity: raw capacity of every registered physical disk.
- Total available: sum of currently measured free space on connected disks
  plus last-known measured free space on offline disks.
- Connected free: free space reported in the latest scan for connected disks.
- Offline free: last-known measurements, not a live value.
- A plus sign after a value means one or more partitions/drives could not
  be measured; it is a known subtotal, not a complete total.
- Sizes are decimal (1 TB = 1,000 GB).
- Available means filesystem free space, not unallocated physical disk
  space. Reserved, recovery, hidden and EFI partitions are excluded.

USING THE APP
- Refresh: scan again without closing.
- Rename: select a drive and give it a custom alias.
- Remove: delete an inventory record (not the contents of the disk).
  A connected drive will be re-registered in a subsequent scan.
- Hover over the drive name to see its model, serial, Windows unique ID,
  and internal inventory ID. Hover over volume names for the full list.
- Sort any column using its header.
- If CSV saving fails, close spreadsheet apps and choose Retry save.

LIMITATIONS
The app uses Windows Get-Disk, Get-Partition and Get-Volume. It handles
ordinary HDD, SATA SSD, NVMe and USB drives exposed as physical disks by
Windows. It intentionally excludes Storage Spaces and file-backed/virtual
disks, and is not intended for dynamic/spanned disks, complex RAID or
network shares. Hardware RAID may be exposed as one logical disk.
USB adapters can hide or change drive IDs: conflicting or ambiguous IDs
are flagged rather than silently merged. Moving a disk between adapters
can require manual review/removal of duplicate entries.
Encrypted, inaccessible or unsupported partitions may have unknown free
space. Offline values become stale if the disks are changed elsewhere.
A scan failure leaves the existing CSV intact.

TESTING
    python storage_inventory.py --self-test
Runs standard-library automated tests without PySide6 or Windows.

    python storage_inventory.py --demo
Opens a sample-data interface and writes to demo_drives.csv instead of
your real inventory. Requires PySide6.
