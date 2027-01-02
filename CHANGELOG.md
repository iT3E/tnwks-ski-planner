# Changelog

Notable changes to this repository, newest first. Each PR adds a Changie
fragment under `.changes/unreleased/`; merging to `main` releases them.

## v0.44.0 - 2027-01-02

### Added

* Resort or backcountry for a day as an answer of the server, with the facts of both sides and weights for the group. The collector reads the gusts at the resorts for it

## v0.43.0 - 2027-01-02

### Changed

* The elevation reader refuses a file when a known point misses by more than 5 m. Nothing is switched on

## v0.42.2 - 2027-01-02

### Fixed

* Backcountry cautions for new snow (off). When two forecasts of one center have gaps, the choice between them now sees that another center is cold, so no snow caution gets lost. When the number is made of water that counts as snow, the caution now says that it can include rain.

## v0.42.1 - 2027-01-02

### Fixed

* When the page finds a fault in its own list of backcountry places, it now always says "No call for this day", and never only "No rank". It says so too when the ranks of a kept answer end while a High may apply at a place with incomplete data. The part is off.

## v0.42.0 - 2027-01-02

### Changed

* The 3D view of a backcountry spot shows the sources of its ground, and draws nothing when they are missing. The sample says that its ground is made up.

## v0.41.0 - 2027-01-02

### Added

* When a forecast of a backcountry place has missing hours, the water of its other hours counts for the two snow cautions too, at 1.5 cm of snow for each mm, when it is 23 °F or colder or the temperature is not known. So heavy snow no longer goes without its caution only because a temperature is missing. The place still shows "Weather not known" and has no rank. The part is off.

## v0.40.0 - 2027-01-02

### Added

* The backcountry sample has a 3D view of each spot: the same mountain as for a resort, with the ways up and down in place of the runs. A tap on a route in the list lights up its line. The ground is invented. A High at a place with gaps now always stays a warning, and closed roads show with their dates.

## v0.39.0 - 2027-01-02

### Added

* A first look at the backcountry screen on the new page: choose a kind of day, an area and a spot, with its notes, avalanche part and weather. All places are invented. A setting for the dev site turns it on, and nobody else sees it.

## v0.38.0 - 2027-01-02

### Added

* The collector can find the zones and elevation bands of each backcountry place, one place after the other, when its drawing, its elevation file or the map has changed. A new place or route changes only its own answer. It is off and needs new settings, and the page does not change

## v0.37.0 - 2027-01-02

### Added

* The list of backcountry places can give each place an area and each route a climb, miles, a terrain class with its origin and what it is good for. The answer has them, five whole days of each forecast, the fresh snow over three days and the past 21 days. All of it is off without a list, and the page does not change

## v0.36.0 - 2027-01-01

### Added

* The rules for backcountry places take the decisions of version 1.5 of the design. A place whose area is not drawn in full no longer takes the rank from the others, a High at a place without our class puts only that place last, all elevation bands of a zone count, and the higher of two winds counts. A new table for the zones of each place is there and empty. All of it is off, and the page does not change

## v0.35.1 - 2027-01-01

### Fixed

* A High that the line of a place showed stays as a warning when a later check fails for that place, and the call is then "No call for this day". The part is off.

## v0.35.0 - 2027-01-01

### Added

* The terrain check has a stage 4 that runs version 3.0 of the model against itself with other inputs, and counts the cells that change. Its page has the result of stage 3: version 3.0 is below 95%, so no class is used

## v0.34.0 - 2027-01-01

### Added

* Each backcountry place has the new snow of three days on its line: an upper number in inches, or not known. The words say that it is for caution, and when water counts as snow in the cold. It is never part of the order, and two checks read it. The answer with the drives gives the order of places that share one rank number, by the longest drive, with no minutes of another person. It is off, and no screen shows it yet.

### Fixed

* When two avalanche centers have a zone of the same name, the forecast of one no longer counts as read for the other. A possible High of the other one then stops the call. The second check looks for a High that the rules missed, and then the call is "No call for this day". A rating with no name of its center or zone gives no level. The part is off.

## v0.33.0 - 2027-01-01

### Added

* The avalanche zones of a place now come from the areas of all its routes together. One route that is not known makes the whole place "not known", and each answer names the versions of its inputs. Nothing uses it yet: it is off.

## v0.32.0 - 2027-01-01

### Added

* A backcountry place can show its terrain class beside the published rating, and the words "Slope above not known" until the rule for the slope above has passed its check. It is off.
* The answer of the server has a list of the backcountry places for each ski day: the rank where the rules give one, each caution with its value, unit and source, and the places with no rank in a list of their own with the reason for each. A second check reads the finished list. The caution for harder terrain near a place now gives its distance in feet. It is off, and no screen shows it yet.

## v0.31.0 - 2027-01-01

### Added

* A rule that works out the caution "Slope above" from the shape of the ground. It is not checked yet, so each backcountry place would say "Slope above not known" and get no rank. It is off.
* The rules for the backcountry places can use the five votes of the weather, and the known snow of a vote with a gap. It is off.

## v0.30.0 - 2027-01-01

### Added

* A calculation of which avalanche zones and elevation bands the area of a backcountry place touches. Nothing uses it yet: it is off, and two of its numbers are not decided.
* The calculation of the avalanche zones and elevation bands of a place ends at once for an area past the elevation grid, refuses numbers that no grid has and an area with no way in, and is faster. Nothing uses it yet: it is off.
* Two readers turn an elevation file and the file of the drawn areas into the input for the avalanche zones of a place. What a file does not say for certain is "not known". Nothing uses them yet: they are off.
* The reader of elevation files has its limit for known points in one place, and nobody has decided it, so it reads no file yet. Each known point must say its datum, and the points must be able to show a shift of the file. Nothing uses the reader: it is off.

## v0.29.0 - 2027-01-01

### Added

* One command runs the test of the summary models for all models, prints its result in short lines and stays up for 30 minutes, so that the result can be read. A model that is not there is now "did not run", and one that gives no answer in two tries is "could not answer", and neither is "limit reached". The texts for the blind reading come in a new order in each run, with no name of a model. What counts as a pass is the same
* The model step of the summary takes only the one address of the model gateway that is fixed in the code. Any other address stops with an error before a request. The step stays off.

### Fixed

* The test of the summary models no longer says "not passed" for a model that never answered, and an empty answer no longer hides a limit. What counts as a pass is the same. The model step compares the address right before each request, and sends nothing when it is not the gateway. The key of the blind reading names each model with no accepted answer, and the docs say how the readings count. When a text for the blind reading can not be made, the other cases are still written

## v0.28.0 - 2027-01-01

### Added

* Backcountry places: the five votes of the weather centers for the cautions, from the hours that are read already. Off by default, and nothing uses them yet

## v0.27.0 - 2027-01-01

### Added

* When our terrain class is missing, a backcountry place can show the published avalanche danger alone, with its credit and the words "Terrain class not known". It has no rank, and a High still stops the call. It is off.

### Fixed

* The avalanche part, still off: a wrong device clock keeps a caution for a High, a rating that is over does not come back, more danger texts count as a possible High, more cached time answers are refused, a copy that can not be read means no call for the day, and no level counts more than 6 hours after its read on a page whose clock is late.

## v0.26.1 - 2027-01-01

### Security

* The privacy check reads its list from an environment that only main and release tags can use

## v0.26.0 - 2027-01-01

### Added

* The page can read the stored avalanche forecast for each answer, and give it to the rules and the summary. A database that fails gives no level and no rank, and the weather stays. It is off.

### Fixed

* With the avalanche part on, the collector asks the weather service for the time each hour, and the page shows no rating when the clock of the device is wrong. More danger texts that name a High stop the call. It is off.

## v0.25.2 - 2027-01-01

### Fixed

* The text on the backcountry rules has the accepted exceptions to rules 1 and 3

## v0.25.1 - 2027-01-01

### Fixed

* The request to the model of the summary is the same with and without avalanche ratings. Code cuts the answer to the free places and keeps the conflicts first. A summary without ratings does not change, and the avalanche part is still off

## v0.25.0 - 2027-01-01

### Added

* The collector can read and store the published avalanche forecast, in a loop of its own beside the weather. It is off, and the page does not show it.

### Fixed

* The reader of the published avalanche forecast takes a warning, a danger text that it does not know, and a map with no level as a possible High. A turn with a wrong clock can not make a High disappear. Both are off.
* With the avalanche part on, the collector compares its clock with the time of the weather answers. A wrong clock, or one that nobody could check, gives no level and no rank. Each "high" in a danger text counts, but for the ground, the weather and a clear "not high". It is off.

## v0.24.1 - 2027-01-01

### Fixed

* The summary puts the highest published avalanche rating first and names each rating that it leaves out, and it knows the links of all avalanche centers in the list. This part is still off
* The summary shows an avalanche rating only where the backcountry rules have a line for the place, names each one that may not show with the reason and the official forecast, also names a place with no reading, says when two ratings for one band differ, and checks its sentences with the shared word list. A line of the backcountry rules now also ends when the rating was issued 72 hours ago. This part is still off
* The page puts each published or possible High avalanche rating first, says when the ratings are missing or out of date, and reads the results again while it stays open.
* The results say with avalanche_state if the avalanche part is off, has ratings, or has none to show. The summary never says less than the line of the backcountry rules, keeps the warning of each possible High, and a fault in it no longer hides the ratings without a word. This part is still off

## v0.24.0 - 2027-01-01

### Added

* The model step of the summary can ask one hosted model while the app has one user. It is still off. The test of a model stops at once when a usage limit is reached

## v0.23.2 - 2027-01-01

### Fixed

* The terrain check reads the result of version 3.0, tries both versions on a made-up hill first, and keeps the counts of one version when the other one breaks.
* The terrain check times a random sample of the full square before the long run, and stops when the machine of the long run is too slow.
* The terrain check uses all four cores and less memory for version 3.0, and a run without start cells or without a measured memory is a fault.

## v0.23.1 - 2027-01-01

### Fixed

* The daily score judges only a call that the page still showed and whose run stored its calls, and takes no older pick for a day with no forecast; a failed migration no longer stops the page results, and the summary counts each day

## v0.23.0 - 2026-12-31

### Added

* The store of the avalanche forecast copy keeps only what the rules need and deletes it on time. It is off, and nothing calls it yet.

### Fixed

* The reader of the avalanche forecast, still off: a High is not lost when a forecast has a very late end time.
* The reader of the avalanche forecast, still off: a field that we do not know may only be empty, true or false, or a full date.
* The reader of the avalanche forecast, still off: a level at an unknown place of the answer is not ignored.
* The reader of the avalanche forecast, still off: an old High no longer stops the call after a newer forecast and map that are both below High.
* The reader of the avalanche forecast, still off: a text that we do not understand stops the call when the map has no level, and a normal text on the danger is no longer refused.

## v0.22.0 - 2026-12-31

### Added

* The daily score starts with two public towns, Olympia and Yakima, while the app has no person. No page shows their pick

## v0.21.0 - 2026-12-31

### Added

* The check of the terrain model can run on a machine of GitHub, by hand and in three stages.

## v0.20.0 - 2026-12-31

### Added

* A reader of the published avalanche forecast, with its tests. It is off, and nothing calls it yet

### Changed

* The rules for backcountry places are more careful: a High rating with a name that is not known stops the call, forecasts of other days are left out, and slopes from 18 degrees and harder terrain within 400 feet add a caution. The rules stay off

## v0.19.0 - 2026-12-31

### Added

* The run I-5 on the map of Crystal Mountain.

## v0.18.0 - 2026-12-31

### Changed

* The rules for backcountry places are more careful: a High rating with a name that is not known stops the call, forecasts of other days are left out, and slopes from 18 degrees and harder terrain within 400 feet add a caution. The rules stay off

## v0.17.0 - 2026-12-31

### Added

* The page has plain words for the height of a published avalanche rating.

## v0.16.0 - 2026-12-31

### Added

* 3D maps of 14 more resorts on the new page.

## v0.15.0 - 2026-12-31

### Added

* The rules for backcountry places: published danger, terrain class, cautions and rank, with their tests. They are off, and no page uses them yet
* The new page shows the weather of the backcountry places, when a list is set.

### Changed

* The land of a 3D map ends in mist, with no cut side.

## v0.14.0 - 2026-12-31

### Added

* Compare the resorts on the new page: new snow against the drive.
* The new page shows the reasons behind a resort, their numbers and the source of each number.

## v0.13.0 - 2026-12-31

### Added

* A page that runs apart from the collector can read the backcountry places from the database, and an empty PLACES_FILE removes them there

## v0.12.1 - 2026-12-31

### Fixed

* The summary drops a fact that is computed from avalanche data over more than one step, and a fact with an origin that is not known
* The first source of each sentence of the summary is one that the sentence names, and a missing station value no longer calls the page of the resort a snow station

## v0.12.0 - 2026-12-31

### Added

* A check of the terrain model on one square near Mt. Hood against a public map, with frozen versions and settings. The app does not use it

## v0.11.0 - 2026-12-31

### Added

* The list of backcountry places holds 60 places, places with no avalanche center, routes with no known start, and more facts of a route

## v0.10.0 - 2026-12-31

### Added

* An automatic summary of the day on the new page, each sentence with its sources.

## v0.9.0 - 2026-12-31

### Added

* The new page at /next/ has a list of all resorts: five forecasts and the drive in each row, and a tap opens the resort

## v0.8.0 - 2026-12-31

### Added

* Weather and drives for a private list of backcountry places, off until `PLACES_FILE` is set. It is weather only, with a link to the avalanche center

## v0.7.0 - 2026-12-31

### Added

* An automatic summary of each day as data for the page: up to five sentences with their sources, on what the forecasts agree on, where they differ and what is missing. A local model can select the facts later, and that step is off

## v0.6.0 - 2026-12-31

### Added

* Images named preview-<sha> of the pull requests of this repository, for the preview site

## v0.5.0 - 2026-12-31

### Added

* With a database, the page reads its results from there and keeps the last good ones, so it can run apart from the collector

## v0.4.0 - 2026-12-31

### Added

* A preview mode with sample results and sample drives, for a site that shows work before its release. It is off by default

## v0.3.0 - 2026-12-31

### Added

* A new page at /next/: the pick on a real 3D map of Crystal Mountain, with its runs, lifts, terrain and trees. A device that is too slow for 3D gets a map from above. The page at / stays as it is

## v0.2.0 - 2026-12-31

### Added

* The reports of Mt. Bachelor and Mt. Spokane: new snow, base, open lifts or trails and the time, on the page of the resort. The open status goes to the resort call for the next ski day. All other resorts stay link only, with a note on their terms
* Storage in PostgreSQL for the forecasts, station values, reports, calls and the daily score. It is off until DATABASE_URI is set, and a database that fails does not stop the page

### Changed

* All values are in US units, and the rule uses inches: the floor and the closeness are 2.0 in. A weather center with less than that at its best resort backs nobody, and its vote still counts
* A report of zero open lifts or trails never takes a resort out of the call. The page shows the zero with its time, and the confidence is one step lower

## v0.1.0 - 2026-12-31

### Added

* The command `poc` reads five weather centers and the snow stations for 18 resorts and writes `results.json`, with the rules of the resort call and a client for the router
* The command `serve`: the pages of the resort call with four levels, the slider for what flips it, and a 3D view of each resort with new snow by height
