## ADDED Requirements

### Requirement: Actions on several recordings
Echo SHALL call each extension's `selection_actions(recs, what)` when it shows the menu for
several selected recordings or for a collection, and SHALL add each returned `(text, icon,
callable)` to that menu. An extension that raises SHALL be skipped, as with every hook.

#### Scenario: Studio's Ask
- **WHEN** Studio is loaded and the user opens the menu of a collection
- **THEN** the menu has "Ask…", and without Studio it does not
