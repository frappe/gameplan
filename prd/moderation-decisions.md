# Moderation decisions

Owner: Ebrahim. Decisions updated: 2026-11-23.

This log records choices Ebrahim confirmed in this chat.
The roadmap describes sequencing and contains proposals for later features.
A recommendation becomes a decision only after Ebrahim accepts it.

## Confirmed decisions

| ID | Decision | Consequence |
| --- | --- | --- |
| D01 | Ebrahim owns moderation end to end, including product decisions, backend, and frontend. | No separate maintainer decision gate or documentation-only contract PR is required. Normal code review still applies. |
| D02 | Migration is a later workstream. | Production inventory, mappings, importer changes, historical data, and cutover do not block moderation development. |
| D03 | Use grill-me whenever planning moderation work. | Discuss the next concrete slice in focused rounds. Ebrahim makes the decisions. |
| D04 | Prefer implementation PRs below 1,000 changed lines. | Include tests in the size estimate. Split larger changes into useful pieces. |
| D05 | The first version appoints moderators per Community, covering its Spaces. | Individual Space appointments and groups are deferred. |
| D06 | Community admins and global admins appoint and remove moderators. | Community admins act only within their own Community. Global admins can act across Communities. |
| D07 | Moderator status grants no membership administration, Community settings access, or authority to appoint moderators. | Moderator assignment remains separate from Community administration. Existing admin authority stays intact. |
| D08 | Moderators need existing access to a private Space before moderating its content. | Appointment does not reveal private Spaces or their content. |
| D09 | Only existing Community members can be appointed. | Add a person to the Community before appointing them. Removing membership removes moderator authority. |
| D10 | The first implementation covers assignment/removal, a shared backend permission check, a small assignment UI, and tests. | Hide/remove actions, reports, sanctions, and changes to ordinary editing rights follow separately. |
| D11 | Bundle moderator assignment and manual reply Hide/Restore in one PR. Push to Ebrahim's fork without opening the PR yet. | This replaces D10's separate PR boundary. |
| D12 | Hiding affects only the selected reply. | Copied quotations remain independent content and require separate moderation. |
| D13 | Readers and the author see a neutral placeholder. Authorized moderators can preview the stored body and restore it. | Appointment does not grant private-Space access. Hidden text is excluded from search and ordinary revision access. |
| D14 | Complete T27 (moderation core: hide, ban, delete spam) within the existing PR #621. | This expands the reply-only scope. D15–D20 define discussion hiding, Community bans, and reversible spam deletion. |
| D15 | Include discussion Hide/Restore as well as reply Hide/Restore. | A hidden discussion and its replies are unavailable to ordinary readers. Authorized moderators with existing Space access can inspect and restore them. |
| D16 | Community moderators can ban participation within their Community. | Banned users can still read otherwise-accessible content and participate elsewhere. Only global admins can disable accounts site-wide. |
| D17 | Delete spam is reversible. | Remove spam from ordinary lists, search, and access while preserving restricted originals that authorized moderators can restore. Permanent destruction remains a separate admin operation. |
| D18 | Community bans last until manually lifted and survive leaving and rejoining. | Block creating, editing, deleting, reactions, voting, and invitations in that Community. Preserve reading and membership. Staff must lose their Community role before being banned; global admins are exempt. |
| D19 | Add a moderator-only Removed content view per Community with preview and Restore. | Ordinary feeds/search omit removed discussions; direct access shows a neutral unavailable message. Hidden replies show placeholders; spam-removed replies disappear from the thread and remain restorable. Private-Space restrictions still apply. |
| D20 | Delete spam requires a reason and affects only the selected reply or discussion. | Preserve descendants/files and closed/pinned state for restoration without new notifications. Do not automatically ban the author or remove other posts. Ordinary Delete remains separate. |
| D21 | Build T26 moderation history in a separate PR after the T27 review fixes. | Reuse the immutable log for discussion/reply action history and Community-scoped user ban/unban history. Include actor, time, reason, pagination, existing moderator/private-Space access rules, frontend, and tests. |
| D22 | History uses a tab in Community moderation, filters for posts or users, and links in post menus. | Show action, actor, time, reason, and target. Original hidden text stays behind existing restricted Preview. Retain permanent, read-only records. |
| D23 | Post history follows current target access after moves. | Moderators need current Community and private-Space access. Permanently deleted targets disappear from Community history while their logs remain restricted for global admins. Hidden/spam-removed targets remain visible to authorized moderators. |
| D24 | Push the T26 branch now and open its separate upstream PR after #621 merges. | Keep T26 out of #621 and avoid including its unmerged foundation in the new PR diff. |
| D25 | Start T16 reporting and a basic Pending/Resolved moderator queue with manual decisions. | Discussion and reply reporting ships end to end. Automatic hiding, trust weighting, and migration remain separate. |
| D26 | Members and invited Guests may report accessible content unless banned from participating in its Community. | Anonymous reports, self-reports, and reports on already hidden/removed targets are excluded. |
| D27 | Report reasons are Spam, Abuse/inappropriate, Off-topic, AI-generated, and Other. | Notes are optional, limited to 500 characters, and required for Other. Reasons trigger manual review only. |
| D28 | One pending review groups reports for each target. | Each authenticated reporter has at most one active report per target. Moderators review the reports together. |
| D29 | Review decisions are Dismiss, Uphold while keeping visible, Hide, and Delete spam. | Require a decision note, resolve the grouped reports together, reuse existing moderation actions, and never automatically ban the author. |
| D30 | Each report preserves the reported title/body version. | Only authorized moderators with current Space access may see identities, notes, and snapshots. Authors and other reporters cannot read the evidence. |
| D31 | A new report after resolution opens a fresh review, including for previous reporters. | Limit new reports to 10 per account per hour across the site. Duplicate reports in an active review reuse the existing report without consuming quota. |
| D32 | Implement T25 as bulk review of pending reports in a separate branch above T16. | Reuse D29’s four decisions and require one shared note. Keep remove-all-by-author and automatic bans separate. |
| D33 | Keep selection across pages within one Community, capped at 50 reviews. | Include Select this page and Clear selection. Clear selection when the Community or review-status filter changes. |
| D34 | Each review resolves independently. | One failure does not undo successful decisions. Show per-item outcomes, never retry destructive actions automatically, and require fresh review before retry. |
| D35 | Preview each target’s current title/text excerpt and report-reason summary before confirmation. | Link to the full review. Recheck permissions and content versions when applying each action; skip changed, inaccessible, deleted, or already-resolved items. |
| D36 | Implement Community-level, opt-in approval for new discussions and replies. | Existing published content stays published. Community/global admins configure the policy. Reviewing moderators still need current Space access. |
| D37 | Require approval until a contributor has N accepted contributions in that Community. | N is configurable, with 3 suggested. Community moderators/admins and global admins are exempt. No automated trust engine is required. |
| D38 | Count approved discussions and replies together, separately for each Community. | Pending, rejected, and withdrawn submissions earn no credit. Later hiding or deletion does not reduce earned credit. |
| D39 | Include existing published contributions when establishing approval eligibility. | Established contributors do not all start from zero. Existing posts remain published when the policy is enabled. |
| D40 | Reaching the threshold or disabling approval affects future submissions. | Already-pending submissions still need an explicit decision or author withdrawal. |
| D41 | Build per-discussion slow mode (T18) next, before watched-word filtering. | Moderators choose a reply cooldown, the server enforces it, and readers see when they can reply again. Settle detailed rules in the next planning round. |
| D42 | Community moderators/admins and global admins control slow mode on discussions they can already access. | Ordinary authors cannot enable, change, or disable it. Existing private-Space access still applies. |
| D43 | Slow mode is off by default and remains active until staff disable it. | Allowed intervals: 30 seconds, 1 minute, 5 minutes, 15 minutes, 1 hour, and 1 day. Automatic expiry is deferred. |
| D44 | Enforce one cooldown per person per discussion, including Members and Guests. | That Community's moderators/admins and global admins are exempt; no trust-level exemptions are added. |
| D45 | An accepted reply submission starts the cooldown whether published or held for approval. | Count it once. Approval later neither charges again nor waits on the author's cooldown. Failed submissions consume no time. |
| D46 | Slow mode restricts new replies only. | Existing editing, reaction, and voting policies remain. Deletion, withdrawal, and rejection do not reset the cooldown. |
| D47 | Every slow-mode setting change requires a reason and appears in existing moderation history. | Record actor, time, and old/new interval. |
| D48 | Calculate the wait from the latest accepted reply submission, including submissions before enablement. | Disabling removes the wait; changing or re-enabling uses the retained timestamp. |
| D49 | Show a countdown and refresh status on focus, accepted replies, and setting changes. | Other viewers pick up staff changes on focus or their next submission. Server checks always enforce current settings. |
| D50 | Include Block, Require approval, Flag, and Censor in watched words. | Apply rules to discussion titles, bodies, replies, and edits. |
| D51 | Community/global admins manage Community word lists. | Moderators enforce rules but cannot change them. |
| D52 | CSV imports add rules after a preview. | Skip duplicates. Reject the whole import for invalid rows. Preserve existing rules. |
| D53 | Match whole words or phrases, ignoring case by default. Censor also matches inside words and masks the containing word. | Support * wildcards and optional case sensitivity. Do not accept arbitrary regex. |
| D54 | Community staff and global admins bypass Block, Require approval, and Flag. | Censor still applies to displayed staff posts. |
| D55 | Preserve code and working URLs. | Check prose, link labels, and destinations for write actions. Censor visible prose only. |
| D56 | Hold approval-triggering edits privately while the published version stays visible. | Approval updates the same post. Reject stale proposals after published changes. |
| D57 | Block takes priority over Require approval, then Flag. | Censor remains independent. Approval does not flag the reviewed version again. |
| D58 | Include manual entry and CSV controls. | Choose an action. Use headerless CSV: word/phrase, unused column, optional true/false case sensitivity. Include list, deletion, sample, download, and Test. |
| D59 | Censor ordinary reads without changing stored originals, including existing posts. | Cover pages, API responses, search, and notifications. Authors can edit originals. Authorized moderators can inspect them. |
| D60 | Block identifies matched entries to the author. Keep full lists admin-only. | Limit each action to 2,000 rules per Community, entries to 100 characters, and CSV files to 1 MB. Show invalid row numbers. |
| D61 | Apply Block, Require approval, and Flag to future writes. | Do not scan old posts. Recheck Block at approval. Approval satisfies the other review actions for that version. |
| D62 | Add automatic trust levels per Community: New, Member, Trusted. Every contributor has one, including invited Guests. | Levels control only approval and content caps. Posting limits, slow mode, and report weight stay as they are. Staff have no level. |
| D63 | Trust levels are off by default and switch on and off per Community. | A Community admin or global admin flips the switch. While off, today's approval and caps behavior applies unchanged. There is no site-wide master switch. |
| D64 | Levels replace D37's accepted-contributions rule. | D37's N becomes the Member threshold. This supersedes D37's "no automated trust engine is required". D44 is unchanged: slow mode has no level exemption. |
| D65 | New is subject to approval when the Community's approval policy is on. Member skips approval. Trusted skips approval and is exempt from the link, image, file, and mention caps. | Both New and Member keep the site caps. Posting-rate limits apply to everyone but global admins. The stricter public-access Guest caps stay in force at every level. |
| D66 | Promotion uses three signals: accepted contributions (D38), time as a member of that Community, and a clean record. | No new tracking. Reading time, posts read, and likes are not used. |
| D67 | Defaults: Member needs 3 accepted contributions. Trusted needs 25 accepted, 30 days as a member, and a clean record. | Community admins and global admins edit the thresholds per Community. Moderators cannot. |
| D68 | A clean record means that in the last 90 days, in that Community, none of the member's posts were hidden or spam-removed, no report against them was upheld, and they were not banned. | Rejected or withdrawn submissions and dismissed reports do not count. |
| D69 | Levels never drop automatically. Moderators, Community admins, and global admins can set or lower a level, and lock or unlock it, with a required reason. | Changes appear in History. A lock stops automatic changes. A Community ban pauses promotion while it lasts and does not change the stored level. |
| D70 | Member promotion happens when the accepted contribution that reaches the threshold is accepted. A nightly job promotes to Trusted. | The job looks only at members whose conditions could have changed, with indexed queries. |
| D71 | Only staff and the member see a level. Other members never see it, and there is no badge on posts. | A member sees their own level and progress near the approval notice. |
| D72 | History records every manual change and every automatic promotion to Trusted, shown as System. Automatic promotion to Member is not recorded individually. | The member's panel shows when and why they reached Member. |
| D73 | A member gets an in-app notification when promoted, automatically or by hand. No email. No notice when a level is lowered, and none for the first calculation. | The moderator's reason stays staff-only. |
| D74 | Turning levels on runs a chunked background job from existing contributions, membership age, and the moderation log. | Existing approval and caps behavior continues until the job finishes. Staff are skipped. Members who already qualify go straight to Trusted. |
| D75 | Staff keep a tracked level that applies again if they lose the role. Leaving a Community deletes the level, and rejoining starts at New. | This matches moderator appointments (D09). |
| D76 | Moderators and admins use a new Trust levels tab in Community moderation. It lists levels, filters by level, and opens a panel of requirements with the manual change and lock actions. | The switch and thresholds sit beside the approval settings, for Community admins only. |
| D77 | Ship as two stacked PRs above the moderation UI branch: 12/13 for the engine and 13/13 for the UI. Push to Ebrahim's fork without opening PRs. | Each stays below 1,000 changed lines, tests included (D04). |
| D78 | Weighted auto-hide is a per-Community switch, off by default. Community admins and global admins change it. | Moderators see it but cannot change it. |
| D79 | Auto-hide works only while trust levels are on. | The switch is disabled with a note while levels are off. |
| D80 | Each counted report adds the reporter's level weight. A post hides when the total reaches the threshold. | The threshold defaults to 6. Community admins set it from 3 to 30. Weights are in D116. Community staff count 3. |
| D81 | Only Spam and Abuse/inappropriate reports count. | Off-topic, AI-generated, Other, and automatic watched-word reports still reach the queue but never hide a post. |
| D82 | Reaching the threshold applies the existing Hide, never Delete spam. | The actor is System. History shows Auto Hide. The review stays Pending, marked Hidden automatically. |
| D83 | Posts by Community staff and global admins are never auto-hidden. | Reports on them still reach the queue. Regular and Leader authors are not exempt. |
| D84 | Weight comes from trust level only. | A Discourse-style reporter accuracy bonus is deferred. |
| D85 | On an auto-hidden post, Dismiss restores the post and closes the review. Hide and Uphold keep it hidden. Delete spam removes it as spam. | The decisions keep their current meaning on posts that are not auto-hidden. |
| D86 | An auto-hide does not count against the author's record. | Only a moderator's Hide, Uphold, or Delete spam counts. |
| D87 | Editing does not unhide an auto-hidden post. | The post stays hidden until a moderator decides. |
| D88 | The author gets an in-app notification when a post is auto-hidden. | It does not name the reporters. |
| D89 | Auto-hidden reviews sit first in the Pending queue with a Hidden automatically badge. | Moderators get no extra notification. |
| D90 | Only reports filed after the switch is turned on count. Each weight is fixed when the report is filed. | The running total is stored on the review. Reviews already pending start at 0. |
| D91 | A post never auto-hides again after a moderator dismisses its reports or restores it. | New reports still reach the queue. |
| D92 | Discussions auto-hide at the same threshold as replies. | Hiding a discussion hides its replies (D15). |
| D93 | The switch and threshold sit in Approval settings under the trust level settings. | Community admins only. |
| D94 | Turning trust levels off pauses auto-hide and keeps its setting. | Posts already auto-hidden stay hidden until a moderator decides. |
| D95 | Restoring an auto-hidden post from anywhere closes its review as Dismiss. | The restore reason becomes the note. D91 then applies. |
| D96 | The author is told when a moderator dismisses or restores an auto-hidden post. | No second notification when the post stays hidden. |
| D97 | A changed threshold applies from the next report. A moved post keeps its total and is checked against its new Community. | Pending reviews are not re-checked. |
| D98 | Weighted auto-hide ships as one PR after trust levels, whatever its size. | This overrides D04 for this PR. |
| D99 | A reporter whose level is not worked out yet is worked out when they report. | A locked level counts as that level. |
| D100 | An auto-hidden post reads "hidden after member reports and is waiting for review". | After a moderator keeps it hidden, it uses the usual wording. |
| D101 | Review detail shows the total against the threshold and each report's weight. | The queue keeps the Hidden automatically badge. |
| D102 | Weights are fixed. The threshold is the only setting. | |
| D103 | Trust levels mirror Discourse: 0 New, 1 Basic, 2 Member, 3 Regular, 4 Leader. | Supersedes D62's three levels. |
| D104 | Levels are site-wide, one per person. | Supersedes D62 and D63's per-Community levels. |
| D105 | Levels use discussions entered, visit days, reactions given and received, replies in distinct discussions, accepted posts, removals, and restrictions. | Reading time and posts read are not tracked. Supersedes D66. |
| D106 | Regular is rechecked nightly over a rolling window and can be lost after a grace period. New, Basic, and Member never drop by themselves. | Supersedes D69's "levels never drop automatically" for Regular. |
| D107 | Leader is granted only by hand. | |
| D108 | Keep manual change and lock with a reason, History entries, promotion notifications, My submissions progress, off by default, and the stored-level job design. | |
| D109 | The redesign replaces PRs 12 and 13 in place. | |
| D110 | Global admins turn levels on and edit every requirement in Site administration. | Supersedes D63 and D67's Community admin control. |
| D111 | Only global admins change or lock a level. Community moderators see levels read-only. | Supersedes D69's moderator control. |
| D112 | Removals and restrictions in any Community count toward Regular. | Supersedes D68. |
| D113 | While levels are on, a Community holds posts for approval from members below a chosen level: none, Basic, or Member. | Community admins choose. None is the default. Supersedes D64. |
| D114 | Community staff have a site-wide level and keep their exemptions inside their own Community. Global admins have no level. | Supersedes D62 and D75 for staff. |
| D115 | Invited Guests earn levels like members. | |
| D116 | New gets approval where required, the new-user limits, and report weight 1. Basic lifts the new-user limits, weight 1. Member doubles the posting-rate limits, weight 2. Regular skips the content caps, weight 3. Leader can close, reopen, pin, and move discussions, weight 3. | Leader does not edit other people's posts. See D128 for moves. |
| D117 | Basic needs 5 discussions entered, visits on 2 days, and 1 accepted post. | The accepted post stands in for reading time. |
| D118 | Member needs visits on 15 days, 1 reaction given, 1 received, replies in 3 discussions, and 20 discussions entered. | |
| D119 | Regular, over the last 100 days, needs visits on 50 days, replies in 10 discussions, 25% of new discussions entered up to 500, 30 reactions given, 20 received from at least 5 people, and at most 5 posts removed by moderators. It needs no ban, suspension, or silence in the last 6 months. | A Regular who falls short drops to Member after a 2-week grace period. |
| D120 | Global admins can edit every requirement within a fixed range. | |
| D121 | Auto-hide keeps its default threshold of 6 with the D116 weights. | |
| D122 | A visit day is recorded at most once per member per UTC day, when they use Gameplan. | |
| D123 | New to Basic and Basic to Member are checked on a new visit day and when a post is accepted. Regular is checked nightly. | |
| D124 | While levels are off, the first-N approval rule (D37) works as before. | |
| D125 | Turning levels on counts past visit days from posts, reactions, and discussion visits, and works out levels up to Member. | Nobody is notified. Regular comes from the nightly job. |
| D126 | The level list with change and lock lives in Site administration. Community moderators see levels read-only in the member list. | My submissions keeps the member's progress view. Supersedes D76. |
| D127 | Only the member, Community staff, and global admins see a level. | No badge on posts or profiles. Keeps D71. |
| D128 | Leader moves discussions only between Spaces of the same Community. Leader actions go to that Community's History. | |
| D129 | A member who drops from Regular to Member gets a notification. | Supersedes D73's "no notice when a level is lowered" for this case. |
| D130 | A manual change to Regular also starts the grace period. A lock keeps a level for good. | |
| D131 | The trust level engine and visit tracking are PR 12. The UI is PR 13. Weighted auto-hide is PR 14. Each is one PR whatever its size. | Supersedes D77. |
| D132 | Leader unlocks nothing beyond report weight 3. Every member who can see a Space keeps editing, closing, reopening, pinning, and moving its discussions. | Supersedes D116's Leader actions and D128. Confirmed November 12, 2026. |
| D133 | Level 2 is called Contributor, not Member. | "Member" already means someone who belongs to a Community or Space. Supersedes the level name in D103, D106, D113, D125 and D129. Confirmed November 19, 2026. |
| D134 | Global admins set the New and Basic posting limits on the trust levels page, as Discourse's `newuser_*` and `tl1_*` settings. New: 3 discussions and 10 replies on the first day, 3 consecutive replies in someone else's discussion until another person replies, and per post 2 links, 5 images or videos, 0 files and 2 mentions. Basic: 6 discussions and 30 replies on the first day. | Images, videos and audio share the media limit, as in Discourse. 0 means none allowed. The first-day counter carries over from New to Basic. The New limits stay editable while levels are off, because they still apply to Guests in public Spaces. Supersedes D116's fixed new-user limits. Confirmed November 20, 2026. |
| D135 | When limits overlap, exemptions come first: global admins, and Community staff in their own Communities, skip every limit. Every other limit that applies is checked on its own, and the strictest wins. No setting loosens another. | Covers the New limits, the site posting rate and content caps, and slow mode. The site caps still count videos as files. Basic's first-day quotas cannot be lower than New's. A held post is checked and counted when a moderator approves it, as before. Confirmed November 20, 2026. |
| D136 | A global admin switch on Posting rules, "Only trusted members manage other people's posts", is off by default. When on, for discussions, replies and polls: the author edits, retitles, moves, closes and reopens their own post. Regulars retitle and move any discussion. Leaders, Community staff and global admins also edit, close, reopen and pin any post, and reply in a closed discussion. | Follows Discourse's TL3 `edit_all_topic_groups` and TL4 group-moderator actions, except that authors may close their own discussions. Pages and tasks stay editable by every member. Delete rules do not change. With levels off, only authors, staff and admins act. Supersedes D132. Confirmed November 20, 2026. |
| D137 | A global admin switch on Posting rules, "Daily limits", is off by default. When on, each account can add 50 reactions, make 30 edits and submit 20 reports in any 24 hours, as Discourse's `max_likes_per_day`, `max_edits_per_day` and `max_flags_per_day`. Contributors get 1.5 times these, Regulars 2 and Leaders 3. | One multiplier per level covers all three, set on the Trust levels page from 1 to 5, and never lower than the level below. New, Basic, and everyone while levels are off get the base numbers. 0 turns one limit off. An edit is a saved change to the title or body of a discussion, reply or poll, your own or someone else's. Pages, tasks, drafts, closing, pinning and moving do not count. Removing a reaction gives nothing back. The 10 reports per hour stay, and the stricter limit wins. Exemptions follow D135. The error says when to try again. Confirmed November 23, 2026. |
| D138 | Global admins set a starting level for new accounts (default New) and for invited accounts (default Basic), as Discourse's `default_trust_level` and `default_invitee_trust_level`. Each is New, Basic or Contributor. | Invited means accepting a Gameplan invitation created the account. It is matched on the User's email field, so it survives random user IDs (frappe/frappe#47933). The starting level is a floor applied once, when a level is first worked out, and existing levels never change. A start above New adds a "Starting Level" entry to the account history, and the member gets no notification. Guests in public Spaces keep the New limits (D116). Confirmed November 23, 2026. |





D05–D07 were confirmed in the first answer accepting scope and assignment authority.
D08–D10 were confirmed in the next answer accepting private access, eligibility, and the first PR boundary.

## First-slice implementation notes

These describe the implementation. They are not additional product decisions confirmed through grilling.

- The appointment uses `GP Member.is_moderator` on a Community membership row.
- Assignment and removal use the existing Community member menu.
- `can_moderate_space()` combines existing Space access with Community moderator or admin authority.
- Removing or leaving the Community deletes the appointment with the membership row.
- Rejoining creates an ordinary membership and does not restore the appointment.
- A Community merge does not copy moderator appointments into the destination Community.
- Role display prioritizes Community Admin when a member also has a moderator appointment.
- Verification passed: 17 moderator tests, 28 existing Community tests, and one browser test.
- Verification used the new disposable site `moderation-test.localhost`. Existing sites were not migrated or reset.

Implementation: `gameplan/gameplan/doctype/gp_team/gp_team.py`, `gameplan/permissions.py`, and the Community member UI.
Tests: `gameplan/tests/features/test_moderators.py` and `frontend/cypress/e2e/communities/moderators.cy.ts`.

## Hide/Restore implementation notes

- These are implementation choices, not additional confirmed product decisions.
- Hide requires a reason of at most 500 characters. Restore needs no new reason.
- A restricted, immutable `GP Moderation Log` stores the original text, action, actor, time, and hide reason. Global admins can read the log; scoped moderators preview the current hidden body through the reply action.
- The reply row stores a placeholder while hidden. Ordinary saves cannot hide, restore, edit, or move a hidden reply.
- Repeated Hide or Restore requests are idempotent. Restoring does not send new mention notifications.
- Private attachments follow the hidden reply's permissions. A reply with public attachments must have those files made private before Hide succeeds; public static URLs cannot enforce reply permissions.
- Search excludes hidden reply results and disables shared-vocabulary spelling corrections because that vocabulary retains removed words.
- This first slice covered discussion replies. D15–D20 extend the same PR to complete T27.
- Combined verification: 140 backend tests, two browser tests, Ruff, Prettier, and a production frontend build passed on 2026-10-17.

## T27 implementation notes

- Discussion and reply Hide/Restore share one implementation. Delete spam records a separate, reversible state.
- Removal stores a placeholder on the live row and preserves the original in restricted moderation history.
- Discussion removal protects replies, polls, revisions, search results, and attachments through the parent discussion.
- Removed content has a paginated moderator view. Private-Space access still applies to each result and action.
- Community bans use immutable Ban/Unban history, independent of membership. Community staff must lose their role before a ban.
- Server checks cover content writes, reactions, votes, moves, invitations, and attached uploads. Banned readers retain access.
- The current user's ban list drives the read-only UI. A user-scoped realtime event refreshes that list after a ban changes.
- Frappe's supported File controller override applies the moderation policy to downloads, ZIP reads, and file mutations, including uploader/share access.
- Public attachments must become private before removal. Existing independent copies and previously downloaded bytes remain outside removal.
- Embedded polls follow their reply's removal state for reads, lists, voting, public HTML, and private attachments. Explicit poll shares must be removed before moderation; removed polls cannot receive new shares.
- Discussion removal and restoration notify affected users' other tabs after commit, including read notification lists whose unread count stays unchanged.
- Restoration preserves descendants, closed/pinned state, and existing notification records. It queues reply reindexing without new mention notifications.
- Reports, trust levels, automatic filtering, bulk actions, moderation history UI, and migration remain separate tasks.

## Decisions still open

Plan these when their implementation slice is next. Roadmap recommendations do not settle them.

- Whether a Community can opt into forum-specific rules. Editing rights are settled below: authors keep their rights and moderators do not edit other people's posts.
- Appointing moderators for individual Spaces or groups (deferred by D05).
- The later enhancements in the roadmap: automatic silencing, AI spam detection, advanced regex rules, and assigning or claiming review items.
- Migration from Discourse (deferred by D02).

Trust levels were settled on November 6, 2026 (D62 to D77) and redesigned to mirror Discourse on November 12, 2026 (D103 to D132). The spec is `prd/trust-levels.md`. Weighted auto-hide was settled on November 12, 2026 (D78 to D102).

Silence, flood limits, automatic slow-mode expiry, and author-wide cleanup with undo were settled on November 4 and 5, 2026. See the sections below.

## Keeping this log current

Add confirmed decisions after each planning round.
Record later changes against the original decision ID with the date and replacement decision.
Keep unresolved questions and implementation choices distinct from confirmed product decisions.

## T16 implementation notes

- GP Review groups reports by discussion/reply and records one immutable resolution. GP Report preserves each reporter's original evidence and note.
- Submission is session-bound, deduplicated, and limited to 10 reports per rolling hour across the site. Indexed locking reads serialize account quotas and target review decisions.
- Queue and evidence access follow current Community/Space permissions. Pages contain at most 40 reviews/reports, and each response includes only one selected evidence body.
- Resolving a review checks the content version and current scope before applying existing Hide/Delete spam actions. Dismiss and Uphold preserve content state. Conflicting decisions require refresh.
- The UI includes report dialogs, Pending/Resolved queues, current author/content, reported versions, and a link to the full discussion. No automatic hiding, banning, notifications, or trust weighting is added.
- Fresh installation, migration, 71 backend tests, and eight browser tests passed. Four MariaDB concurrency tests are included but skipped on the local SQLite site; they require MariaDB CI.

## Review integrity implementation notes

- These are implementation choices that enforce the existing ban and review rules.
- A Community ban also blocks Space management, including moves, merges, and permanent deletion. Reading and management elsewhere remain available.
- Pending reports block permanent deletion of their target, including parent cascades, and moving replies outside discussions. Resolve the reports before either operation.
- Review versions include embedded poll questions, options, and voting settings. Poll votes do not invalidate a content review.
## T29 implementation notes

- The accepted first-N policy is implemented with separate restricted GP Submission records and durable per-user/Community GP Approval Counter records.
- Existing-contributor credit is initialized lazily from current published discussions/replies on the first eligibility check. Credit earned afterward is retained across content removal and policy changes.
- First-release choices: immutable submitted snapshots, author withdrawal, required rejection feedback up to 500 characters, optional approval feedback, and at most five pending submissions per account in one Community.
- Source drafts are removed only after the snapshot and referenced private attachments have been preserved. Approving creates the published record under its original author and records the reviewer separately.
- Raw document creation is rejected when approval is required. Draft and scheduled publication enter the queue; the normal composer uses the same server rule.
- Individual Space policies, edits to already-published posts, trust promotion, bulk approval, automatic filtering, and migration are separate work.
- Submission destination IDs do not create deletion-blocking links. Removed targets leave restricted records. Deleting a Community or account clears its approval progress.

## T26 implementation notes

- Community moderation has a History tab and post-menu links, with target-type and exact post/user filters.
- A scoped read-only endpoint returns action metadata in deterministic pages of 40 records. It never returns stored bodies or original titles.
- User filtering covers Community Ban/Unban history. Discussion/reply history uses the target's current Space permissions, including after moves.
- Missing targets remain in restricted log storage and do not consume Community history pages. Existing raw-log permissions remain unchanged.
- Verified on the disposable site: 68 backend tests, seven browser tests, formatting, lint, and frontend build.
## T25 implementation notes

- Bulk review reuses T16's Pending queue and four decisions. Moderators select up to 50 reviews across pages, inspect current excerpts and reason counts, and apply one shared note. Full review opens the existing evidence dialog.
- Preview checks current Community and private-Space access without holding write locks across the batch. It returns no evidence or reporter identities.
- Each decision uses a separate request through the existing resolver. Permissions, current content, removal state, and review status are checked again. Successful decisions remain committed when another item fails.
- The dialog shows progress and per-item results. Failed items require selection and a fresh preview before retry. Leaving the page stops unsent requests; there is no background resume. An in-flight decision can still finish.
- Verification passed: seven bulk-review backend tests, 12 existing reporting tests, three bulk-review browser tests, four existing reporting browser tests, formatting/lint, and the frontend build. Local verification uses the disposable SQLite site; MariaDB concurrency remains covered by the existing CI suite.

## T18 implementation notes

- Slow mode is stored per discussion. A restricted per-user/discussion record retains the latest accepted reply time, including while slow mode is off.
- Existing stored replies and submissions seed missing clocks, including before a reply is deleted. Earlier permanently deleted content is not reconstructed.
- Account and discussion locks serialize submissions. The server applies the same check to direct reply creation and held submissions.
- Publishing an approved submission skips a second charge. Invalid submissions roll back their clock updates with the request.
- The existing moderation history records setting transitions and required reasons. Generic discussion saves cannot change the protected setting.
- The new branch includes all six moderation PRs. Combining history, reports, and approvals preserves all moderation-page tabs.
- Verification passed: nine slow-mode tests on SQLite and MariaDB, a MariaDB concurrency test, 22 browser tests, focused existing moderation suites, lint, and a production build.

## Watched-word implementation notes

- Reuse Frappe File uploads and CSV parsing/export, with frappe-ui upload and dialog controls.
- Store rules in restricted GP Watched Word records. Keep proposed edits in existing GP Submission records.
- Review access follows the target's current Community and Space. Removed and archived posts cannot queue edits.
- Censor post text at response boundaries and search, revision, SEO, and digest output. Keep code and URL destinations unchanged.
- Named document/list APIs return censored content. Raw framework export, print, scalar, and grouped post queries are restricted while censor rules exist.
- This extends T29's first release to proposed edits. Migration remains a later workstream.

- Verification: 17 watched-word tests, 136 existing backend checks, and 26 browser tests passed. Migration, build, and lint passed.
- The existing linked-user projection test still fails locally because Frappe returns an `api_key: null` field. This failure was reproduced before this feature.

- Backported forum integration fixes: edit saves use the draft API return value across both draft implementations. Censor also covers notification messages and email descriptions. Verified with 18 watched-word tests, 27 digest tests, and six browser tests on a fresh standalone site.
## Forum-scale moderation and review usability — November 2

Confirmed by Ebrahim:
- Design all moderation features for a forum with millions of discussions. Bound list responses and batch permission/scope reads.
- Put moderation in the app sidebar, with access across the user's moderated Communities. Remove the Community feed button.
- Keep the reporter's reason and note visible beside scrolling post content. Load historical reported bodies only when opened.
- Improve moderation layout and dark-mode contrast using Frappe UI patterns.
- Removed content must not accept reactions, including reactions by staff viewing originals.
- Apply shared fixes to source feature branches and the combined forum branch.

## Timed restrictions — November 3, 2026

Confirmed by Ebrahim after grilling:
- Extend Community bans with optional expiry. Preserve reading, membership, and leave/rejoin protection.
- Global admins may suspend an entire account across all Frappe apps on the site, including sessions and API access.
- Presets: 1 hour, 1 day (24 hours), 1 week (168 hours), 30 days (720 hours), indefinite, or a custom timezone-labeled datetime. Each expiry represents one absolute instant and displays locally.
- Retain Community staff protections. Global admin roles must be removed before site suspension. Never permit self-suspension or restriction of Administrator.
- Require reasons for impose/change/lift. Record actor, time, old/new expiry. Show reason/expiry to the subject, not other ordinary users.
- Global-only Account suspensions view has no Community filter. Community bans remain in their existing tab.
- Email on impose/change/manual lift. Delivery failure cannot undo the restriction. No automatic expiry email.
- Preserve existing published content and pending submissions; staff can still review them.
- Expiry takes effect on the next access check, without cron. Independently disabled accounts stay disabled.
- Record automatic expiry once, attributed to the system, with the actual deadline even when recording happens later.
- Existing bans remain indefinite. Forum-scale operation and timezone correctness are required.

Implementation choice: store indexed current restriction state separately from immutable action history and from User.enabled. Auth hooks check deadlines; bounded cleanup records expiries afterward.

- PR timing: push this feature and integrate it into `forum-features`. Do not open a draft PR yet; Ebrahim will open the watched-words PR first.

## Moderation navigation — November 4, 2026

Confirmed by Ebrahim:
- Reuse the existing Frappe UI sidebar components in the shell sidebar position, at full viewport height.
- Keep the standard page header over the content area.
- Put Account suspensions under Site administration in the sidebar, visible only to global admins. Remove the separate scope switcher.
- Open Approvals by default. Preserve explicit section links.

## Site-wide posting limits — November 4, 2026

Confirmed by Ebrahim, rounds 1–2:
- Use separate per-account discussion and reply limits across all Communities.
- Count accepted pending submissions once. Failed submissions consume nothing. Deletion or withdrawal does not refund an allowance.
- Global admins manage the site-wide policy. Only global admins bypass posting limits. Community staff follow the ordinary posting policy.
- Support rolling one-hour and 24-hour windows. Suggested settings: 5 discussions/hour, 20 discussions/24 hours, 30 replies/hour, and 200 replies/24 hours.
- Start disabled on existing sites. Prefill suggested values and allow each limit to be disabled. Retain the preceding 24 hours of activity while disabled, so policy changes do not reset allowances.
- Preserve drafts when a limit is reached. Show the applicable limit and a countdown. Combine posting and slow-mode waits, and enforce every applicable limit on the server.
- Implement posting rates first. Link, media, and mention caps belong in the next PR.

Confirmed by Ebrahim, round 3:
- Count only new forum discussions and discussion replies. Embedded polls consume no extra allowance. Exclude task comments, edits, reactions, votes, and draft autosaves. Keep report limits separate.
- Check scheduled discussions at publication time. Scheduling reserves no allowance. If a limit blocks publication, retain the draft and clear its schedule. Show that the author must reschedule it.

Ebrahim confirmed implementation, testing, pushing the feature branch, and integration into `forum-features`. Existing newcomer restrictions remain in force.

Implementation notes:
- Store accepted submissions in a private ledger with account/kind/time and expiry indexes. UTC timestamps keep elapsed windows independent of time zones and DST.
- Retain one day of events and prune old rows in batches of 10,000. Tracking starts after deployment; do not scan historic forum content during migration.
- Serialize writes with the existing account lock. Each quota read returns at most the largest configured allowance, capped at 10,000.
- Apply document hooks to direct writes, and the same accounting to held submissions. Approval publication skips a second charge.
- Use Moderation > Site administration > Posting limits for global admins. Keep the longest applicable posting/slow-mode wait visible in the reply composer.

- UI placement correction: Ebrahim requested Posting limits in Moderation, alongside Account suspensions. Remove its general Settings tab.

## Per-post content caps — November 5, 2026

Confirmed by Ebrahim, rounds 1–3:
- Build content caps after site-wide posting limits, as the second part of plan item 12a.
- Apply caps to every forum poster across all Communities, Members and Guests alike. Keep the stricter public-only Guest caps from public access.
- Cap links, images, files and videos, and mentions separately. Count them as the public-access Guest caps already do.
- Check caps on new posts and on edits that change content.
- Exempt global admins. Exempt Community moderators and admins only in the Communities they staff.
- Suggest 20 links, 20 images, 10 files or videos, and 10 mentions per post. Zero removes a cap.
- Use a separate Enable content caps switch, off on existing sites.
- Put the caps in the Posting limits page and in `GP Posting Settings`.
- Refuse an over-cap post on the server with a message that names the cap. Keep the draft. Add no live counter in the composer.

Implementation notes:
- The watched-word block check already runs on direct saves, held submissions, and approval-queue edits, with the Community staff exemption. Content caps run from the same check.
- An approval publishes as the approving staff member, so publication does not check caps again.
- A patch stores the suggested cap values on sites that installed `GP Posting Settings` before the cap fields existed.

## Silence, editing, author cleanup, and slow-mode expiry — November 5, 2026

Confirmed by Ebrahim, rounds 1–2:
- Silence blocks participation in every Community. The person can still sign in, read, and receive notifications. It blocks the same actions as a Community ban, including reports.
- Only global admins can silence. Account suspensions becomes Account restrictions, and its dialog offers Silence or Suspend with one short line explaining the difference. A person has at most one site restriction. Changing its kind replaces it.
- Silence follows the suspension rules: a reason is required, global admins, Administrator, and the actor cannot be silenced, Community staff must lose their staff role first, and the person receives an email with the reason and expiry.
- Community moderators do not edit other people's posts. Authors keep their current editing rights. This closes plan item 01b without code.
- Author cleanup removes a person's published discussions and replies with Delete spam and rejects their pending submissions, with one required reason. Community moderators clean up in their Community. Global admins can also clean up across all Communities.
- Ban and Silence dialogs offer "Also remove all their posts". A standalone Remove all posts action is also available in Community moderation.
- History shows each cleanup with Undo cleanup. Undo restores only the posts that cleanup removed and that are still removed. Rejected submissions stay rejected.
- Slow mode can end automatically with the ban duration presets, or stay until turned off. The slow-mode notice shows when it ends, and history records the automatic end once.

Implementation notes:
- Silence is stored in the site row of `GP User Restriction` with `kind = Silence`. The Community ban check treats an active site silence as a ban in every Community, so every existing participation check applies it.
- The frontend receives a site silence as a ban row with an empty Community.
- Only a suspension blocks sign-in, ends sessions, and disconnects realtime.

## Moderation activity badges — November 20, 2026

Confirmed by Jeesha; not yet reviewed by Ebrahim:
- The Moderation tabs show what needs attention. Approvals and Reports show the number still pending. Removed content, Community bans and History show a dot when someone else changed them since you last opened that tab. Watched words shows nothing.
- Opening a tab clears its dot. Pending counts clear only when the queue is empty.
- The Moderation icon in the app rail shows a dot, never a number, when any Community you moderate has something pending or new.

Implementation notes:
- `gameplan.moderation_activity.activity` returns the counts and dots for one Community, or one attention flag across every Community the caller moderates. `mark_seen` records when a tab was opened.
- "Last opened" is stored per user with Frappe user defaults, so it follows the person across devices without a new doctype.
- Activity is read from `GP Moderation Log`, using the same Community scope as History.

## Moderation inbox and decision history — December 2, 2026

Confirmed by Jeesha; not yet reviewed by Ebrahim:
- Approvals and Reports merge into one Needs review section with an Approvals / Reports switch. It lists pending items only. Sort and Approval settings sit at the right of the switch row.
- Needs review keeps the page width cap. A row opens the review in the existing dialog. Deciding moves to the next pending item.
- Rejecting a submission needs feedback for the author. Approving does not.
- The report decision is a dropdown with a one-line description per option. On an automatically hidden post, Dismiss reads "Dismiss and restore".
- Reports can be selected in bulk by clicking the avatar strip. Once anything is selected, clicking a row selects it too. Approvals get bulk selection later.
- Removed content, Community bans and Watched words merge into one Removed & banned section with Removed posts, Banned members and Watched words tabs. A Show dropdown picks Discussions or Replies for removed posts. Adding a watched word opens a dialog.
- The Community picker moves from the sidebar to the top right of the page header.
- History keeps every decision that used to live in the Approved, Rejected, Withdrawn and Resolved tabs. It gets separate Approvals and Reports filters next to All, Discussions, Replies and Users.
- A report decision that also hides, removes or restores the post is one History row, not two.
- A History row for an approval or report decision opens the same read-only review the old Approved, Rejected, Withdrawn and Resolved tabs showed.
- Moderators of more than one Community get All communities at the top of the Community picker. It works in Needs review and History only. Rows show their Community. Removed & banned, Approval settings, the auto-hide line and bulk report selection stay per Community, so they are hidden under All.
- History phone layout shows its filters as a Show dropdown.

Implementation notes:
- Approval and report decisions are written to `GP Moderation Log` with new `submission` and `review` links and the actions Approve, Reject, Withdraw, Dismiss and Uphold. `GP Submission` and `GP Review` still hold the current state.
- When a report decision already wrote a Hide, Delete Spam or Restore log, that log is tagged with the review instead of adding a second row.
- The patch `backfill_decisions` writes logs for past decisions with their original moderator and time, and tags matching removal logs within ten seconds of a past report decision.
- Decisions by other moderators light the History dot, because the dot uses the same scope as History.
- `all_communities` on the queue, History and activity endpoints combines every Community the caller moderates. The frontend keeps `*` in the URL for it, because Community names are set by hand and no name is safe to reserve.

