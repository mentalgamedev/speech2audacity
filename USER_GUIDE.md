# Speech4Games — User guide

From recorded dialogue to game-ready audio.

**Align · Verify · Edit · Export**

Speech4Games combines automated alignment, manual review, non-destructive audio editing, optional offline speech recognition, safe WAV export and production tracking in a single local application.

## Work on a whole game

1. Open Game project… and create a .s4g file in a private project folder. Set the master script, recordings and optional Unity Speech directory.
2. In the manager, choose New session, select a session HTML and WAV, then Analyze. Review and Save to embed the session in the game project. Repeat for further dialogue batches.
3. Open an existing session from the manager to continue editing. Save updates that session within the same .s4g file, rather than asking for a separate session project.
4. Save the game settings and use Verify entire Unity project to recursively compare expected filenames to existing audio. Nested or duplicate matches require attention; presence alone does not confirm the dialogue or runtime resource path.
5. The master script establishes the full expected coverage. Without one, coverage is limited to the saved session sheets. Source recordings remain external and must be preserved.

## Verify AC speech paths and languages

Set the original master sheet and Speech folder in your game project. Verify entire Unity project checks the actual extensionless Resources-relative paths where the sheet provides them. A file with the right basename in the wrong folder is Check, not Present. Duplicate means competing candidates at the expected path (or multiple filename-only candidates for legacy sheets). The report lists expected and found paths. Use Languages to add additional master-sheet/folder pairs and select the target before scanning. This is a read-only naming-convention check, not a Unity runtime or import test. Language-specific session approvals and automatic routing of exports into nested Resources paths are not yet supported; export into a staging directory and place the files according to the report.

## Update a game's dialogue

Use Game project > Script revisions, select the complete master HTML and Compare / preview. Capture the initial baseline before editing the game. Later compare and import a newly exported full sheet; inspect added, removed, changed and relocated lines. Changes are keyed by unique speech ID, not order. Refresh pending work to combine unresolved script changes with current file coverage and saved approvals. Generate recording sheets for recording candidates, or explicitly include asset checks. Keep unresolved changes until you have listened to the updated audio or confirmed the required relocation. Resolving a change does not suppress missing-file checks. No existing recordings are deleted. The editor refuses export of session lines that conflict with the current original master sheet.

## Assign recordings out of order

For repeated or skipped dialogue, analyze the recording in Free takes mode. Open Tools > Local speech verification and choose Find script assignments. Run the local Whisper model, or reuse saved transcripts after verifying the original sources. Compare the suggested line and other candidates. Apply selected or all clear matches only after reviewing them; batch assignment is undoable and never approves audio. Repeated phrases may be ambiguous and require manual assignment. Listen, choose the preferred take and approve normally before export. The search covers the current session sheet, not the whole game library.

## Deliver and verify approved speech

Set your original master sheet and Unity Speech folder. Save the session, then Tools > Deliver approved WAVs to Unity. The exact Resources paths are used; differing existing files are not overwritten. Move or back up outdated files explicitly, or use ordinary WAV export into a staging folder. Verify entire Unity project reports SHA-256 verification against saved approved-take receipts. Resolve competing session approvals in the manager after listening to the candidates and closing the active session. Use Relink selected sources to locate unchanged HTML and WAV files, then Save. File > Recover game session restores game-specific unsaved edits if the saved project revision and source fingerprints still match.

## First session
1. Export an Adventure Creator HTML script sheet. Record exactly one take per line in sheet order, with clear pauses. A session can contain several characters. Bounce a single integer PCM WAV (16 or 24 bit; 48 kHz mono is a practical starting point).
2. Open the source application with run_windows.bat (Python 3.12+), or extract the Speech4Games-windows build artifact and launch Speech4Games.exe. Select the HTML and WAV; leave Automatic mode selected and click Analyze.
3. Listen to every line. The alignment is a proposal, not proof of correct dialogue. Select a row; Space plays/stops, Enter approves and plays the next visible row. F2 edits exact boundaries. S marks Needs review. Loop selected repeats a clip.
4. Zoom with the wheel; Focus selected shows the selected region. Drag yellow handles to trim; Snap to silence is optional and Shift temporarily bypasses it. Swap assignment changes the filename/dialogue, not the audio order. Ctrl+Z and Ctrl+Shift+Z undo/redo while the table has focus.
5. Save a .s2a project using Ctrl+S. Export WAVs defaults to approved lines only, with source sample rate, channels and depth preserved and no fades. Choose a separate folder first. Copy verified files into the correct AC Resources/Speech folder, keeping the exact expected filenames. Unity handles import. Alternatively export Audacity labels for further editing.

## Imperfect recording sessions

Use Free takes mode when the number of recordings does not match the script. It detects audio regions without assigning dialogue. Use F3 to assign a script line; multiple audio regions can share a line. Approve only the preferred take. F4 splits a region, Edit > Merge with next includes both regions and their intervening silence, and Edit > Add/Remove region lets you correct missing detections and interruptions. These edits are undoable and do not modify audio. Edit > Script coverage lists missing lines and unresolved alternatives. Unassigned, rejected, and unresolved duplicate takes cannot accidentally export. Version 1 projects open unchanged; new saves use version 2 and are not readable by older versions.

## Desktop workspace

Use the theme selector to switch between Dark and Light. Alignment settings are collapsed by default; Manual and Free takes automatically reveal them. The toolbar provides direct access to production, speech verification and audio quality tools. Use the review filter, Flagged only and Ctrl+F search to locate dialogue, filenames or characters. Clear resets the review filters. Play onward and Approve & next respect visible rows, but export always follows the approved-only setting, not the table filter. The footer tracks approved script lines and missing or unresolved dialogue.

## Projects and recovery
Existing .s2a projects and the original settings location remain compatible with the earlier speech2audacity versions.
The project references the original HTML and WAV, and stores timing, assignments, states, and recognized text when available. It does not copy audio. Explicit saves keep the previous version as .s2a.bak. Every 30 seconds the app attempts an automatic recovery save if the active review has unsaved changes. File > Open last recovery opens the most recent recovery as an unsaved project; it can be older than the last manual save. Only one recovery file per local user is retained. Recovery is not a substitute for saving. File > Open project can open a backup; saving will prompt for a new filename.

Move the project and source files together to preserve relative paths. If the source paths are no longer valid, File > Open with relocated sources lets you select the original files. SHA-256 fingerprints must match; a new recording or changed script needs reanalysis. Save the relocated project to retain its new paths. Export destination paths may also need updating after a move.

## Production manager
Tools > Production manager scans the full script and speech directory for the chosen language. Present means a single matching readable nonempty PCM WAV, not approved dialogue. Check and Duplicate require manual inspection; Orphan means not in the supplied script (never a deletion instruction). Filter by character and search, generate missing-only HTML batches of 1–400 lines, or export the CSV inventory. Refresh after importing new recordings. Never commit proprietary scripts, reports, projects or audio to the public repository.

## Optional speech verification
Follow the README to install faster-whisper and a local model for the source application. Tools > Local speech verification displays recognized words, similarity and conservative reciprocal swaps. This never approves recordings. Confirm a swap and listen again. Recognized text is saved with the project and bound to original slot boundaries; changed boundaries invalidate evidence. Reopened evidence is read-only until reverified. Recognition is not bundled into the standalone core executable.

## Audio quality control

Open Tools > Audio quality control, configure targets and click Inspect audio. Review recording format, sample peaks, full-scale samples, RMS, quiet windows, long internal silence, possible region-edge activity and relative levels within a character. A warning is a reason to listen, not an automatic rejection. The defaults reflect a common studio target (48 kHz, mono, 24-bit PCM), not a Unity requirement. Set format targets to zero to disable them. Select a row to jump to the alignment editor or explicitly revoke approval by marking Needs review. Export CSV saves all measurements; it never replaces existing reports. Rescan after changing boundaries or assignments.

## Troubleshooting
- Too few gaps: try a shorter minimum gap, a higher dB threshold, or record with more silence. Estimate mode is not actual detection.
- Wrong order: listen to both clips and swap assignments if appropriate. Missing or extra takes may shift the entire alignment; re-record or correct the source when needed.
- Audio format error: bounce integer PCM WAV; float WAV is unsupported.
- No files to export: approve lines first, or explicitly disable approved-only export for an unreviewed Audacity workflow.
- Existing files: default is Fail; Skip preserves matches, Replace overwrites after confirmation and makes no audio backups.
- Source changed: restore the original or reanalyze. Never bypass source verification.
- Executable warnings: unsigned builds may trigger SmartScreen; verify provenance and SHA-256. Source launcher remains available.
