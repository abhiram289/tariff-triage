# Incident Log: Real Failures Encountered During Development
**Requirement:** D8 (Incident log with genuine entries recording real failures during development)  
**System:** Electricity Tariff Dispute Triage Service (PESU Mini Project 11)

---

## Incident INC-001: Host Drive `C:\` Low Disk Space Exhaustion During Dependency Caching

* **Incident ID:** INC-001
* **Date & Time:** 2026-10-26 20:30 IST
* **Severity:** High (Risk of OS drive crash / full disk write block)
* **Author:** Engineering Team

### 1. Symptom & Impact
During initial package installation of `torch` and embedding dependencies into the virtual environment, the host operating system drive `C:\` dropped to under 1.5 GB of free space. A Windows low-disk warning popped up, threatening to corrupt workspace operations.

### 2. Root Cause Analysis
The Python package manager (`pip`) and HuggingFace cache by default write all wheel downloads, unpacked archives, and model checkpoints to `%USERPROFILE%\AppData\Local\pip\cache` and `~/.cache/huggingface` located on drive `C:\`. The secondary high-capacity drive `E:\` (which had 180 GB free) was left unused by default tools.

### 3. Immediate Mitigation
1. Terminated the active `pip` process before drive `C:\` reached 0 bytes.
2. Executed `pip cache purge` to immediately reclaim ~1.2 GB of temporary cached wheels from `C:\`.
3. Set global environment variables in PowerShell:
   ```powershell
   $env:PIP_CACHE_DIR = "E:\cache\pip"
   $env:TEMP = "E:\cache\temp"
   $env:TMP = "E:\cache\temp"
   ```
4. Re-ran package installations strictly directing caches to `E:\cache\pip`.

### 4. Permanent Architectural Rule
Added explicit instructions in the workspace guidelines and Docker build configurations to redirect all temporary files, model weights, and build artifacts to `E:\cache\`. Zero packages are downloaded to `C:\`.

---

## Incident INC-002: Windows CP1252 Charmap Encoding Crash on Corpus PDF Extraction

* **Incident ID:** INC-002
* **Date & Time:** 2026-10-26 21:15 IST
* **Severity:** Medium (Corpus extraction pipeline failure)
* **Author:** Engineering Team

### 1. Symptom & Impact
While extracting the 567-page KERC Tariff Order 2025 using `pypdf`, the extraction script abruptly crashed with:
```
UnicodeEncodeError: 'charmap' codec can't encode character '\uf0b7' in position 142: character maps to <undefined>
```
No extracted text chunks were produced, blocking vector index generation.

### 2. Root Cause Analysis
Indian state regulatory gazettes frequently utilize custom bullet glyphs (`\uf0b7`, `\u2022`) and devanagari numerals. On Windows, standard output defaults to legacy `CP1252` (charmap) encoding unless explicitly configured for UTF-8.

### 3. Immediate Mitigation & Fix
Reconfigured standard output in Python extraction scripts:
```python
import sys
sys.stdout.reconfigure(encoding='utf-8')
```
Added `encoding="utf-8"` with `errors="replace"` across all corpus file readers. Extraction succeeded across all 567 pages of the Tariff Order and 140 pages of the Conditions of Supply.
