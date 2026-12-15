# TracePort · Serial monitor and CSV logger

View up to four numeric channels from a serial port, replay a recording, or explore the built-in demo. Freeze the display while recording continues. All screenshots use synthetic signals.

![TracePort synthetic temperature, humidity and supply voltage](docs/preview.png)

## Run on Windows

Tested with Python 3.13 on Windows 11. From the project directory in PowerShell, run

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py --demo
```

Omit `--demo` for an empty session. The desktop app works locally without an account.

## Choose a source

| Mode | How to try it |
| --- | --- |
| Demo signal | Click **Start demo** for three generated signals at a nominal 10 Hz. |
| Replay file | Choose **Open file** and select [bench.txt](examples/bench.txt). This 101-line fixture contains 98 valid samples and three intentional errors. Choose a 10-second window and click **Rejected** to inspect the errors. |
| Serial port | Select a port or type its name, set the baud rate and choose **Connect**. The app reads 8N1 text with LF or CRLF endings. Stop and reconnect manually after disconnecting a device. |

![Replay of a synthetic log with three rejected records](docs/replay.png)

## Message format

Send one ASCII record per line. Choose one of these formats for a session.

```text
Temp_C=22.79,Humidity_pct=43.29,Supply_V=3.364
```

```text
22.79,43.29,3.364
```

A single numeric value also works. The first accepted record sets the channel names. Named values can change order. Use unique labels starting with a letter followed by letters, digits or underscores, up to 22 characters. Positional values appear as CH1 through CH4. Use a decimal point and no unit suffixes on numbers.

## Capture and review

- **Record CSV** streams subsequent valid samples to a new file until you end recording or stop. **Export snapshot** saves the latest 50,000 accepted samples at most. Existing files are protected. Use full recording for longer sessions.
- **Freeze view** holds the plot and current values while acquisition and counters continue. Min/max refer to the selected display window. Scales are independent. Long traces are subsampled for display. Use exported data to inspect individual readings.
- **Received** includes rejected lines. The last eight rejection reasons are available. Invalid numbers, changed channels, duplicate labels and malformed frames are excluded from the numeric CSV. A partial serial line at stop counts as rejected.
- CSV columns include UTC acquisition time, elapsed seconds and one numeric column per channel. Live timestamps reflect host polling, so lines in the same read may share a time. Demo and playback use a 100 ms step. Replay accepts raw sensor lines without headers. Exported CSV includes timestamps and is intended for analysis.
- After a session, save the snapshot before starting a new source or closing the window. The unrecorded memory buffer is temporary.

## Validation and limits

The tests exercise fragmented serial messages using pySerial software loopback, file replay, bad input, recording and the desktop controls. No physical serial hardware was used in this validation. The app issues no device commands. Opening a serial port may change its control lines depending on the adapter.

Designed for modest-rate text streams with messages up to 1,024 bytes including an optional carriage return. Do not rely on the UI for lossless high-speed acquisition, hard real-time timing or binary protocols. Oversized serial frames are discarded up to the next newline. Oversized replay lines may stop playback.

## Verify and build

```powershell
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe -m PyInstaller --onefile --windowed --name TracePort --add-data "examples:examples" app.py
$env:QT_QPA_PLATFORM = "offscreen"
$p = Start-Process ".\dist\TracePort.exe" -ArgumentList "--self-test" -WindowStyle Hidden -PassThru -Wait
$p.ExitCode
Remove-Item Env:QT_QPA_PLATFORM
```

Exit code 0 means the packaged demo check passed. Build locally from source. This repository contains no prebuilt executable.
