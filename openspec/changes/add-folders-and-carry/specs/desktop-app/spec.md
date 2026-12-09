## MODIFIED Requirements

### Requirement: Collections
The window SHALL call collections folders and let the user file recordings in them, one per
recording at most. A folder's name SHALL be a path, so folders nest ("Agency/Acme" is Acme inside
Agency). While any folder exists, a bar above the list SHALL show Recordings (those in no folder)
and each folder indented under the one it is in, with how many recordings it and the folders inside
it hold, as done/total while some are not transcribed; without one the bar SHALL be hidden. The list
SHALL show the recordings of the row chosen and of the folders inside it, saying on each row from a
folder inside which one; a search SHALL look in all of them, the recording being made SHALL always
show, and selecting a recording filed elsewhere SHALL open the place it is in. Files coming in SHALL
go into the open folder; otherwise two or more SHALL ask for a folder (a new name, an existing one,
or the day-to-day list) and one SHALL be imported unasked. The user SHALL be able to move the
selected recordings to a folder, to a new one or back from the list's menu, by dragging them onto a
row, and to drop files on a row; to make a folder with nothing in it, at the top or inside another;
to drag a folder onto another to put it inside, or onto Recordings to bring it to the top; and to
bundle, rename or move (a path), and remove a folder from its own menu. A folder SHALL NOT go inside
itself. Removing a folder SHALL move what was in it, recordings and folders, up one level and SHALL
delete nothing. Where new recordings go, the open folder and the mirrors that chose a folder SHALL
follow it when it is renamed or moved.

#### Scenario: A round of interviews
- **WHEN** the user drops a folder "Entrevistas" with 12 files and accepts the name offered
- **THEN** the 12 recordings are in the folder Entrevistas, which opens with them, its row reads 0/12 and counts up as they are transcribed, and Recordings lists what it listed before

#### Scenario: A client under the agency
- **WHEN** meetings are filed in Acme and in Agency/Internal, and the user drags the Acme folder onto Agency
- **THEN** the sidebar shows Agency with Acme and Internal indented under it, opening Agency lists every one of those meetings with Acme or Internal before each date, and the meetings' `meta.json` read Agency/Acme

#### Scenario: Found from a search
- **WHEN** the user, on Recordings, searches for a sentence said in a filed interview and opens the result
- **THEN** the interview shows, and with the search cleared the list is its folder

#### Scenario: No folders
- **WHEN** no recording is in a folder and none was made
- **THEN** the window has no bar and one dropped file is imported as before

## ADDED Requirements

### Requirement: Copy a recording for another computer
The list's menu and the File menu SHALL copy the selected finished recordings to a folder the user
chooses, one folder per recording as a mirror holds it, and open that folder. The File menu SHALL
bring in a recording folder another Echo copied out, and dropping such a folder, a folder of them
or a `.zip` on the window SHALL bring them in without asking for a folder; each SHALL be shown where
it is filed.

#### Scenario: From the laptop to the desktop
- **WHEN** the user copies a meeting out on the laptop, downloads the folder from a shared drive as a .zip on the desktop and drops it on Echo
- **THEN** the meeting is in the desktop's list in the folder it had, with its transcript and edits, and is not transcribed again
