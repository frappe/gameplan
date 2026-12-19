# Vision

Gameplan exists so that people can talk things through in writing, at their own pace, and find what was said later.
It serves two kinds of place at once: a team's internal discussions, and a public forum that anyone can read (#606).
It owns exactly one thing: threaded written discussions, organised into Spaces inside Communities.

## Writing and discussions come first

A feature belongs in Gameplan when it makes a discussion easier to write, read, or find.
A forum decision starts from what other forum tools do and what people already expect, and keeps the best parts.
Polls, reactions, drafts, scheduled posts, footnotes, search, the weekly digest and forum features such as Public Spaces and moderation are in scope because each one serves a discussion (#683, #590, #648, #663, #553, #606).
An AI feature is welcome when it is tasteful: a thread summary appears on its own, tells enough to follow along, leaves the details for the reader, and can be turned off by anyone who does not want it.
Other tools and agents may post through the same API people use, under an account marked as an agent, because readers deserve to know whether a person or an agent wrote a reply, and what they post must be worth reading.
Tasks and Pages are deprecated and get only serious fixes (#666, #673), and task-like features such as checklists with assignees are not added to posts, because tasks were little used and made a discussion space feel cluttered.

## One opinionated way

A change picks a smart default that works for everyone instead of adding a setting, a step, or a variant, because every setting is a chore someone has to configure.
When two designs would both work, the simpler one wins.
A concept lives at one level: who can read is a Space setting, and Public is not repeated on Communities (#606).
No existing feature is off limits: rethinking one for a better experience is welcome, even when it removes options (#663).
A new setting is a way to bring back something people missed after it was removed, and it ships off by default (#664, #673).
The same choice uses the same control everywhere, such as one radio picker for who can read, in every dialog and settings page (#606).

## Words people can trust

Product copy is simple, easy to read and consistent, so one thing has one name and one wording everywhere: it says Space and Community, uses sentence case, and uses the plain word over a branded one (#666).
A label may differ from the data name: the UI says Members only while the data says Member Access (#606).
Copy is literal and short: a count says exactly who will be able to read, the word "site" is not used, and a description fits on one line (#606).
A page someone cannot open says so in neutral words, without hinting at what is behind it (#606).

## Calm and instant

Gameplan is calm: the person using it stays in control, and nothing pulls their attention away from what they came to do.
A view has one primary action, and secondary actions go in a dropdown (#590), so logged-out readers see one Log in button, subtle rather than solid (#606).
A state is shown by where something sits, not by a badge or icon on every row: Public and Members only Spaces sit under their own sidebar headings (#606).
Colour marks state, danger and errors only (#543), except that a Community may brand its public pages with a logo and one accent colour, and never with its own CSS.
Every action responds at once: updates are optimistic, navigation switches before content loads, and nothing flashes or jumps (#589, #667).
Gameplan tolerates a lost connection: reading already works offline (#571), and writing that posts once the connection returns is in scope.
Every screen works in light and dark mode, on a phone as well as a desktop, and no table column is cut off (#577, #582, #606).

## Open to take part, careful with power

Gameplan restricts as little as it can so that a forum can grow with its people, and making a Space Public is one of the few powers kept for Gameplan admins, because it opens content to the whole internet.
Any member can tidy someone else's post in a team's Members only Space, while in a Public Space only admins, moderators and trusted members can hide or edit it, and every such change shows in an audit log.
Trust is earned automatically, by rules strict enough that spammers and bad actors cannot earn it.
Guests take part only where they are invited: they read, react, reply and start discussions, and they do not move or manage anything (#587).
Before an action lets more people read something, the flow says in plain words who gains access, before it is confirmed (#606).
Only the owner of a profile edits it; admins create and remove accounts but do not edit other people's profiles (#626).
A draft is readable by anyone with its link and writable only by its owner (#502, #601).
A security fix merges quickly, and its public title and description do not explain the exploit.

## Fixed at the cause, in the layer that owns it

A bug in Frappe or frappe-ui is fixed upstream, as AGENTS.md requires (#567, #608, #461).
Gameplan extends what the framework already has instead of building a parallel version beside it (#602, #226).
A data change reaches new sites as well as existing ones, and no path is hard-coded (#610, #281).
A component that renders a list does not also fetch its data, and one feature has one code path (#343).
An API returns plain data with plain names, and the client shapes it for display (#269).
Fewer lines with the same behaviour is an improvement worth asking for, but not at the cost of the tests that prove the behaviour (#606).
A bug fix repairs the data and the behaviour, then stops; it does not add a feature on the way.

## Scope

Gameplan is not a chat app: it shows no typing indicators, presence or other live signals that make a discussion feel like chat.
Gameplan is not a task tracker, not a wiki, not an ERPNext integration, and not a project management tool (#380, #405), and it does not take replies by email, because parsed email does not make a clean post.
A visible change is decided by looking at it: the pull request shows each screen before and after, in both themes and on a phone, and is not merged until Faris has seen them (#606, #612, #566).

A change aligns when it makes a discussion easier to write, read or find, makes Gameplan simpler to use, reuses an existing pattern, control or default, keeps the screen calm and the response instant, says in plain words who can read what, and fixes a cause in the layer that owns it.
A change should be resisted when it adds a setting or variant where a default would do, invests in Tasks or Pages or task-like features, adds chat-like live signals, marks state with badges, icons or colour where placement would do, uses copy that misstates who can read, gives power over other people's posts without an audit log, hides that an agent wrote a post, works around a Frappe or frappe-ui bug inside Gameplan, or slips a feature into a bug fix.
