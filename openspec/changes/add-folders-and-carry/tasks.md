# Tasks

- [x] 1.1 `collections`: paths, the tree with parents, spelling by level, rename/move/remove of a
      subtree, empty folders in `collections.json`; tests
- [x] 1.2 Sidebar: nested rows, drag a folder onto another or onto Recordings, New folder (inside),
      Rename or move, Remove folder; the list shows a folder's subtree and says where a row is; test
      driving the real window offscreen, and a look at a screenshot
- [x] 1.3 Mirrors: a chosen folder takes its subtree; Send to <mirror> in a folder's menu; rename,
      move and remove keep the mirrors in step; the cloud on folder rows; tests
- [x] 1.4 The cloud switch on rows, in the header and in Details; test, and a look at a screenshot
- [x] 1.5 `carry`: copy out in the mirror layout; take in a folder, a folder of them and a `.zip`,
      checked by hash, all or nothing, duplicates left alone; tests
- [x] 1.6 Window: Copy for another computer…, Bring in a recording…, drops without the folder
      question; `echo-app copy-out`; tests
- [x] 1.7 Guide, design, changelog
- [ ] 1.8 A real meeting carried from the user's laptop to the desktop and on to the work Drive
      (needs the user's machines)

## Blocked

- **1.8** needs the user's laptop and desktop. On the laptop, after updating Echo: right-click a
  transcribed meeting → Copy for another computer…, choose a folder, and take the folder named like
  `2026-12-09T10-30-00_ab12` to the desktop (a Drive folder downloaded as a .zip is fine). On the
  desktop, drop it on Echo's window. Look for: the meeting in the same folder it had on the laptop,
  with its title, date, transcript edits and speaker names; no `.carry` folder left in the data
  folder; the ☁ Trabajo switch next to its tags; switched on, within seconds a copy in
  `~/Mirrors/work-drive/recordings/<id>/` and, after the next upload, in the work Drive.
