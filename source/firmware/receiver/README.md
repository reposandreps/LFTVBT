# Desktop collector and export tools

Experimental Python collector, offline export tools and tests. No public desktop installer is available yet. Use the Android or iPhone app for normal collection.

## Run from source

Use Python 3.10+ with Tkinter available. From this directory:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python capture_gui_v4.py
```

On Windows, activate the environment with `.venv\Scripts\activate` instead. Desktop Bluetooth behavior on platforms other than the tested Mac is not qualified. The app creates its local capture workspace only as needed.

To verify a capture ZIP without BLE or the GUI:

```sh
python export_bundle_v1.py verify /path/to/capture.zip
```

`build_desktop.py` and `requirements-build.txt` support experimental local packaging on the target OS; the packaged runtime has not completed public redistribution review. The desktop Python files match the source present at iOS build 3; firmware C++ unit tests match firmware 0.1.0. No captures, signing materials or machine-specific QA launcher are included. A clean public-tree test run is still outstanding.

Original code: [PolyForm Noncommercial 1.0.0](../../../LICENSE). Required Notice: Copyright 2026 Luke Selway (LFTVBT). Dependencies retain their own licences.
