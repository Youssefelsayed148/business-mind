"""Comment-to-DM automations for every platform (Phase D, steps D4a and D5b).

One set of tables (`models.py`), one API (`router.py`, all platforms) and one pipeline per
platform: Facebook (`facebook.py`, D4a) and Instagram (`instagram.py`, D5b: private reply,
follow-prompt card and follow gate). Importing this package registers the `facebook/comment`,
`instagram/comment` and `instagram/postback` processors and their `meta_*` send jobs. No
network and no database work happens at import.
"""

from app.meta.automations import facebook, instagram

facebook.register()
instagram.register()
