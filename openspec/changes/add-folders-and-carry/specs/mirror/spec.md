## MODIFIED Requirements

### Requirement: The window shows mirrors
While mirrors are set up, each list row SHALL have a cloud per mirror of switched-on recordings:
faint when that mirror does not take it, with an arrow while it is still to go, with a check once it
is copied, amber when copying failed; a click SHALL switch it on or off, and on a recording a folder
or a tag sends SHALL say why it goes. The open recording's header SHALL show the same switch with
the mirror's name. Details SHALL have the same boxes ("Send to <name>") and the row menu SHALL switch
a selection. A folder's menu SHALL send the folder, with the folders inside it, to a mirror, and a
sent folder SHALL show a cloud in the sidebar. Other mirrors SHALL mark a row only when it needs
attention (a backup) or with its state (a mirror of folders or tags). Details SHALL have a line per
mirror with the time it was copied or why not, and open its folder. The window SHALL copy changed
recordings within seconds, pass over the whole library at start and every ten minutes, and say a
failure once.

#### Scenario: Switching a meeting on
- **WHEN** the user clicks the Trabajo switch next to a transcribed meeting's tags with the window open
- **THEN** it gets the tag `trabajo`, within seconds it is in the work server's mirror, the row's cloud shows a check, and Details says since when, with a button that opens its folder

#### Scenario: A client's folder
- **WHEN** the user chooses Send to Trabajo on the folder Agency, which holds Agency/Acme
- **THEN** every meeting in both goes to Trabajo, both rows show the cloud, Acme's menu shows the switch on "(with Agency)", and renaming Agency to Studio keeps it going

#### Scenario: Switching off a copied meeting
- **WHEN** the user switches off a meeting already copied to Trabajo
- **THEN** the tag goes, the copy stays in the mirror, and the window says so
