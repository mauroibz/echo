## MODIFIED Requirements

### Requirement: Collections are in the recordings
A recording's collection (a folder, shown as such in the window) SHALL be a field of its
`meta.json`, empty for none, a path for a folder inside another ("Agency/Acme"), and nothing but
recordings SHALL record which folder holds what: a folder exists while a recording names it or a
folder inside it, or while the user made it empty. A recording written before collections SHALL
read as in none.

#### Scenario: The data folder is copied
- **WHEN** the recordings folder is copied to another computer and Echo starts there
- **THEN** the same folders, nested the same way, hold the same recordings

### Requirement: Icons are plain data
A recording's icon SHALL be the `icon` field of its `meta.json` (`symbol` or `symbol:color`, empty
for none). Folders' icons SHALL be in `collections.json` in the data folder, by folded path, with the
folders made before anything was filed in them; that file SHALL hold nothing a recording's folder
depends on, and an unreadable one SHALL mean no icons and no empty folders.

#### Scenario: The icons file is lost
- **WHEN** `collections.json` is deleted
- **THEN** every folder still holds its recordings, with the folder icon, and only folders that held nothing are gone
