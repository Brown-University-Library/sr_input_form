import { VIEW_KEYS } from "./constants.js";
import {
  createInitialState,
  loadInitialData,
  selectPersonAndOpenEditor,
  setCurrentView,
  setError,
  setLoading,
} from "./state.js";
import { ActionChooserView } from "./views/actionChooserView.js";
import { PersonSelectorView } from "./views/personSelectorView.js";
import { PersonEditorView } from "./views/personEditorView.js";
import {
  createPersonChangePayload,
  getPeopleList,
  getPersonByUuid,
  savePersonChanges,
} from "./api/personApi.js";
import { loadReferentData, normalizePeopleGroups } from "./api/referentApi.js";
import { buildLocationUrl, parseLocation } from "./utils/location.js";
import { formatUuid } from "./utils/uuid.js";

const DISCARD_CHANGES_MESSAGE =
  "Discard unsaved changes?\n\n" +
  "Your changes to this Person haven't been saved. " +
  "Press OK to discard them, or Cancel to keep editing.";

export class LinkRefsApp {
  constructor({ rootDocument = document } = {}) {
    this.document = rootDocument;
    this.state = createInitialState();

    // Counts screen changes, so a slow save can tell if the user has moved on
    this.navigationCount = 0;

    // The navigationCount of the editor whose changes are being saved, if any
    this.savingNavigationCount = null;

    // Position of the current entry among this page's history entries; lets
    // handlePopState() undo a Back/Forward of any distance
    this.historyIndex = 0;

    this.views = {
      actionChooser: new ActionChooserView(),
      personSelector: new PersonSelectorView(),
      personEditor: new PersonEditorView(),
    };
  }

  bindEvents() {
    this.views.actionChooser.bindEvents({
      onCreateNewPerson: () => {
        this.navigateTo({ view: VIEW_KEYS.EDIT_PERSON }); // no UUID yet
      },
      onSelectExistingPerson: () =>
        this.navigateTo({ view: VIEW_KEYS.SELECT_PERSON }),
    });

    this.views.personSelector.bindEvents({
      onPersonSelected: (personUuid) => {
        this.navigateTo({ view: VIEW_KEYS.EDIT_PERSON, personUuid });
      },

      onCreateNewPerson: () => {
        this.navigateTo({ view: VIEW_KEYS.EDIT_PERSON }); // no UUID yet
      },
    });

    this.views.personEditor.bindEvents({
      // Called when user clicks "Change Person" button in the Person Editor view

      onChangePerson: () => {
        this.navigateTo({ view: VIEW_KEYS.SELECT_PERSON });
      },

      onCreateNewPerson: () => {
        this.navigateTo({ view: VIEW_KEYS.EDIT_PERSON }); // no UUID yet
      },

      onPersonDataChanged: (rows = []) => {
        this.state = {
          ...this.state,
          personData: (rows ?? []).map((row) => ({
            ...row,
            membershipStatus: row.membershipStatus ?? "existing",
          })),
        };
      },

      // Called when user clicks "Save Changes" button in the Person Editor view

      onSaveChanges: async () => {
        // Create payload for saving person changes

        const personRows =
          this.views.personEditor.tables.person?.getData?.() ??
          this.state.personData ??
          [];
        const notesByReferentUUID = personRows.reduce((acc, row) => {
          if (row.referent_uuid) {
            acc[row.referent_uuid] = row.notes ?? "";
          }
          return acc;
        }, {});
        const referentsToAdd = personRows
          .filter((row) => (row.membershipStatus ?? "existing") === "added")
          .map((row) => row.referent_uuid)
          .filter(Boolean);
        const referentsToRemove = personRows
          .filter((row) => (row.membershipStatus ?? "existing") === "removed")
          .map((row) => row.referent_uuid)
          .filter(Boolean);
        // Existing (unchanged) referents that have a new note to log
        const referentsWithNotes = personRows
          .filter((row) => (row.membershipStatus ?? "existing") === "existing")
          .filter((row) => (row.notes ?? "").trim() !== "")
          .map((row) => row.referent_uuid)
          .filter(Boolean);
        const linkTargetReferent =
          personRows.find((row) => row.membershipStatus === "existing") ??
          referentsToRemove[0];
        if (
          referentsToAdd.length === 0 &&
          referentsToRemove.length === 0 &&
          referentsWithNotes.length === 0
        ) {
          return;
        }

        const payload = {
          selectedPersonUuid: this.state.selectedPersonUuid,
          addReferents: referentsToAdd,
          removeReferents: referentsToRemove,
          noteReferents: referentsWithNotes,
          linkTargetReferent,
          notes: this.state.notes ?? "",
          referentNotes: notesByReferentUUID,
        };

        console.log("Payload for saving person changes:", payload);

        // Set loading state ("Loading ...")

        this.state = setLoading(this.state, true);
        this.render();

        // If the user goes to another screen before the save finishes, leave
        // them there rather than reopening this Person.
        const navigationCount = this.navigationCount;
        const isStillHere = () => this.navigationCount === navigationCount;
        this.savingNavigationCount = navigationCount;

        // Submit payload to API and handle response

        try {
          const personUuid = await savePersonChanges(payload);

          const [people, referents] = await Promise.all([
            getPeopleList(),
            loadReferentData(),
          ]);

          const peopleData = normalizePeopleGroups(people);

          this.state = loadInitialData(this.state, {
            peopleData,
            referentData: referents,
          });

          if (isStillHere()) {
            this.state = selectPersonAndOpenEditor(this.state, personUuid);
            // A new Person now has a UUID: replace the "new Person" history
            // entry so that Back doesn't return to an empty form.
            this.replaceUrl({ view: VIEW_KEYS.EDIT_PERSON, personUuid });
          }
        } catch (error) {
          this.state = setError(this.state, error);
          console.error(error);
        } finally {
          if (this.savingNavigationCount === navigationCount) {
            this.savingNavigationCount = null;
          }
          this.state = setLoading(this.state, false);
          // Re-rendering an editor the user has since opened would disturb it
          if (
            isStillHere() ||
            this.state.currentView !== VIEW_KEYS.EDIT_PERSON
          ) {
            this.render();
          }
        }
      },

      // Called when user clicks "Cancel" button in the Person Editor view

      onCancelChanges: () => {
        this.state = selectPersonAndOpenEditor(
          this.state,
          this.state.selectedPersonUuid,
        );
        this.render();
      },
    });
  }

  async boot() {
    this.bindEvents();
    window.addEventListener("popstate", () => this.handlePopState());
    window.addEventListener("beforeunload", (event) =>
      this.handleBeforeUnload(event),
    );

    // Reloading the page keeps the entry's index
    this.historyIndex = window.history.state?.index ?? 0;
    window.history.replaceState({ index: this.historyIndex }, "");

    this.state = setLoading(this.state, true);

    // When the URL points to another screen, wait for the data to show it
    // instead of briefly showing the opening screen.
    if (parseLocation(window.location.href).view === VIEW_KEYS.SELECT_ACTION) {
      this.render();
    }

    try {
      const [people, referents] = await Promise.all([
        getPeopleList(),
        loadReferentData(),
      ]);

      const peopleData = normalizePeopleGroups(people);
      this.state = loadInitialData(this.state, {
        peopleData,
        referentData: referents,
      });

      this.showLocation(parseLocation(window.location.href));
    } catch (error) {
      this.state = setLoading(setError(this.state, error), false);
      console.error(error);
      this.render();
    }
  }

  // Goes to a screen in response to a user action, adding a history entry.
  // Does nothing if the user chooses to keep editing unsaved changes.
  navigateTo(location) {
    if (!this.confirmLeavingEditor()) {
      return;
    }

    const url = buildLocationUrl(window.location.href, location);
    if (url !== window.location.href) {
      this.historyIndex += 1;
      window.history.pushState({ index: this.historyIndex }, "", url);
    }
    this.showLocation(location);
  }

  // Updates the URL of the current history entry without adding a new one.
  replaceUrl(location) {
    window.history.replaceState(
      { index: this.historyIndex },
      "",
      buildLocationUrl(window.location.href, location),
    );
  }

  // Back/Forward: the browser has already changed the URL, so just show it.
  handlePopState() {
    const previousIndex = this.historyIndex;
    const newIndex = window.history.state?.index ?? previousIndex - 1;
    const location = parseLocation(window.location.href);

    // While loading, boot() shows the current URL when it's done
    const needsShowing = this.state.peopleData && !this.isShowing(location);

    if (needsShowing && !this.confirmLeavingEditor()) {
      // Back/Forward can't be cancelled, so return to the editor's own entry.
      // This fires popstate again, but the editor is already showing.
      window.history.go(previousIndex - newIndex);
      return;
    }

    this.historyIndex = newIndex;
    if (needsShowing) {
      this.showLocation(location);
    }
  }

  hasUnsavedChanges() {
    return (
      this.state.currentView === VIEW_KEYS.EDIT_PERSON &&
      this.views.personEditor.hasUnsavedChanges()
    );
  }

  // Returns false if there are unsaved changes that the user wants to keep.
  confirmLeavingEditor() {
    const isSaving = this.savingNavigationCount === this.navigationCount;
    return (
      isSaving ||
      !this.hasUnsavedChanges() ||
      window.confirm(DISCARD_CHANGES_MESSAGE)
    );
  }

  // Closing or reloading the tab, or following a link to another page: the
  // browser shows its own warning. Also applies during a save, which leaving
  // the page could interrupt.
  handleBeforeUnload(event) {
    if (this.hasUnsavedChanges()) {
      event.preventDefault();
      event.returnValue = true; // needed by older browsers
    }
  }

  isShowing({ view, personUuid }) {
    return (
      view === this.state.currentView &&
      (view !== VIEW_KEYS.EDIT_PERSON ||
        personUuid === this.state.selectedPersonUuid)
    );
  }

  // Shows a screen without adding a history entry.
  showLocation({ view, personUuid = null }) {
    this.navigationCount += 1;

    if (view !== VIEW_KEYS.EDIT_PERSON) {
      this.state = setCurrentView(this.state, view);
    } else if (personUuid && !this.hasPerson(personUuid)) {
      // e.g. an old link to a Person since merged into another
      console.warn("No such Person:", personUuid);
      this.state = setCurrentView(this.state, VIEW_KEYS.SELECT_PERSON);
      this.replaceUrl({ view: VIEW_KEYS.SELECT_PERSON });
    } else {
      this.state = selectPersonAndOpenEditor(this.state, personUuid);
    }

    this.render();
  }

  hasPerson(personUuid) {
    const uuid = formatUuid(personUuid);
    return (this.state.peopleData ?? []).some(
      (row) => row.person_uuid === uuid,
    );
  }

  render() {
    console.log("Rendering app with state:", this.state);
    this.views.actionChooser.render(this.state);
    this.views.personSelector.render(this.state.peopleData ?? []);
    this.views.personEditor.render(this.state);
    this.renderViewVisibility();
  }

  renderViewVisibility() {
    const view = this.state.currentView;
    const selectors = {
      [VIEW_KEYS.SELECT_ACTION]: ".state-select-action",
      [VIEW_KEYS.SELECT_PERSON]: ".state-select-person",
      [VIEW_KEYS.EDIT_PERSON]: ".state-edit-person",
      [VIEW_KEYS.CREATE_PERSON]: ".state-create-person",
    };

    Object.entries(selectors).forEach(([key, selector]) => {
      const element = this.document.querySelector(selector);
      if (!element) {
        return;
      }
      element.hidden = key !== view;
    });
  }
}

export function createLinkRefsApp(options = {}) {
  return new LinkRefsApp(options);
}
