## ADDED Requirements

### Requirement: Copy recordings out
`echo-app copy-out ID... --to FOLDER` SHALL write each recording to `FOLDER/<id>/` as the window's
Copy for another computer does, print each folder written, and exit 1 when a recording is missing or
could not be copied. `echo-app import` SHALL take in such folders and `.zip` files.

#### Scenario: Copy and bring in
- **WHEN** `echo-app copy-out ID --to /media/usb` runs on one computer and `echo-app import /media/usb/ID` on another
- **THEN** the second computer has the recording with its id, transcript and edits
