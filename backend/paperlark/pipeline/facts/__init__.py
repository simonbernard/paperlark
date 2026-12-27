"""Facts of an analysis: attributes, tags, and for documents a proposed file name.

`prompt` builds the requests, `answer` checks and normalizes the model's
answers, and `store` reads and writes facts; the steps live in
`pipeline/steps/documents/facts.py` and `pipeline/steps/photos/facts.py`.
Each run asks anew with its library's prompt; nothing here depends on an
upload's name or date.
"""
