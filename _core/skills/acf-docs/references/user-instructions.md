# What to give the agent for a CMS map (text for the user)

Send this to the user when something below is missing. The agent cannot log in to wp-admin and does not decide which sections get a document.

1. **The section and ticket.** Ticket key (for the design and the output folder name) and the ACF field group name as it appears in wp-admin (for example "Section: Image Grid").
2. **ACF export JSON** of the same environment the screenshots come from (wp-admin > ACF > Tools > Export field groups). Any environment is fine. Give the file path.
3. **wp-admin screenshots of the section editor**, one file per tab. Each file must show:
   - the whole section open inside the page editor, with the section's own fields all visible (nothing collapsed, no cut-off at the bottom);
   - every repeater with at least one row open, its "add row" button visible, and, when rows differ by a choice (for example media type), a row per choice you want mapped;
   - the group/tab header of each tab (one screenshot per tab, tab selected);
   - full width of the editor, no browser zoom, field labels readable at 100%.
   Do not add marks, arrows or text on the screenshot. Name files so the agent can tell them apart (for example `wp.png`, `wp-tab2.png`). Give the paths (any folder; WSL path form `/mnt/c/Users/<you>/...`).
4. **Design images** (desktop and mobile) if they are not attachments of the ticket. By default the agent takes them from the ticket attachments or Figma. If a result looks too blurry to you, send a better image and ask for a re-render.
5. **Hover / second state** (optional): a design image of the hover or open state, if the section has one.

The agent tells you when a screenshot hides something (collapsed section, closed row, field that only appears after another field is set, missing mobile design). It marks that part as gray/schematic on the map and lists it in the report. It does not judge image quality.
