# Speech4Games

**From recorded dialogue to game-ready audio.**

**Align · Verify · Edit · Export**

Speech4Games is a free, open-source, local voice-over production tool for game developers and recording teams. It turns a continuous recording session into individually named, reviewable dialogue assets and helps organize a project's entire voice-over workload.

Adventure Creator for Unity is the currently supported script-sheet format. Audacity is optional, not required. The core workflow requires no cloud services, paid APIs, or mandatory third-party Python packages; local speech recognition is an optional extension.

## Four stages, one workflow

| Stage | What Speech4Games does |
| --- | --- |
| **1. Align** | Match recorded speech to the expected script using silence detection, adaptive audio analysis and dialogue-length heuristics. |
| **2. Verify** | Listen to clips, inspect warnings, compare recognized speech with dialogue using optional local Whisper, and approve individual recordings. |
| **3. Edit** | Adjust region boundaries, snap to silence, correct assignments, loop playback, and undo/redo review changes without modifying the source recording. |
| **4. Export** | Produce correctly named WAV assets or Audacity labels, with optional audio conversion and safe existing-file handling. |

The production manager supports all four stages: scan a game's speech directory, see per-character coverage, find missing or ambiguous files, generate recording batches, and export a CSV inventory. Save and reopen session projects, preserve previous versions and recover unsaved edits.

## Quick start (Windows)

### Standalone application

Open the repository's [Actions](../../actions) page, choose a successful **Windows executable** workflow run, and download the **Speech4Games-windows** artifact. Extract it and launch `Speech4Games.exe`. No Python installation is needed for the core executable. GitHub may require sign-in to download artifacts. Optional Whisper recognition currently requires the source installation below.

### Run from source

Install Python 3.12 or newer from python.org (with Tcl/Tk). Download or clone this repository, then double-click `run_windows.bat` or run:

    py speech4games.py

### Your first recording session

1. Export an Adventure Creator HTML script sheet. Record one take per line in script order, with clear pauses, and bounce the session as one integer PCM WAV. Mixed characters are supported.
2. Select the HTML and WAV in Speech4Games. Choose **Analyze** in Automatic mode. Click any detected region in the waveform or table to review it.
3. Listen to the clips, inspect flagged lines, adjust boundaries or swap assignments as needed. Space previews/stops playback; Enter approves and advances. Save the session as a project with Ctrl+S.
4. Choose **Export WAVs** to create individual game-ready assets, or **Export labels** for further editing in Audacity. The GUI defaults to exporting approved lines only, and refuses to overwrite existing files unless you explicitly change that policy.

Without a WAV, the tool creates placeholder regions. Estimate mode is not actual speech detection. In Audacity, open the WAV and use **File > Import > Labels** to load the generated TXT. After verifying the content, use **Export Audio > Multiple Files > Labels > Using Label/Track Name**.

For detailed instructions see the [user guide](USER_GUIDE.md). On macOS/Linux use python3 instead of py; Linux may require python3-tk. In-app playback is currently Windows-only.

## Timeline and rapid review

- Click a region to select it; use **Focus selected** to zoom to it.
- Drag its yellow start/end handles, or use F2 to enter exact times. Neighboring regions cannot be crossed.
- Zoom with the mouse wheel or Zoom buttons; pan with the horizontal scrollbar; Fit all resets the view.
- On Windows, **Play onward** plays successive visible rows (the flagged-only filter is respected); Stop cancels the sequence. Double-click or Space previews one region.
- Input paths, alignment settings and the last output directory are remembered locally on normal exit (Windows: %APPDATA%/speech2audacity/settings.json). Save a .s2a project to retain manual edits, assignments and review states across sessions. The legacy settings directory name is retained for compatibility.

## Assignment correction and projects

The table is in recording order, not necessarily script order. Select a row and use **Swap assignment** to exchange script identities with any other slot without moving the audio boundaries. **Suggested swap** proposes an adjacent exchange when relative durations strongly support it; listen to both lines before accepting. A suggestion is not speech recognition. Swapping resets both review states.

Use **Approve & next** (Enter) to approve a line and play the next visible row on Windows. **Review status** sets Unreviewed, Approved, Needs review or Missing. S flags a line; Space previews it. Missing retains the slot but excludes it from both exports; it does not detect or remove extra takes. The **Export approved only** checkbox applies to both GUI export formats and turns on whenever you analyze a recording or open a project. Before writing any files, the GUI shows how many lines will export, how many still need approval, and how many are marked missing. Turn the checkbox off only if you intend to export unapproved lines, for example to review estimated labels in Audacity; missing lines are always excluded. Ctrl+Z and Ctrl+Shift+Z undo/redo when the table has focus. Boundary drags count as one undo step. Reset edits restores the original analysis including assignments and review states.

**Save project** (Ctrl+S) writes a .s2a JSON file referencing the original HTML and WAV by absolute path, with SHA-256 source fingerprints, regions, assignments, review states, and export directory. **Open project** restores the saved state without repeating alignment. The source files must remain available and unchanged. Relative paths support moving projects together with their sources; File > Open with relocated sources accepts only hash-identical replacements. Explicit saves retain one .s2a.bak previous version, and unsaved review changes are periodically written to a single local recovery file (File > Open last recovery). Undo history is session-only. Input-field edits do not change the active project until Analyze succeeds; exports use the active project sources. Do not commit .s2a files containing private paths.

## Audio controls and export

The timeline displays a signed PCM peak envelope. Playback shows an approximate timer-based playhead on Windows; **Loop selected** repeats the current region until Stop. Space toggles playback when the table has focus. Enable **Snap to silence** to snap dragged boundaries to a quiet RMS frame within 150 ms (hold Shift to bypass). The neighbor constraints still apply. The snap threshold is -45 dBFS.

WAV export offers optional averaging of channels to mono, 16/24/32-bit PCM (0 preserves source depth), and short linear fade-in/out (milliseconds per edge, limited to half the clip). Sample rate is always preserved. Bit-depth reduction uses rounding without dither. Export defaults to refusing existing files; Skip leaves existing matches untouched and Replace requires confirmation. Replacement is atomic per file, not transactional for the entire batch; completed replacements are not backed up or rolled back if a later replacement fails. Export options other than overwrite policy are remembered locally. Audacity label export remains unchanged.

## Production manager

Open **Tools > Production manager**. Select a complete Adventure Creator HTML script sheet and the Unity speech directory for the relevant language. Scan to see per-character and overall file coverage. The manager never modifies audio.

- **Present**: exactly one matching, readable, nonempty PCM WAV with the expected filename stem and at the selected folder's top level. This does not certify playback, dialogue content, or human approval.
- **Missing**: no recognized audio extension matches the expected stem.
- **Check**: a single candidate has a case mismatch, nested path, unreadable/empty/truncated WAV, or a non-WAV format requiring verification.
- **Duplicate**: multiple candidates share an expected stem. Resolve manually.
- **Orphan**: an audio file not represented in the supplied script; this is not evidence that deletion is safe, especially with partial scripts.

Subfolder scanning is optional and nested matches are deliberately flagged because the script parser currently retains the audio filename, not the full runtime resource path. Unity .meta files are ignored. Scan again after new recordings are exported. WAV checks examine the header and final frame, not spoken content. Other supported audio extensions are recognized but not validated.

Filter by character, status or search text. Export a full CSV inventory and orphan list. **Create recording batches** generates HTML sheets containing only Missing dialogue for the selected character/search, optionally separated by character, with 1–400 lines per sheet (100 by default). These sheets preserve exact IDs, filename stems and source order within each batch and can be opened directly in the existing alignment editor. Existing batch/report files are never overwritten. Check/Duplicate rows are excluded from missing-only batches. Keep generated sheets and reports outside the public repository. Multiple sessions can be represented by individual batch HTML and .s2a projects; the dashboard is regenerated from disk rather than maintaining a second approval database.

## Optional local speech verification

The source application can optionally use faster-whisper to transcribe individual audio slots and compare recognized text against the expected script. The default installation and all existing features still work without it. No audio or script text is sent to a service, and expected dialogue is not supplied as a recognition prompt.

One-time setup (PowerShell, internet needed only for installation/model download):

    py -m pip install -r requirements-recognition.txt
    py -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-small.en', local_dir='models/small.en')"

Then launch the source application, analyze a recording, and open **Tools > Local speech verification**. Choose the downloaded local model folder (containing model.bin, config.json and tokenizer.json), CPU and language en. CPU int8 is the portable default; CUDA float16 is optional and requires compatible NVIDIA libraries. For multilingual speech, choose a multilingual faster-whisper model instead. The backend accepts only local model directories and uses local_files_only=True. The standalone executable is not currently packaged with the optional recognition dependencies.

Verify all unapproved regions, all non-missing regions, or the selected region and nearby slots. The dialog shows the expected text, recognized text, heuristic similarity (not a calibrated probability), and possible reciprocal swaps within eight slots. Ambiguous, duplicate or one-sided matches do not trigger swap suggestions. Approved and missing slots are never swap candidates. A suggested swap requires explicit confirmation, resets both approvals and remains undoable in the main editor. You can mark findings as Needs review. No recording is automatically approved, renamed or exported.

Recognition is per-region and may be slow. Cancellation is cooperative between clips; model loading and individual transcriptions must finish first. Transcripts are saved in .s2a projects, tied to the exact audio slot bounds. Changed boundaries invalidate stale evidence; reopened evidence is read-only until a fresh verification run. Names, invented terms, nonverbal sounds, accents and short utterances may be misrecognized. Listen to the original recording before approving any line. Neither the core alignment nor ASR detects arbitrary missing/extra takes reliably yet.

Backend documentation: https://github.com/SYSTRAN/faster-whisper

## Standalone Windows build

The Windows build workflow runs on main pushes and version tags, or manually from GitHub Actions. It runs tests, freezes the application, smoke-tests Tk and imports, and uploads an executable with documentation and SHA-256 checksum. Download the resulting artifact and extract it, then launch Speech4Games.exe. Python is not needed on the target machine. The executable is unsigned; Windows may show a SmartScreen warning. The source launcher remains available.

## CLI

    py speech4games.py "script.html" --audio "recording.wav"
    py speech4games.py "script.html" --audio "recording.wav" --threshold -30 --min-gap 0.2
    py speech4games.py "script.html" --duration 118
    py speech4games.py "script.html" --character "Speaker A" --audio "speaker-a.wav"
    py speech4games.py --help

The default output is script_labels.txt beside the script. Existing files are protected in the CLI unless --overwrite is specified. The GUI uses a save dialog with overwrite confirmation.

## Alignment and limitations

Automatic mode (the GUI and CLI default) estimates thresholds from the recording, evaluates up to eight distinct threshold/gap configurations, and ranks ordered segmentations using expected line lengths, missed audible frames and boundary quietness. Manual mode remains available (CLI: provide --threshold or --min-gap). The review interface shows duration anomalies, alternative boundaries and other heuristic flags. These flags are NOT calibrated confidence or verification of spoken words. No flags does not mean a match is correct. The editable region timeline displays signed minimum/maximum PCM peaks from short cached sample blocks (combined channels); it is not a sample-accurate editor. In-app audio preview is currently Windows-only; use Audacity to listen on other platforms. The deterministic alignment itself does not recognize words; the optional local speech verifier is separate. The ordered alignment modes expect one take per line in script order (or filtered character order), without overlapping speech. Free takes mode and manual structural editing support imperfect sessions. Missing/repeated takes can misassign all subsequent labels even if the count is right. Always listen and verify. The tool refuses to guess when there are too few candidate gaps. Try shorter minimum silence, a higher threshold (e.g. -30), or estimated labels. A lower threshold helps retain quiet speech. Long pauses between lines improve results.

Use integer PCM WAV (16 or 24 bit recommended; Python 3.12+ supports extensible PCM). Float WAV is not supported. The tool never edits the recording. Direct WAV export defaults to preserving sample rate, channel count and integer PCM bit depth. Optional mono conversion, bit-depth conversion and fades are described in Audio controls and export. It does not normalize, resample, or copy ancillary WAV metadata. Use a separate output folder and verify the speech content before importing the files into your game. It preserves filename spaces and chronological region order, uses the current reviewed assignments, and rejects duplicate names.

## Compatibility with the original project

Speech4Games was originally named speech2audacity. Existing .s2a projects, backups, recovery data, settings and the legacy Python entry point remain compatible. The new recommended entry point is speech4games.py. No project conversion is required.

## Analysis performance (v1.1)

The desktop application computes RMS levels and signed waveform peaks in one PCM decoding pass, reuses silence candidates across gap lengths, and avoids repeated calculations in the alignment search. Reanalysis or reopening with the same audio SHA-256 can reuse the active session's PCM analysis; no persistent cache or extra runtime dependency is needed. The GUI displays measured input/audio and alignment times. The source fingerprint is still computed separately to preserve full-file integrity checks.

Run `py benchmark_analysis.py --lines 37 100 200 400` to compare the frozen v1.0 algorithm with the current pipeline using synthetic 24-bit/48 kHz mono WAVs. The benchmark checks exact alignment and waveform equality; timings depend on hardware and audio. No real dialogue is included.

## Flexible recording sessions (v1.2)

Automatic and Manual still provide the original ordered one-region-per-line proposal. When the recording contains extra takes, skipped lines or interruptions, **Free takes** mode detects audio regions using the displayed threshold, minimum gap and padding without assigning any dialogue. Listen and assign each region using **Edit > Assign dialogue / alternative take** (F3). More than one region may reference a script line; unused audio can remain unassigned.

Use **Edit > Split selected region** (F4), **Merge with next region**, **Add unassigned region** and **Remove selected region** to correct segmentation. Split keeps the first half's assignment and leaves the second unassigned; merging different assigned lines clears the assignment. Merge includes the intervening silence. All structural changes are undoable and never alter the source WAV. Boundary changes and new assignments require reapproval.

Approval selects a preferred take; approving a different take for the same line requires confirmation and demotes the prior approval. Exports never contain duplicate filenames. Unassigned and rejected (Missing) takes are always excluded; unresolved alternative takes are excluded even when approved-only export is disabled. A script line with no active candidate appears missing in **Edit > Script coverage**. This view lists every expected line, even with no audio region. Speech recognition can inspect unassigned audio but does not automatically assign it or select alternative takes.

The project format is now version 2. Version 1 projects open directly; saving writes the new format, which older builds cannot open. Back up your existing projects before upgrading. Recognition evidence is remapped only when exact audio boundaries remain intact.

## Audio quality control (v1.3)

Open **Tools > Audio quality control** after analyzing a WAV or opening a project. This optional, cancellable scan reads the original integer PCM audio once (plus source integrity checks); it does not slow normal alignment. It measures the entire recording and every current region at the same sample boundaries used by WAV export. It does not change the recording, normalize audio, change approvals, or block export.

- Exact full-scale sample counts and sample peak/RMS in dBFS; full-scale samples can indicate clipping, but cannot prove clipping or its absence. Sample peaks are not true peaks.
- Active RMS, percentage of quiet windows, longest internal quiet stretch, and activity at either region edge, using windows of up to 20 ms. Edge activity suggests checking for truncated speech; it is not proof.
- Quiet-window 10th percentile as a **proxy** for background level, not a noise-floor measurement. Insufficient silence may raise it.
- Active RMS differences from the median of the same character's non-rejected assigned takes (at least three qualifying takes); not a loudness or performance assessment.
- Configurable format targets (default 48 kHz, mono, 24-bit; 0 disables a format check) and level/silence thresholds.

Filter to warnings, inspect individual measurements, jump to a region or explicitly mark it Needs review, and export a complete CSV report. Thresholds are remembered locally. Results are session-local and must be rescanned after edits. The report measures the original source regions, not optional export processing, LUFS, intersample peaks, or actual spoken content. No extra dependencies. Keep reports containing private filenames outside public repositories.

## Desktop interface (v1.4)

The default dark theme and optional light theme are shared by the alignment editor, production manager, speech verification and audio quality tools. Theme and advanced-settings visibility are remembered locally. Native OS dialogs may keep their system appearance.

The main editor has distinct input, project, transport, timeline, review and export controls. Advanced alignment settings collapse by default; Manual and Free takes reveal them automatically. Review filters and multi-word filename/dialogue/character search (Ctrl+F) help navigate large sessions. Clear restores the full list. Playback and approve-and-next operate on visible rows; filters never change the export plan. A progress indicator reports approved script lines, missing dialogue and unresolved alternative takes, rather than counting audio regions as finished lines.

The Windows executable smoke test now constructs the actual main editor and exercises both themes and the advanced-settings panel. It is not a substitute for interactive Windows playback and editing tests.

## Game-level projects (v1.5)

Open **Game project…** or **File > New game project** and create a single `.s4g` file for your game. Set the optional master Adventure Creator HTML script, Unity project and Speech folder, raw recordings directory, default WAV output and recording sheets directory. Save the settings. Use **New session** to choose a sheet and WAV, analyze, review and Save. Save embeds the active session metadata in the game project, including regions, assignments, approvals, recognition evidence, source fingerprints and output path. Open a saved session from the manager to continue editing. The raw HTML and WAV remain external. The project keeps one previous-version backup; keep regular backups of your source files too. Standalone session functionality is retained but not required.

Use **Refresh coverage** to compare saved session manifests to the master script. If no master is set, the dashboard uses the union of saved session sheets and explicitly warns that coverage may be incomplete. Mismatched dialogue is not counted as current approved coverage. Saved approval counts do not verify audio fingerprints or exported files; session loading checks the source fingerprints. The game manager marks missing source recordings and multiple approvals across sessions; cross-session take selection remains manual.

**Verify entire Unity project** recursively scans the configured Speech directory and compares filename stems to all expected lines. Unique valid top-level PCM WAVs are Present, nested or case-mismatched matches and non-WAV audio are Check, multiple matches Duplicate, and unmatched expected names Missing. Nested matches count as filename matches, not verified Adventure Creator resource paths. Export the inventory CSV for the entire project. This is read-only and never alters Unity assets. Exact Resources-path validation and language-specific verification targets are described below.

The game project remembers its references using absolute and relative paths; move the directory with its sources to retain them. The last game project is reopened on startup if available. The old standalone recovery file remains available for unsaved session edits; explicit saves update the game project and its backup. Keep proprietary .s4g projects, scripts and reports out of the public repository.

## Adventure Creator resource verification (v1.6)

The game manager preserves the complete extensionless audio path from each AC HTML sheet and generated recording batch. **Verify entire Unity project** now matches explicitly Resources-qualified paths against actual Resources-relative audio paths inside the selected speech folder. An exact nested match can be Present; a same-name file elsewhere is not proof of correct placement. Multiple files sharing the expected Resources path are Duplicate; wrong placement, case mismatch, unrecognized paths and non-PCM-WAV audio require Check. Bare filename sheets retain the conservative original filename-only behavior. The inventory CSV includes expected paths and found candidates. The scanner is read-only and excludes symlink/junction directory traversal.

Use **Languages…** in the game manager to add separate named verification targets, each with its own exported AC master sheet and actual speech directory. Select Original or another language before verifying. The application does not guess language subdirectory names or assume original-language fallback. Translated targets are file-coverage checks only: saved session approvals remain associated with the original project overview for now. Language references persist inside the .s4g file.

This verifies naming-convention Resources placement **within the selected scan folder**, not Unity import success, Addressables, asset bundles, manually linked audio clips, fallback language settings, or duplicate Resources paths elsewhere in the Unity project. Choose the correct folder and export a complete script for the relevant language. [Adventure Creator's official voice-file workflow](https://adventurecreator.org/tutorials/playing-voice-files).

## Incremental dialogue production (v1.7)

In the game manager, select the language target and open **Script revisions…**. Compare the configured complete master HTML and capture its initial baseline. Capture does not certify that existing audio matches the text. When the game changes, choose a newly exported full sheet (or re-preview the same updated file), inspect the changes, and import the revision. The project saves the current script snapshot, last imported changes and unresolved work by unique speech ID. Reordering alone does not count as a change. Duplicate speech IDs prevent revision tracking rather than allowing ambiguous matches.

Dialogue, speaker, filename and resource-path changes are distinguished from added and removed lines. Unresolved changes survive subsequent imports; removed lines leave the active worklist but remain in the latest change preview when removed. Existing sessions and audio are never deleted or rewritten. Resolve selected changes explicitly only after checking current audio. A file with the expected name cannot automatically clear a changed-text warning. Each language has its own revision baseline.

**Refresh pending work** combines changes with current saved takes and the optional Unity scan. **Generate recording sheets** produces current HTML subsets for new/changed dialogue and missing audio without one current saved approved take. Already approved current takes, multiple approved takes and path-only changes are listed separately to avoid unnecessary re-recording. Optional asset checks can be included. Batches preserve IDs, character, text, paths and master order within each character. Existing batch files are not overwritten. Use a new folder for each batch run.

The game editor blocks WAV and label export if the selected session lines no longer match the configured original master sheet by ID, dialogue, speaker or filename (and resource path when both sheets specify it). This prevents accidental replacement with obsolete takes. This check is scoped to the game project's original-language sessions; standalone sessions are unchanged. Language targets currently track script revisions and file coverage, not translated session approvals.

## Intelligent speech assignment (v1.8)

Open **Tools > Local speech verification** and choose **Find script assignments** (default for unassigned regions). For recordings that include extra takes, skipped dialogue or out-of-order lines, first use Free takes alignment. Recognize locally with your existing faster-whisper model, or use previously saved transcripts after rechecking the source fingerprints. The matcher searches the entire current session sheet regardless of region order; it does not search unrelated game sessions. Identical and close competing dialogue is treated conservatively. Short utterances need exact text matches for a clear proposal. Top candidate similarity scores are text comparisons, not probabilities or speech recognition confidence.

Review the suggested filename, dialogue and competing candidates. Apply one clear suggestion or explicitly confirm all clear suggestions together. This creates one undoable edit, does not move boundaries, permits alternative takes, never approves a take, and never modifies approved or rejected regions. Missing and alternative-take counts are projected for the proposed assignments, not automatically classified as missing recordings. Unclear matches remain available for manual assignment. Saved transcripts remain tied to exact audio boundaries. No new dependencies are required beyond the existing optional source-install recognition extension; the standalone executable still does not bundle faster-whisper.

## Safe game production delivery (v1.9)

In an original-language game project, save the active session and use **Tools > Deliver approved WAVs to Unity**. The configured master sheet and Speech folder must provide explicit, matching Resources-qualified paths. Only approved, current, uniquely selected takes are eligible. The tool performs lossless PCM extraction into exact nested paths, stages and preflights the batch, rejects ambiguous case/format collisions and unsafe directory links, and never replaces a different existing file. Byte-identical existing WAVs can be registered without rewriting. To update a differing file, explicitly back it up and move it outside the target folder first; ordinary WAV export remains available for processing/staging. Unity .meta files are untouched.

Successful delivery saves SHA-256 receipts inside the game project. Verification reports **Verified export** only when the expected file has matching bytes and the same uniquely approved saved take still matches the current script. Old, differing, and untracked files remain distinguishable. This checks exported bytes, not actual Unity import or audio meaning. If receipt saving fails after WAV creation, run delivery again to register the identical files.

The game manager's **Resolve takes** action retains one existing approval and demotes other current approvals for the selected dialogue. Listen to the candidates in their own sessions first; close any active involved session before resolving to avoid stale editor state. **Relink selected sources** opens a session using newly selected original unchanged HTML/WAV files; save to persist their paths. Hash mismatches are rejected.

Unsaved game session edits produce a game-specific .s4g.recovery sidecar after the existing 30-second recovery interval. **File > Recover game session** validates the saved game's revision and source files before restoring metadata. Recovery never silently replaces newer game revisions. Explicit saves clear the sidecar; keep your normal project backups. The recovery file contains private script metadata; do not commit it publicly.

## Production stabilization (v1.9.1)

Game saves now check the previously loaded document before replacing it, to catch stale edits from another editor. This is an optimistic check, not multi-user locking. Source fingerprints are rechecked after analysis. The session editor tracks output-directory changes and recovery is refreshed when game settings change. Checksum differences and stale export receipts now enter the incremental worklist. Use File > Close game project before opening a standalone session.

The synthetic end-to-end regression suite covers master import, recording batches, real PCM alignment, game save/reopen, approved delivery, checksum verification, script revision, re-recording and recovery. Windows executable smoke testing also constructs a populated editor, exercises approval, undo/redo, save, search and the game manager. It does not substitute for actual actor recordings, Windows playback testing or Unity import/runtime tests.

## Development

    py -m unittest -v

Synthetic fixtures are generated in temporary directories. Do not commit proprietary dialogue, voice recordings or output labels. Keep them outside the repository or inside the ignored private/ directory.

MIT license.
