# Vision

Gameplan exists so that people can talk things through in writing, at their own pace, and find what was said later.
It serves remote teams and the communities around them, and it turns their posts and replies into a calm record they can search.
It owns exactly one thing: threaded written discussions, organised into Spaces inside Communities.

## Writing and discussions come first

A feature belongs in Gameplan when it makes a discussion easier to write, read, or find.
Polls, reactions, drafts, scheduled posts, footnotes, search and the weekly digest are in scope because each one serves a discussion (#683, #590, #648, #663).
Gameplan is growing into a full forum, so Public Spaces that anyone can read are in scope (#553, #606).
Tasks and Pages are deprecated: they get serious fixes and the site switch from #673, and no new features (#666, #673).
Gameplan does not integrate with ERPNext and does not grow a project management module (#380, #405).

## One opinionated way

A change picks a sensible default instead of adding a setting, a step, or a variant.
Replacing a feature that works badly with one opinionated version is welcome, even when it removes options (#663).
A new setting is a way to bring back something people missed after it was removed, and it ships off by default (#664, #673).
One list beats tabs or groups when one list serves the task.
Each kind of screen state has one look, built from the shared pieces AGENTS.md lists (#666).
Product copy says Space and Community, uses sentence case, and uses the plain word over a branded one (#666).

## Calm and instant

A view has one primary action, and secondary actions go in a dropdown (#590).
Colour marks state, danger and errors only, and AGENTS.md lists the few exceptions (#543).
Type and button sizes stay on the frappe-ui scale, and one screen does not change them for itself (#590).
Borders, boxes, shadows and animation appear only where they help someone read or act.
Every action responds at once: updates are optimistic, navigation switches before content loads, and nothing flashes or jumps (#589, #667).
Every screen works in light and dark mode, and on a phone as well as a desktop (#577, #582, #670).

## Each person sees and changes only what is theirs

Only the author edits a post; admin rights do not include editing someone else's content (#626).
Guests take part only where they are invited: they read, react, reply and start discussions, and they do not move or manage anything (#587).
A record is visible to the people it concerns, and records the server writes are changed only by the server (#632).
A draft is readable by anyone with its link and writable only by its owner (#502, #601).
A security fix merges quickly, and its public title and description do not explain the exploit.

## Fixed at the cause, in the layer that owns it

A bug in Frappe or frappe-ui is fixed upstream, as AGENTS.md requires (#567, #608, #461).
Gameplan extends what the framework already has instead of building a parallel version beside it (#602, #226).
Business logic and validation live in the DocType class, and whitelisted methods stay thin.
A data change reaches new sites as well as existing ones, and no path is hard-coded (#610, #281).
A component that renders a list does not also fetch its data, and one feature has one code path (#343).
An API returns plain data with plain names, and the client shapes it for display (#269).
A bug fix repairs the data and the behaviour, then stops; it does not add a feature on the way.

## Scope

Gameplan is not a chat app, not a task tracker, not a wiki, and not an ERPNext module.
Gameplan is not a general project tool: planning, tracking and documents belong in other Frappe apps.
A change is not done until it has been used in a browser, on realistic data, in both themes, with screenshots in the pull request (#612, #566).

A change aligns when it makes a discussion easier to write, read or find, reuses an existing pattern or default, keeps the screen calm and the response instant, gives each person only the access their role allows, and fixes a cause in the layer that owns it.
A change should be resisted when it adds a setting or variant where a default would do, invests in Tasks or Pages, adds colour or chrome that marks no state, lets an admin or guest do more than their role allows, works around a Frappe or frappe-ui bug inside Gameplan, or slips a feature into a bug fix.
