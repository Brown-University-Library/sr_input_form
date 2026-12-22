import { VIEW_KEYS } from "../constants.js";
import { formatUuid } from "./uuid.js";

/*
  Translates between the page URL and a "location": the screen being shown and,
  in the editor, which Person is open.

    /link_referents/                               opening screen
    /link_referents/?view=select-person            Select Person
    /link_referents/?view=edit-person&person=UUID  Edit Person
    /link_referents/?view=edit-person              Edit Person, not yet created
*/

const VIEWS_WITH_URL = [VIEW_KEYS.SELECT_PERSON, VIEW_KEYS.EDIT_PERSON];

export function parseLocation(href) {
  const params = new URL(href).searchParams;
  const view = params.get("view");

  if (!VIEWS_WITH_URL.includes(view)) {
    return { view: VIEW_KEYS.SELECT_ACTION, personUuid: null };
  }

  return {
    view,
    personUuid:
      view === VIEW_KEYS.EDIT_PERSON
        ? formatUuid(params.get("person")) || null
        : null,
  };
}

// Returns `href` changed to point to the given location; any unrelated query
// parameters are kept.
export function buildLocationUrl(href, { view, personUuid = null }) {
  const url = new URL(href);
  url.searchParams.delete("view");
  url.searchParams.delete("person");

  if (VIEWS_WITH_URL.includes(view)) {
    url.searchParams.set("view", view);
  }
  if (view === VIEW_KEYS.EDIT_PERSON && personUuid) {
    url.searchParams.set("person", formatUuid(personUuid));
  }

  return url.href;
}
