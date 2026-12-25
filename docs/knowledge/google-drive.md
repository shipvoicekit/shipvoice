# Google Drive: `shipvoice.knowledge.google_drive`

The Google Drive folders and files you list, read only, copied into a vector database for `Knowledge`.

```bash
pip install "shipvoice[google-drive]"
```

```python
from shipvoice.knowledge import Knowledge
from shipvoice.knowledge.google_drive import GoogleDrive

drive = GoogleDrive(items=["https://drive.google.com/drive/folders/..."])
knowledge = Knowledge(source=drive, db=db)
await knowledge.sync()
```

It signs in as a Google service account, with the JSON key's path in `GOOGLE_APPLICATION_CREDENTIALS` or `credentials=`, and the read-only Drive scope:

```text Scope wrap
https://www.googleapis.com/auth/drive.readonly
```

The account sees only what you share with it. Of that it reads only the listed files, and the files in the listed folders three levels down, at most 500 (`depth=`, `limit=`). Google Docs, plain text and Markdown files are read; anything else is left out. A listed file or folder the account can no longer see counts as failed and keeps its old text.

For an app whose user signs in with Google, `DriveFiles` lists and reads what that person can see, on their own access token:

```python
from shipvoice.knowledge.google_drive import DriveFiles

files = DriveFiles(token)
page = await files.browse("price list")
name, text = await files.content(page.items[0].id)
```

It reads Google Docs and Slides as text, Sheets as CSV, and text, JSON and CSV files as they are. `NotText` is raised for anything else, and `DriveSignIn` when the token has run out or doesn't allow Drive.

google-auth, Google's own library, signs the key, and Drive is called on its REST API: Google's full API client adds over 100 MB. Depends on `google-auth==2.63.7`, pinned exactly. MIT.
