---
description: Rules for keeping the in-app Help menu up to date. Apply when creating, editing, or reviewing page templates, routes, import rules, account or ledger behaviour, or anything else a user sees or does.
applyTo: "src/otm/web/**,sql/**,src/otm/importing/**,src/otm/config/**,template/**"
---

# On The Money — Help Menu Rules

The **Help** menu explains how to use the app. Topics are listed in `src/otm/web/help_topics.py` (`TOPICS`) and rendered from `src/otm/web/templates/help/<slug>.html`, each extending `help/_layout.html`.

## Keep Help in Step With Every Change

With every change that adds, removes or alters something a user sees or does, update the affected help topics **in the same change**:

- pages, menu items, buttons and routes
- import rule types and how rules match
- which accounts a bank transaction may be linked to, and how entries post
- balance sheet, chart of accounts and journal entry behaviour
- importing, setup, default accounts and the Rules and Tools menu actions

A change is incomplete if the help still describes the old behaviour or omits the new behaviour. Name the help topics you updated in the summary. Purely internal changes (refactors, internal SQL helpers, deploy tooling) are exempt; say so in the summary.

## Style

- Short, **contrived worked examples** (made-up names and amounts, small debit/credit tables) rather than long explanations.
- Assume the reader knows basic finance (debits, credits, a balance sheet).
- Verify each example against the real behaviour: menu names, button labels, which accounts are allowed, how the entry posts.
- Use the shared CSS: `card help-example` for an example, plain tables, no inline styles or hard-coded colours. Link to other topics with `url_for('help_topic_page', slug='...')`.

## Adding, Renaming or Removing a Topic

1. Create or edit `templates/help/<slug>.html` (extend `help/_layout.html`, fill `help_content`).
2. Add, rename or remove the entry in `TOPICS` in `help_topics.py`. The Help menu and the index are generated from it.
3. Update the topic list in the help section of `tests/test-api.ps1`, and fix any help links that pointed at a renamed or removed topic.
4. Update the Help line in the route list in `README.md` if the slugs change.
