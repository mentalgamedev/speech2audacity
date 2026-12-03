# speech2audacity

**1.0 release candidate** · [User guide](USER_GUIDE.md)

A local voice-over production tool: align Adventure Creator HTML script sheets to recorded speech, review/edit regions, and export individual WAV files or Audacity labels. No cloud services or mandatory third-party Python packages. Optional local speech recognition is available.

## Quick start (Windows)

Install Python 3.12 or newer from python.org (with Tcl/Tk). Download or clone this repository. Open a terminal in its folder and run:

    py speech2audacity.py

Choose the AC HTML script and a WAV containing the recorded lines in the exact script order. Mixed characters are supported. Select **Analyze** in Automatic mode. Review the regions in the table, click the RMS envelope to select a region, and on Windows use **Play selected** to listen. Use **Flagged only** to filter heuristic warnings. Use **Edit region** (F2) to adjust start/end seconds without overlapping neighboring regions; **Reset edits** restores the original analysis. Double-click or press Space to preview a selected line on Windows. Enter approves and advances. Preview uses 16-bit PCM for compatibility, but audio export preserves the original PCM samples. Choose **Export WAVs** to export eligible regions directly to an existing output folder, or **Export labels** to save the TXT file for Audacity. The WAV exporter preflights all names and defaults to refusing existing files; skip and explicitly confirmed replace modes are available. The GUI exports approved rows only by default, regardless of the visible table filter. Without a WAV, the tool creates placeholder regions. Estimate only distributes labels by estimated line lengths when a WAV is selected.

In Audacity, open the WAV, then **File > Import > Labels** and select the TXT. Verify the spoken content and adjust label boundaries. Use **Export Audio > Multiple Files > Labels > Using Label/Track Name** to generate WAV files with the exact AC filenames.

On macOS/Linux use python3 instead of py; Linux may require python3-tk. GUI has not been tested on all platforms.

## Timeline and rapid review

- Click a region to select it; use **Focus selected** to zoom to it.
- Drag its yellow start/end handles, or use F2 to enter exact times. Neighboring regions cannot be crossed.
- Zoom with the mouse wheel or Zoom buttons; pan with the horizontal scrollbar; Fit all resets the view.
- On Windows, **Play onward** plays successive visible rows (the flagged-only filter is respected); Stop cancels the sequence. Double-click or Space previews one region.
- Input paths, alignment settings and the last output directory are remembered locally on normal exit (Windows: %APPDATA%/speech2audacity/settings.json). Save a .s2a project to retain manual edits, assignments and review states across sessions.

## Assignment correction and projects

The table is in recording order, not necessarily script order. Select a row and use **Swap assignment** to exchange script identities with any other slot without moving the audio boundaries. **Suggested swap** proposes an adjacent exchange when relative durations strongly support it; listen to both lines before accepting. A suggestion is not speech recognition. Swapping resets both review states.

Use **Approve & next** (Enter) to approve a line and play the next visible row on Windows. **Review status** sets Unreviewed, Approved, Needs review or Missing. S flags a line; Space previews it. Missing retains the slot but excludes it from both exports; it does not detect or remove extra takes. The **Export approved only** checkbox applies to both GUI export formats and turns on whenever you analyze a recording or open a project. Before writing any files, the GUI shows how many lines will export, how many still need approval, and how many are marked missing. Turn the checkbox off only if you intend to export unapproved lines, for example to review estimated labels in Audacity; missing lines are always excluded. Ctrl+Z and Ctrl+Shift+Z undo/redo when the table has focus. Boundary drags count as one undo step. Reset edits restores the original analysis including assignments and review states.

**Save project** (Ctrl+S) writes a .s2a JSON file referencing the original HTML and WAV by absolute path, with SHA-256 source fingerprints, regions, assignments, review states, and export directory. **Open project** restores the saved state without repeating alignment. The source files must remain available and unchanged. Relative paths support moving projects together with their sources; File > Open with relocated sources accepts only hash-identical replacements. Explicit saves retain one .s2a.bak previous version, and unsaved review changes are periodically written to a single local recovery file (File > Open last recovery). Undo history is session-only. Input-field edits do not change the active project until Analyze succeeds; exports use the active project sources. Do not commit .s2a files containing private paths.

## Audio controls and export

The timeline now displays a signed PCM peak envelope. Playback shows an approximate timer-based playhead on Windows; **Loop selected** repeats the current region until Stop. Space toggles playback when the table has focus. Enable **Snap to silence** to snap dragged boundaries to a quiet RMS frame within 150 ms (hold Shift to bypass). The neighbor constraints still apply. The snap threshold is -45 dBFS.

WAV export offers optional averaging of channels to mono, 16/24/32-bit PCM (0 preserves source depth), and short linear fade-in/out (milliseconds per edge, limited to half the clip). Sample rate is always preserved. Bit-depth reduction uses rounding without dither. Export defaults to refusing existing files; Skip leaves existing matches untouched and Replace requires confirmation. Replacement is atomic per file, not transactional for the entire batch; completed replacements are not backed up or rolled back if a later replacement fails. Export options other than overwrite policy are remembered locally. Audacity label export remains unchanged.

## Production manager (v0.8)

Open **Tools > Production manager**. Select a complete Adventure Creator HTML script sheet and the Unity speech directory for the relevant language. Scan to see per-character and overall file coverage. The manager never modifies audio.

- **Present**: exactly one matching, readable, nonempty PCM WAV with the expected filename stem and at the selected folder's top level. This does not certify playback, dialogue content, or human approval.
- **Missing**: no recognized audio extension matches the expected stem.
- **Check**: a single candidate has a case mismatch, nested path, unreadable/empty/truncated WAV, or a non-WAV format requiring verification.
- **Duplicate**: multiple candidates share an expected stem. Resolve manually.
- **Orphan**: an audio file not represented in the supplied script; this is not evidence that deletion is safe, especially with partial scripts.

Subfolder scanning is optional and nested matches are deliberately flagged because the script parser currently retains the audio filename, not the full runtime resource path. Unity .meta files are ignored. Scan again after new recordings are exported. WAV checks examine the header and final frame, not spoken content. Other supported audio extensions are recognized but not validated.

Filter by character, status or search text. Export a full CSV inventory and orphan list. **Create recording batches** generates HTML sheets containing only Missing dialogue for the selected character/search, optionally separated by character, with 1–400 lines per sheet (100 by default). These sheets preserve exact IDs, filename stems and source order within each batch and can be opened directly in the existing alignment editor. Existing batch/report files are never overwritten. Check/Duplicate rows are excluded from missing-only batches. Keep generated sheets and reports outside the public repository. Multiple sessions can be represented by individual batch HTML and .s2a projects; the dashboard is regenerated from disk rather than maintaining a second approval database.

## Optional local speech verification (v0.9)

The source application can optionally use faster-whisper to transcribe individual audio slots and compare recognized text against the expected script. The default installation and all existing features still work without it. No audio or script text is sent to a service, and expected dialogue is not supplied as a recognition prompt.

One-time setup (PowerShell, internet needed only for installation/model download):

    py -m pip install -r requirements-recognition.txt
    py -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-small.en', local_dir='models/small.en')"

Then launch the source application, analyze a recording, and open **Tools > Local speech verification**. Choose the downloaded local model folder (containing model.bin, config.json and tokenizer.json), CPU and language en. CPU int8 is the portable default; CUDA float16 is optional and requires compatible NVIDIA libraries. For multilingual speech, choose a multilingual faster-whisper model instead. The backend accepts only local model directories and uses local_files_only=True. The standalone executable is not currently packaged with the optional recognition dependencies.

Verify all unapproved regions, all non-missing regions, or the selected region and nearby slots. The dialog shows the expected text, recognized text, heuristic similarity (not a calibrated probability), and possible reciprocal swaps within eight slots. Ambiguous, duplicate or one-sided matches do not trigger swap suggestions. Approved and missing slots are never swap candidates. A suggested swap requires explicit confirmation, resets both approvals and remains undoable in the main editor. You can mark findings as Needs review. No recording is automatically approved, renamed or exported.

Recognition is per-region and may be slow. Cancellation is cooperative between clips; model loading and individual transcriptions must finish first. Transcripts are saved in .s2a projects, tied to the exact audio slot bounds. Changed boundaries invalidate stale evidence; reopened evidence is read-only until a fresh verification run. Names, invented terms, nonverbal sounds, accents and short utterances may be misrecognized. Listen to the original recording before approving any line. Neither the core alignment nor ASR detects arbitrary missing/extra takes reliably yet.

Backend documentation: https://github.com/SYSTRAN/faster-whisper

## Standalone Windows build

The Windows build workflow runs on main pushes and version tags, or manually from GitHub Actions. It runs tests, freezes the application, smoke-tests Tk and imports, and uploads an executable with documentation and SHA-256 checksum. Download the resulting artifact and extract it, then launch speech2audacity.exe. Python is not needed on the target machine. The executable is unsigned; Windows may show a SmartScreen warning. The source launcher remains available.

## CLI

    py speech2audacity.py "script.html" --audio "recording.wav"
    py speech2audacity.py "script.html" --audio "recording.wav" --threshold -30 --min-gap 0.2
    py speech2audacity.py "script.html" --duration 118
    py speech2audacity.py "script.html" --character "Speaker A" --audio "speaker-a.wav"
    py speech2audacity.py --help

The default output is script_labels.txt beside the script. Existing files are protected in the CLI unless --overwrite is specified. The GUI uses a save dialog with overwrite confirmation.

## Alignment and limitations

Automatic mode (the GUI and CLI default) estimates thresholds from the recording, evaluates up to eight distinct threshold/gap configurations, and ranks ordered segmentations using expected line lengths, missed audible frames and boundary quietness. Manual mode remains available (CLI: provide --threshold or --min-gap). The review interface shows duration anomalies, alternative boundaries and other heuristic flags. These flags are NOT calibrated confidence or verification of spoken words. No flags does not mean a match is correct. The editable region timeline displays signed minimum/maximum PCM peaks from short cached sample blocks (combined channels); it is not a sample-accurate editor. In-app audio preview is currently Windows-only; use Audacity to listen on other platforms. The deterministic alignment itself does not recognize words; the optional local speech verifier is separate. The WAV must contain one take per line in script order (or filtered character order), without overlapping speech. Missing/repeated takes can misassign all subsequent labels even if the count is right. Always listen and verify. The tool refuses to guess when there are too few candidate gaps. Try shorter minimum silence, a higher threshold (e.g. -30), or estimated labels. A lower threshold helps retain quiet speech. Long pauses between lines improve results.

Use integer PCM WAV (16 or 24 bit recommended; Python 3.12+ supports extensible PCM). Float WAV is not supported. The tool never edits the recording. Direct WAV export defaults to preserving sample rate, channel count and integer PCM bit depth. Optional mono conversion, bit-depth conversion and fades are described below. It does not normalize, resample, or copy ancillary WAV metadata. Use a separate output folder and verify the speech content before importing the files into your game. It preserves filename spaces and script order and rejects duplicate names.

## Development

    py -m unittest -v

Synthetic fixtures are generated in temporary directories. Do not commit proprietary dialogue, voice recordings or output labels. Keep them outside the repository or inside the ignored private/ directory.

MIT license.
