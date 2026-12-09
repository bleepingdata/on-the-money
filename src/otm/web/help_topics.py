"""
Module: otm.web.help_topics
Purpose: The list of help topics shown by the Help menu and the Help page.

Each topic is rendered from the template ``help/<slug>.html``. Add a topic here and create its template;
the nav menu and the Help index pick it up. Help is kept in step with the app: change the topic
whenever the behaviour it describes changes (see CLAUDE.md, rule 8).
"""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class HelpTopic:
    """
    One help page.

    Attributes:
        slug: URL part and template name, e.g. 'journal-entries'.
        title: Menu and page title.
        summary: One line shown on the Help index and under the page title.

    Example:
        >>> HelpTopic('journal-entries', 'Journal entries', 'Post a manual entry.').slug
        'journal-entries'
    """
    slug: str
    title: str
    summary: str


TOPICS: tuple[HelpTopic, ...] = (
    HelpTopic('getting-started', 'Getting started',
              'How a bank transaction becomes a ledger entry and shows up on the balance sheet.'),
    HelpTopic('bank-transactions', 'Bank accounts and transactions',
              'Read an account, search for a transaction, choose the account a transaction posts to, handle transfers, and link their two sides.'),
    HelpTopic('import-rules', 'Import rules',
              'Categorise transactions automatically: expense, income and asset purchase rules.'),
    HelpTopic('assets', 'Buying and selling assets',
              'Post a share purchase or sale so it stays on the balance sheet instead of becoming an expense.'),
    HelpTopic('journal-entries', 'Journal entries',
              'Post manual entries, such as revaluing an asset, and delete them again.'),
    HelpTopic('house-and-mortgage', 'House purchase and mortgage',
              'Record a deposit, settlement, mortgage payments split into principal and interest, and check the balance.'),
    HelpTopic('mortgage-transfer', 'Moving a mortgage to another bank',
              'Move the debt from one bank\'s mortgage account to another\'s without touching equity or expenses.'),
    HelpTopic('credit-cards', 'Credit cards',
              'Add a card, import its statements, pay it from your cheque account, categorise fees and check the amount owing.'),
    HelpTopic('chart-and-balance-sheet', 'Chart of accounts and balance sheet',
              'Add accounts, read debit and credit balances, and check the balance sheet.'),
    HelpTopic('net-worth', 'Net worth',
              'What you own less what you owe today (the Summary page) or at the end of any month with history.'),
    HelpTopic('net-worth-trend', 'Net worth - last 12 months',
              'A chart of your net worth at the end of each of the last 12 months.'),
    HelpTopic('profit-and-loss', 'Profit and loss',
              'Income less expenses for a month, year to date or a whole year.'),
    HelpTopic('setup-and-tools', 'Setup and tools',
              'Add or edit bank accounts, choose the system accounts, edit the lookup tables, and run the rules, population and import.'),
)


def find(slug: str) -> Optional[HelpTopic]:
    """
    Looks a help topic up by its slug.

    Args:
        slug: The URL part of the topic.

    Returns:
        The topic, or None when there is no such topic.

    Raises:
        None

    Example:
        >>> find('import-rules').title
        'Import rules'
    """
    return next((topic for topic in TOPICS if topic.slug == slug), None)
