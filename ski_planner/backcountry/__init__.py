"""The backcountry view: published danger, terrain class, cautions and rank.

Design Doc 0024, sections 4.1.3 and 5.3, Appendix B, and ADR-106. All of it is
pure: no network, no clock, no database, no log.

It is off. The only door is `view.view`: with the setting off it does not even
load the inputs. No other module may import the parts below it.

    danger.py    rules 1, 2, 5 and 7: does a published level count?
    terrain.py   rules 4 and 5: the harder class of two, with the margin
    cautions.py  rules 3 and 5: Appendix B
    place.py     rules 1, 3 and 7: one line for a place, and the rank
    words.py     rules 2 and 6: the fixed texts and the word check
    check.py     the second check on each result, before it goes out
    view.py      the setting, and the JSON of the page
"""
