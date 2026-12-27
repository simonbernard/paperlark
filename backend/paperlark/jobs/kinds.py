"""Job kinds, shared by the code that enqueues and the worker that runs them."""

from uuid import NAMESPACE_URL, uuid5

PROCESS_UPLOAD = "pipeline.process_upload"
# Brings every document up to date with the folders; one coalesced job for the library.
MATCH_LIBRARY = "library.match"
MATCH_LIBRARY_JOB_ID = uuid5(NAMESPACE_URL, "paperlark:library-match")
# Changes within this time after the first one are matched in the same run.
MATCH_LIBRARY_DELAY_SECONDS = 10

# Higher runs first. Uploads never wait behind re-matching the library, which
# yields after each document while an upload waits.
UPLOAD_PRIORITY = 10
LIBRARY_PRIORITY = 0
