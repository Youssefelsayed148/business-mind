"""Comment-to-DM automations for every platform (Phase D, step D4a).

One set of tables (`models.py`), one API (`router.py`, all platforms) and one pipeline per
platform: Facebook here (`facebook.py`); Instagram (D5b) registers its own processor and reply
job on the same tables. Importing this package registers the `facebook/comment` processor and
the `meta_facebook_private_reply` job. No network and no database work happens at import.
"""

from app.meta.automations import facebook

facebook.register()
