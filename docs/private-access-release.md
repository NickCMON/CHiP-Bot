# R42 private access release checklist

## Access policy

- Cookie is public membership; verified Cookie Monsters membership is assigned by leadership, not by self-declaration.
- A member selects one public language. R42 members receive its corresponding private language role. Legion requires R42 membership plus the Cookie Legion role; languages outside English, Spanish and Portuguese fall back to English for Legion.
- Removing the verified membership role triggers removal of dependent private language roles. A 15-minute reconciliation repairs missed events while CHiP is online.
- Discord role overrides are additive, not an AND expression. Removing the base membership role alone does not guarantee instant revocation. During outages, moderation actions, or API failures, staff must remove the corresponding private language roles immediately. Administrators bypass channel overwrites.
- Staff must verify membership before granting regional access. Never assign private language roles manually to an unverified member.
- CHiP's AI chat (including /chip chat) is disabled in the new private translation networks. Private messages bypass optional OpenAI slang clarification but still go to Microsoft Azure Translator. Do not post sensitive personal information, credentials, or secrets.
- Existing public translation groups, Council, English SvS, and BiSCUiT are outside this change.

## Data inventory verified from CHiP source

| Store / processor | Data and retention behavior observed |
| --- | --- |
| SQLite message_links | Message and channel IDs, group ID, language, original flag, author ID and creation time. Removed when original-message deletion is processed. No general time-based expiry observed. |
| SQLite reaction_sources | Message/group IDs, reacting user ID and emoji. Removed by reaction removal or link-group deletion. |
| SQLite chip_chat_history | Guild/user IDs, prompt and reply text, timestamps. Keeps the latest 10 messages per member by default. /chip reset deletes that member's local history. No time-based expiry observed. |
| SQLite terra_usage | AI request/source IDs, usage, estimated cost, request kind and date. No general time-based expiry observed. |
| SQLite bot_settings | Operational settings and update timestamps. |
| SQLite legacy contest tables | Historical contest data, votes, manager IDs, entries, reminder subscriptions; historical records retained. Contest operation moved to BiSCUiT. |
| Azure Translator | Receives text for translation, including private-channel text and bot-authored localized notices. Actual provider retention depends on service configuration and applicable terms. |
| OpenAI | Receives enabled AI chat prompts/context and eligible public Spanish clarification text. New confidential network AI chat and slang clarification are disabled. |
| Discord / Railway | Discord stores messages and account data; Railway hosts bot and persistent SQLite volume/logs. Provider-side and backup retention not independently verified. |

This is a source-code inventory, not a full privacy compliance audit. Do not claim automatic expiration or comprehensive erasure. Before use, update the published privacy notice to name Azure Translator and explain the actual scope of /chip reset. Review provider settings, logs, backups, remaining historical data, retention periods, and data request procedures separately. BiSCUiT's data handling is not audited here.

## Staged rollout

1. Confirm all checks pass on latest PR commit. Confirm bot hierarchy, Administrator, member and message intents (owner has confirmed these).
2. Confirm private channel overrides: everyone denied; only corresponding private language role and approved bots/admins allowed. No broad base-role view allow.
3. Merge only with owner approval. Check Railway startup logs and verify one active instance, no repeated role or permission errors.
4. In a restricted test channel run !onboardingpanel. Use non-administrator test members and synthetic messages only. Verify screening, visitor role, selected language, flavor selection, manual verification, R42 translation, Legion eligibility, language changes, removal of Legion, removal of R42, and cross-network isolation. Test edits, deletes, reactions, and restart reconciliation. Verify actual channel visibility, not just role names.
5. Verify public translation and Hero Library regression behavior. Do not use real confidential content until all tests pass.
6. Post the panel in the intended onboarding channel after successful tests.

## Rollback

Stop confidential translation use immediately if unexpected visibility or routing occurs. Remove stale private roles and correct Discord permission overrides; stopping the bot alone does not revoke access. Redeploy the previous known-good commit through Railway or revert the merge. Role changes already made in Discord must be reviewed manually. Keep SQLite history intact unless deletion is specifically authorized. Do not expose tokens or secrets in logs or support requests.
