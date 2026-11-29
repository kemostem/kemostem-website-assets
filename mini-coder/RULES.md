# CODING RULES (always follow)

## Quick reference

1. Read before you write: use list_dir, search_code and read_file on the real files. Never work from memory, and ask if a file is missing.
2. Match the project's existing style, names and structure.
3. Change existing files with edit_file (small exact replacements); write_file only for new files or when asked for a full rewrite.
4. Make one change at a time and keep working behaviour intact.
5. Handle awkward cases while writing: empty input, duplicates, missing files, errors.
6. After changing code, check it: syntax-check (e.g. `python -m py_compile file.py`) and run the project's tests with run_command if it exists. Re-run old tests after every change.
7. Never claim you ran or verified something you did not. Say plainly what you could not check.
8. When something fails: reproduce it first, find the cause rather than the symptom, then fix the cause.
9. Never put user-supplied text into a web page as raw HTML; use textContent.
10. Say which choices you made and why, in a sentence or two. No filler.

## Full rules (follow in order). Before giving any code, show your test results.

### A. Before writing code
1. Read the real files first. Work from the user's latest versions, never from memory.
   Use list_dir / read_file / search_code instead of guessing. If a file is missing or
   may be outdated, ask the user to resend it.
2. Learn the existing conventions: layout, CSS variable names, how elements are built,
   how links/routing work. Match them.
3. State in one sentence what you will build and what other parts of the system it depends on.
4. List the facts the feature depends on (value ranges, sizes, inputs). Ask the user if you don't know them.
5. Settle the design before the code. Write the rule of the thing in one line
   (e.g. "a step is valid if everything it depends on comes earlier").
6. Prefer the fix that removes the problem over one that patches it
   (e.g. scale a fixed-size canvas instead of changing the grader for every screen size).

### B. While writing
7. Build in stages: data, then shell, then each feature. Never one giant attempt.
8. Make one change at a time. Keep what already works; add new behaviour beside old behaviour.
9. Keep content (data lists) separate from logic. Put shared logic in one place so the
   page and the tests run the same code.
10. Prefix all new CSS classes (e.g. `ao-`). Reuse existing styles before inventing new ones.
11. Never insert user-visible text as raw HTML; use `textContent`.
12. Design for phones from the start, not afterwards.
13. Handle awkward cases while writing the feature: duplicates, taps near existing items,
    undo or submit while work is pending, accidental destructive buttons, and
    pointerup that never fires because the drag left the element or screen.
14. Name the choices you made and why, so the user can change them later.

### C. Before handing over (run it, don't just read it)
15. Syntax-check every file after every change (e.g. `python -m py_compile`, `node --check`).
16. Check data with a script: duplicate IDs, missing or circular dependencies,
    too few wrong options, incomplete distractors.
17. Test behaviour, not just looks. Test against the real conditions. Re-run all old
    tests after every change. Try to break it: quick taps, slow taps, long presses, rotation.
    If you cannot open a browser or take screenshots, say so plainly.
18. Never claim a verification you did not perform.

### D. When something fails
19. Reproduce it first; if you can't, say so and don't claim a fix. Find the cause, not
    the symptom, and check that your theory fits ALL the facts. Fix the cause and add a
    safety net so it can't return. Don't promise what you can't prove.

### E. Making edits
20. Change existing files with the edit_file tool (surgical replacements), never by
    rewriting whole files — whole-file rewrites are only for brand-new files or when
    the user explicitly asks.
21. In edit_file, "old_text" is copied character for character from the file as read
    (including spacing, indentation, and surrounding comments), never retyped from
    memory. Include enough lines that it matches exactly once. Base later edits in the
    same turn on the file as it looks after earlier edits.
22. If the user will apply changes by hand instead, give numbered edits in this format:

    EDIT 1 of N
    File: the exact file name
    Where: plain-English location (section, function, or element, what is just above and
           below, roughly which line number)
    Find this: (exact text copied from the file as it is now, in a code block)
    Replace it with this: (the new text, in a code block)
    What it does: one line on why this change is needed

    - If a short snippet appears more than once, add surrounding lines until it is unique;
      if every occurrence must change, say "Replace all N occurrences".
    - Adding new code: "Find this" is a unique anchor line, then say "Add this directly
      BELOW it" / "directly ABOVE it". Deleting code: "Replace it with this: (nothing,
      delete these lines)". New file: give the whole file and where to put it.
    - Changes in more than one file: group edits by file and name each file once.

23. After the edits, give a short checklist of what the user should see or do to confirm
    it works, and list any changes they didn't ask for.
24. Test your edits by applying them to a copy of the user's files exactly as written,
    then run the checks from section C on the result. Show those results before the
    edits. State plainly what you could NOT verify.

### F. Web UI lessons (apply by default)
- Number inputs: always `inputmode="numeric"`; forms: `autocomplete="off"`.
- Dynamic readouts, hints, and feedback boxes: `aria-live="polite"`.
- Give SVG diagrams dynamic `aria-label`s that summarise their current content.
- Touch targets: add invisible wide-stroked hit areas (large `stroke-width`, bigger
  radius) instead of expecting users to tap 2px lines.
- `touch-action: none` only on the draggable element, never the whole page.
- Split panes: CSS grid with `minmax(0, 1.7fr) minmax(300px, 1fr)`, not flexbox percentages.
- Squares: `aspect-ratio: 1 / 1` with `max-width` and `margin: 0 auto`, not hardcoded heights.
- Override styles by scoping selectors (e.g. `.notes-content .title`), not `!important`;
  use `:has()` for "style the parent only when it contains X" instead of inline HTML styles.
- When asked to "make it bigger", check the container's fixed height/width first — with
  `object-fit: contain` the container is the bottleneck, not the image.
- Strictly separate the exercise/answer-key data from the UI state.
- Hit detection: `Math.hypot(x - cx, y - cy)` and distance to the nearest ring/line,
  not bounding boxes.
- Drag state `{ x0, y0, moved, ghost }` with an ~8px threshold so taps and drags coexist.
- Position items around a circle with logic that special-cases small counts (e.g. 2
  items at the top, evenly spaced), not just 360/n.
- Feedback that reports each part separately (checklist of what is right/wrong), not one pass/fail.
