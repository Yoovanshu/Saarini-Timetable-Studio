SAARINI: SAFE COPY
==================

Made on:  @DATE@
From:     the folder "@FOLDER@" (Saarini.app and Project-Files)
Your data: @COUNTS@

This one folder holds EVERYTHING needed to get Saarini back, even on a Mac that has been
wiped clean. It does not need the internet.

WHAT IS INSIDE
--------------
  Saarini-Project.zip   The whole workspace: Saarini.app and the Project-Files folder with the
                        built apps, the Windows installer, the guides and all the code.
  My-Saarini-Data       Everything you typed into Saarini (halls, courses, classes, timetables,
                        accounts) and its automatic backups.
  Restore.command       The "put everything back" button.
  CHECKSUMS.txt         Lets Restore.command check that nothing got damaged on the way.
  READ ME FIRST.txt     This page.

BEFORE YOU WIPE THE MAC
-----------------------
  1. Plug in the SSD.
  2. In Finder, drag THIS WHOLE FOLDER (Saarini-Safe-Copy) onto the SSD.
     Please do not copy the Saarini folder itself instead. An SSD can damage some of its
     files. This folder is built to survive that.
  3. Wait until the copy bar is gone. Then open the folder on the SSD and check that you
     can see the same files here.
  4. Eject the SSD: click the small eject arrow next to its name in Finder. Wait until it
     disappears, then unplug it.
  5. If you can, keep a second copy somewhere else too (another drive, or Google Drive).
     One drive can fail.

AFTER THE MAC IS WIPED AND SET UP AGAIN
---------------------------------------
  1. Plug in the SSD. Drag the Saarini-Safe-Copy folder from the SSD onto your Desktop.
  2. Open the folder and double-click Restore.command.
     - If a box asks whether Terminal may access your Desktop or a removable drive, click
       Allow (or OK).
  3. A window with text shows its progress for a minute or two. It checks the files, puts the
     Saarini folder on your Desktop, puts your data back, and starts Saarini. Your web browser opens.
     The very first start can take a minute or two more while macOS checks the app. Please
     wait; later starts take a few seconds.
  4. Everything you entered is there.

  The folder ("@FOLDER@") ends up on your Desktop. Inside it, double-click Saarini.app to start
  Saarini any time. You may move or rename the folder whenever you like. Saarini keeps working.

WHAT THIS DOES NOT BRING BACK
-----------------------------
  - Your GitHub sign-in. It is wiped with the Mac. Sign in again when you need it.
  - The developer tools (uv, Node.js, git). You only need them to CHANGE the program, not to
    use it.

IF SOMETHING GOES WRONG
-----------------------
  "Restore.command can't be opened because it is from an unidentified developer"
      Right-click (or Control-click) Restore.command, choose Open, then click Open.

  Nothing happens, or "you don't have permission to execute it"
      Open Terminal (press Command + Space, type Terminal, press Enter). Type the word
      bash followed by a space. Then drag Restore.command into the Terminal window and
      press Enter.

  "A file in this folder is damaged"
      The copy on the SSD got damaged. Copy the folder from the SSD to the Desktop again.
      If it still says so, use your second copy.

  "Saarini is open"
      Close the Saarini window (or press Ctrl+C in it) and run Restore.command again.

  Saarini does not open in the browser
      Open Safari and go to  http://127.0.0.1:8765/  . Or double-click Saarini.app again.

  The Mac says Saarini "cannot be verified"
      Open System Settings, then Privacy & Security, scroll down, and click "Open Anyway"
      next to Saarini. Then start it again.

  Anything else
      Take a photo of the window and send it to the person who maintains Saarini.

