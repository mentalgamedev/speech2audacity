# speech2audacity

Convert Adventure Creator HTML script sheets into Audacity region labels, optionally fitting the labels to silence boundaries in a single WAV recording. No cloud services, speech recognition or third-party Python packages.

## Quick start (Windows)

Install Python 3.12 or newer from python.org (with Tcl/Tk). Download or clone this repository. Open a terminal in its folder and run:

    py speech2audacity.py

Choose the AC HTML script and a WAV containing the recorded lines in the exact script order. Mixed characters are supported. Select **Generate labels**, then save the TXT file. Without a WAV, the tool creates placeholder regions. **Estimate only** distributes labels by estimated line lengths when a WAV is selected.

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

The algorithm measures RMS in 20 ms frames, detects candidate silent gaps, and chooses an ordered segmentation using expected line lengths and silence duration. It does not recognize words. The WAV must contain one take per line in script order (or filtered character order), without overlapping speech. Missing/repeated takes can misassign all subsequent labels even if the count is right. Always listen and verify. The tool refuses to guess when there are too few candidate gaps. Try shorter minimum silence, a higher threshold (e.g. -30), or estimated labels. A lower threshold helps retain quiet speech. Long pauses between lines improve results.

Use integer PCM WAV (16 or 24 bit recommended; Python 3.12+ supports extensible PCM). Float WAV is not supported. The tool never edits the recording or exports audio itself. It preserves filename spaces and script order and rejects duplicate names.

## Development

    py -m unittest -v

Synthetic fixtures are generated in temporary directories. Do not commit proprietary dialogue, voice recordings or output labels. Keep them outside the repository or inside the ignored private/ directory.

MIT license.
