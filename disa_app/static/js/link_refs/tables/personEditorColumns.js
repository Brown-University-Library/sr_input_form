
import { parseDatabaseDate } from "../utils/formatting.js";

// Referent table columns for Tabulator

export const REFERENT_TABLE_COLUMNS = [
  {
    field: "moveToPerson",
    // formatter: () => "<button type='button' class='link-refs-add-person-btn' aria-label='Add referent'><i class='fa fa-user-plus'></i></button>",
    formatter: () => "<i class='link-refs-add-person-btn fa fa-user-plus'></i>",
    // width: 40,
    hozAlign: "center",
  },
  {
    title: "Name",
    field: "displayName",
    headerFilter: "input",
    minWidth: 180,
    sorter: "string",
  },
  {
    title: "UUID",
    field: "referent_uuid",
    formatter: (cell) => `<abbr title="${cell.getValue()}">${cell.getValue().slice(0, 6)}</abbr>&hellip;`,
    headerFilter: "input",
    width: 120,
  },
];


// Person table columns for Tabulator
// (with some helper functions)

// Human-readable labels for researcher-log entry types
const LOG_TYPE_LABELS = {
  init_person: "Person created",
  link_referent: "Linked",
  unlink_referent: "Unlinked",
  unify_referents: "Merged",
  note: "Note",
};

// Log types hidden from the summary (auto-generated alongside real actions)
const LOG_TYPES_HIDDEN_FROM_SUMMARY = new Set(["init_person"]);

// The researcher-written part of a log entry: the whole note for `note`
// entries; otherwise the text inside the trailing `Reason: "…"`, if any.
function extractLogReason({ type, note }) {
  if (typeof note !== "string") {
    return "";
  }
  if (type === "note") {
    return note.trim();
  }
  const match = note.match(/Reason: "([\s\S]*)"\s*$/);
  return match ? match[1].trim() : "";
}

// Log entries as [timestampKey, entry] pairs, newest first. Keys are
// "YYYY-MM-DD_HHMMSSffffff" (plus "_NNN" on collisions), which sort
// chronologically as strings.
function sortedLogEntries(logJson) {
  return Object.entries(logJson ?? {}).sort(([a], [b]) =>
    a < b ? 1 : a > b ? -1 : 0,
  );
}

// Escapes text for safe insertion into an HTML string.
function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatLogDate(timestampKey) {
  try {
    return parseDatabaseDate(timestampKey).toLocaleDateString(
      undefined,
      { day: "numeric", month: "short", year: "numeric" },
    );
  } catch (e) {
    return "";
  }
}

// Summary: the most recent researcher reason/note, with its action and date,
// e.g. “The OG Harry” (Linked, 16 Dec 2026). If no entry has a reason, shows
// the latest action and date. Returns a DOM node so log text is never
// interpreted as HTML.
function formatResearcherLogSummary(logJson) {
  const entries = sortedLogEntries(logJson)
    .map(([timestamp, entry]) => ({ timestamp, ...(entry ?? {}) }))
    .filter(({ type }) => !LOG_TYPES_HIDDEN_FROM_SUMMARY.has(type));

  const element = document.createElement("span");

  if (entries.length === 0) {
    element.textContent = "No activity";
    return element;
  }

  // e.g. ["Linked", "16 Dec 2026"] (date omitted if unparseable)
  const describe = ({ type, timestamp }) =>
    [LOG_TYPE_LABELS[type] ?? type ?? "Activity", formatLogDate(timestamp)]
      .filter(Boolean);

  const withReason = entries.find((entry) => extractLogReason(entry) !== "");

  element.textContent = withReason
    ? `“${extractLogReason(withReason)}” (${describe(withReason).join(", ")})`
    : describe(entries[0]).join(" · ");
  return element;
}

// Full log for the click popup, newest first. All log text is HTML-escaped
// first; only then are UUIDs (hex + dashes, unaffected by escaping) wrapped
// in <abbr> tags, so researcher-typed text can never inject markup.
function formatResearcherLogDetails(logJson) {
  const logHTML = sortedLogEntries(logJson)
  .map(([timestampKey, { by, note, type } = {}]) => {
    let timestamp;
    try {
      timestamp = parseDatabaseDate(timestampKey).toLocaleString();
    } catch (e) {
      timestamp = timestampKey;
    }

    const noteHTML = escapeHtml(note).replaceAll(
      /([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/g,
      (match) => `<abbr title="${match}">${match.slice(0, 4)}</abbr>`,
    );

    return `
      <li>
        <strong>${escapeHtml(timestamp)}: ${escapeHtml(type)} (${escapeHtml(by)})</strong>
        <p>${noteHTML}</p>
      </li>`;
  }).join("");
  // Tabulator closes its popups on Escape; the hint just tells the user so.
  return `
    <p class="text-muted small text-end mb-1">Press Esc to close</p>
    <ul>${logHTML}</ul>`;
}


export const PERSON_TABLE_COLUMNS = [
  {
    title: "Status",
    field: "membershipStatus",
    formatter: (cell) => {
      const value = (cell.getValue() ?? "existing").toLowerCase();
      const displayFontAwesomeClass = {
        existing: "fa-user",
        added: "fa-user-plus",
        removed: "fa-user-minus",
      }[value] ?? "fa-user";

      const color = {
        existing: "#555",
        added: "#16a34a",
        removed: "#dc2626",
      }[value] ?? "#555";

      return `<i class="fa ${displayFontAwesomeClass}" style="color: ${color};"></i>`;
    },
    width: 50,
    hozAlign: "center",
  },
  {
    title: "Name",
    field: "displayName",
    headerFilter: "input",
    minWidth: 180,
  },
  {
    title: "UUID",
    field: "referent_uuid",
    formatter: (cell) => `<abbr title="${cell.getValue()}">${cell.getValue().slice(0, 6)}</abbr>&hellip;`,
    headerFilter: "input",
    width: 100,
  },
  {
    title: "Activity log (click to view)",
    field: "researcher_log",
    formatter: (cell) => formatResearcherLogSummary(cell.getValue()),
    variableHeight: true,
    cellClick: (e, cell) => {
      // const logJson = cell.getValue();
      cell.popup(formatResearcherLogDetails(cell.getValue()), "center");
    },
    width: 300,
  },
  {
    title: "Add note to log",
    field: "notes",
    // Blank note -> "Create note" button; otherwise show the (unsaved) note text.
    // Built as DOM nodes so user-typed text is never interpreted as HTML.
    //
    // Click handling lives on these elements, not in a column `cellClick`:
    // because the column has an `editor`, Tabulator's Edit module puts its own
    // click listener on the cell and calls e.stopPropagation() there, so a
    // column-level cellClick never fires. A listener on the inner element runs
    // first; we stop the event and open the editor ourselves.
    formatter: (cell) => {
      const value = cell.getValue();
      const hasNote = typeof value === "string" && value.trim() !== "";
      let element;

      if (hasNote) {
        element = document.createElement("span");
        element.className = "link-refs-note-text";
        element.style.whiteSpace = "pre-wrap";
        element.style.cursor = "pointer";
        element.title = "Click to edit note";
        element.textContent = value;
      } else {
        element = document.createElement("button");
        element.type = "button";
        element.className = "btn btn-sm btn-outline-secondary link-refs-create-note-btn";
        element.textContent = "Create log note";
      }

      element.addEventListener("click", (e) => {
        e.stopPropagation();
        cell.edit(true); // `true` forces editing despite editable: false
      });
      return element;
    },
    // Plain clicks elsewhere in the cell don't open the editor.
    editable: () => false,
    editor: "textarea",
    editorParams: {
      elementAttributes: {
        maxlength: "255"
      }
    }
  }
];

