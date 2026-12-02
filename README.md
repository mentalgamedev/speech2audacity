# speech2audacity

Convert Adventure Creator HTML script sheets into Audacity region labels, optionally fitting the labels to silence boundaries in a single WAV recording. No cloud services, speech recognition or third-party Python packages.

## Quick start (Windows)

Install Python 3.12 or newer from python.org (with Tcl/Tk). Download or clone this repository. Open a terminal in its folder and run:

    py speech2audacity.py

Choose the AC HTML script and a WAV containing the recorded lines in the exact script order. Mixed characters are supported. Select **Analyze** in Automatic mode. Review the regions in the table, click the RMS envelope to select a region, and on Windows use **Play selected** to listen. Use **Flagged only** to filter heuristic warnings. Use **Edit region** (F2) to adjust start/end seconds without overlapping neighboring regions; **Reset edits** restores the original analysis. Double-click or press Enter to preview a selected line on Windows. Preview uses 16-bit PCM for compatibility, but audio export preserves the original PCM samples. Choose **Export WAVs** to export every region directly to an existing output folder, or **Export labels** to save the TXT file for Audacity. The WAV exporter preflights all names and refuses to overwrite existing files. It exports all rows, including flagged/filtered rows, with confirmation. Without a WAV, the tool creates placeholder regions. Estimate only distributes labels by estimated line lengths when a WAV is selected.

In Audacity, open the WAV, then **File > Import > Labels** and select the TXT. Verify the spoken content and adjust label boundaries. Use **Export Audio > Multiple Files > Labels > Using Label/Track Name** to generate WAV files with the exact AC filenames.

On macOS/Linux use python3 instead of py; Linux may require python3-tk. GUI has not been tested on all platforms.

## CLI

    py speech2audacity.py "script.html" --audio "recording.wav"
    py speech2audacity.py "script.html" --audio "recording.wav" --threshold -30 --min-gap 0.2
    py speech2audacity.py "script.html" --duration 118
    py speech2audacity.py "script.html" --character "Speaker A" --audio "speaker-a.wav"
    py speech2audacity.py --help

The default output is script_labels.txt beside the script. Existing files are protected in the CLI unless --overwrite is specified. The GUI uses a save dialog with overwrite confirmation.

## Alignment and limitations

Automatic mode (the GUI and CLI default) estimates thresholds from the recording, evaluates up to eight distinct threshold/gap configurations, and ranks ordered segmentations using expected line lengths, missed audible frames and boundary quietness. Manual mode remains available (CLI: provide --threshold or --min-gap). The review interface shows duration anomalies, alternative boundaries and other heuristic flags. These flags are NOT calibrated confidence or verification of spoken words. No flags does not mean a match is correct. The envelope is an RMS overview, not an editable waveform. In-app audio preview is currently Windows-only; use Audacity to listen on other platforms. It does not recognize words. The WAV must contain one take per line in script order (or filtered character order), without overlapping speech. Missing/repeated takes can misassign all subsequent labels even if the count is right. Always listen and verify. The tool refuses to guess when there are too few candidate gaps. Try shorter minimum silence, a higher threshold (e.g. -30), or estimated labels. A lower threshold helps retain quiet speech. Long pauses between lines improve results.

Use integer PCM WAV (16 or 24 bit recommended; Python 3.12+ supports extensible PCM). Float WAV is not supported. The tool never edits the recording. Direct WAV export preserves sample rate, channel count and integer PCM bit depth; it does not normalize, downmix, resample, or copy ancillary WAV metadata. Use a separate output folder and verify the speech content before importing the files into your game. It preserves filename spaces and script order and rejects duplicate names.

## Development

    py -m unittest -v

Synthetic fixtures are generated in temporary directories. Do not commit proprietary dialogue, voice recordings or output labels. Keep them outside the repository or inside the ignored private/ directory.

MIT license.
