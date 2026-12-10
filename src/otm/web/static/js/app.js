// Shared browser helpers for every On The Money page.
(function () {
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.content : '';

    const plainAmount = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const MIN_COLUMN_WIDTH = 40;
    const MIN_WRAPPER_HEIGHT = 200;

    // Amount without a currency symbol; negatives get a leading minus, e.g. -1.50
    function formatAmount(value) {
        return plainAmount.format(value);
    }

    // Ledger amount (debits minus credits) as Dr/Cr, e.g. Dr 100.00 or Cr 25.00; zero has no side
    function formatDrCr(value) {
        if (value === 0) return plainAmount.format(0);
        return (value > 0 ? 'Dr ' : 'Cr ') + plainAmount.format(Math.abs(value));
    }

    // Add the CSRF header to requests that change data
    function csrfHeaders(extra) {
        return Object.assign({ 'X-CSRF-Token': csrfToken }, extra || {});
    }

    async function fetchJson(url) {
        const response = await fetch(url);
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || response.statusText);
        return data;
    }

    // POST a JSON body and return the parsed reply; throws with the server's error message on failure
    async function postJson(url, payload) {
        const response = await fetch(url, {
            method: 'POST',
            headers: csrfHeaders({ 'Content-Type': 'application/json' }),
            body: payload === undefined ? undefined : JSON.stringify(payload)
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || response.statusText);
        return data;
    }

    // The description of the account chosen in Setup > System accounts for a role (for example 'cash_in_transit'),
    // or null when none is chosen yet. Used to preselect it in drop-downs.
    async function systemAccountDescription(role) {
        const accounts = await fetchJson('/accounts/books/system-accounts');
        const match = accounts.find(account => account.role === role);
        return match ? match.account_description : null;
    }

    // Creates an expense, income, asset-purchase, transfer-in or transfer-out import rule; used by the Add rule pages and the bank transactions page.
    // kind is 'expense', 'income', 'asset-purchase', 'transfer-in' or 'transfer-out'; payload holds the stored procedure's fields
    // (s_expense_account, s_income_account, s_purchased_asset_account or s_cash_in_transit_account, s_cash_account, s_details, ...).
    function saveImportRule(kind, payload) {
        return postJson('/rules/' + kind, payload);
    }

    // Replaces the rule with this id (PUT /rules/<id>); the payload is the same as for saveImportRule
    async function updateImportRule(ruleId, payload) {
        const response = await fetch('/rules/' + ruleId, {
            method: 'PUT',
            headers: csrfHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify(payload)
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || response.statusText);
        return data;
    }

    // Fixes the column widths of a .table--resizable table at their stylesheet defaults and adds a drag handle
    // to each header so a column can be widened to read cut-off text. Call once the table is visible.
    function makeColumnsResizable(table) {
        if (table.dataset.resizable) return;
        table.dataset.resizable = 'true';
        const headers = Array.from(table.querySelectorAll('thead th'));
        // A table this narrow shrinks to its columns' stylesheet widths instead of stretching them to fill the window
        table.style.width = '1px';
        const widths = headers.map(th => th.getBoundingClientRect().width);
        headers.forEach((th, index) => { th.style.width = widths[index] + 'px'; });
        const setTableWidth = () => {
            table.style.width = headers.reduce((sum, th) => sum + parseFloat(th.style.width), 0) + 'px';
        };
        setTableWidth();

        headers.forEach(th => {
            const handle = document.createElement('span');
            handle.className = 'col-resizer';
            handle.setAttribute('role', 'separator');
            handle.title = 'Drag to resize the column';
            handle.addEventListener('pointerdown', event => {
                event.preventDefault();
                const startX = event.clientX;
                const startWidth = parseFloat(th.style.width);
                handle.setPointerCapture(event.pointerId);
                const onMove = moveEvent => {
                    th.style.width = Math.max(MIN_COLUMN_WIDTH, startWidth + moveEvent.clientX - startX) + 'px';
                    setTableWidth();
                };
                const onUp = () => {
                    handle.removeEventListener('pointermove', onMove);
                    handle.removeEventListener('pointerup', onUp);
                    handle.removeEventListener('pointercancel', onUp);
                };
                handle.addEventListener('pointermove', onMove);
                handle.addEventListener('pointerup', onUp);
                handle.addEventListener('pointercancel', onUp);
            });
            // Clicks on the handle must not reach the header (e.g. for sorting)
            handle.addEventListener('click', event => event.stopPropagation());
            th.appendChild(handle);
        });
    }

    // Sizes a .table-wrapper to the space left in the window, so the table scrolls inside it and its horizontal
    // scroll bar sits at the bottom of the screen instead of below the last row. Call again when the layout above changes.
    function fitToViewport(wrapper) {
        const bottomGap = 16;
        const available = window.innerHeight - wrapper.getBoundingClientRect().top - bottomGap;
        wrapper.style.maxHeight = Math.max(available, MIN_WRAPPER_HEIGHT) + 'px';
    }

    // Show a message in a status element, styled by kind ('success', 'error' or '')
    function setStatus(element, message, kind) {
        element.textContent = message;
        element.className = kind ? 'status status--' + kind : 'status';
    }

    async function logout() {
        const response = await fetch('/logout', { method: 'POST', headers: csrfHeaders() });
        if (response.ok) window.location.assign('/login');
    }

    // Closes every open dropdown, including a submenu and the menu holding it
    function closeMenus() {
        document.querySelectorAll('.nav-menu[open]').forEach(menu => menu.removeAttribute('open'));
    }

    async function runMonthlyPopulation(button) {
        const status = document.getElementById('globalStatus');
        closeMenus();
        button.disabled = true;
        setStatus(status, 'Running monthly population...', '');
        try {
            const response = await fetch('/summary/populate', { method: 'PUT', headers: csrfHeaders() });
            const text = await response.text();
            setStatus(status, response.ok ? text : 'Error: ' + text, response.ok ? 'success' : 'error');
        } catch (err) {
            setStatus(status, 'Network Error: ' + err.message, 'error');
        } finally {
            button.disabled = false;
        }
    }

    // Re-run the import rules over imported transactions; accounts linked by hand are always kept
    async function runRules(button) {
        const status = document.getElementById('globalStatus');
        closeMenus();
        button.disabled = true;
        setStatus(status, 'Running import rules...', '');
        try {
            const response = await fetch('/rules/apply', { method: 'POST', headers: csrfHeaders() });
            const data = await response.json();
            if (response.ok) {
                setStatus(status, data.message + '. Run the monthly population to refresh the reports.', 'success');
                // Lets the page showing transactions or balances reload them
                document.dispatchEvent(new CustomEvent('otm:data-changed'));
            } else {
                setStatus(status, 'Error: ' + data.error, 'error');
            }
        } catch (err) {
            setStatus(status, 'Network Error: ' + err.message, 'error');
        } finally {
            button.disabled = false;
        }
    }

    // Links the transfers between the user's own accounts that match without guessing, posting uncategorised sides to Cash in Transit; see POST /accounts/bank/transactions/transfer-links/auto
    async function autoLinkTransfers(button) {
        const status = document.getElementById('globalStatus');
        closeMenus();
        button.disabled = true;
        setStatus(status, 'Linking matching transfers...', '');
        try {
            const data = await postJson('/accounts/bank/transactions/transfer-links/auto');
            setStatus(status, data.message + '. Transactions with more than one possible match are left to link by hand.', 'success');
            document.dispatchEvent(new CustomEvent('otm:data-changed'));
        } catch (err) {
            setStatus(status, 'Error: ' + err.message, 'error');
        } finally {
            button.disabled = false;
        }
    }

    // The fields the bank file may supply, in reading order. Which are filled depends on the file format
    // (OFX gives name and memo; ANZ Excel gives details, particulars, code and reference), so only filled ones are shown.
    const DESCRIPTION_FIELDS = [
        { key: 'details', label: 'Details' },
        { key: 'particulars', label: 'Particulars' },
        { key: 'code', label: 'Code' },
        { key: 'reference', label: 'Reference' },
        { key: 'ofx_name', label: 'OFX Name' },
        { key: 'ofx_memo', label: 'OFX Memo' },
        { key: 'other_party_bank_account_number', label: 'Other Party Acct' }
    ];

    // One description for a bank transaction: the filled fields joined together, and a tooltip naming each field.
    // The type (e.g. "debit") is only the text when nothing else is filled, as it is the same on most rows.
    function describeTransaction(tx) {
        const present = value => typeof value === 'string' && value.trim() !== '';
        const parts = DESCRIPTION_FIELDS.filter(field => present(tx[field.key]));
        const tooltipFields = present(tx.transaction_type) ? [{ key: 'transaction_type', label: 'Type' }, ...parts] : parts;
        const values = [...new Set(parts.map(field => tx[field.key].trim()))];
        return {
            text: values.length > 0 ? values.join(' \u00b7 ') : (present(tx.transaction_type) ? tx.transaction_type : ''),
            tooltip: tooltipFields.map(field => `${field.label}: ${tx[field.key]}`).join('\n')
        };
    }

    // Points a "Back to ..." link at the page the user came from, named after its menu entry, so the link follows
    // the user's route (for example Bank accounts summary > an account). The link keeps its own address and text
    // when there is no referrer, it is another site or a page without a menu entry.
    function setBackLink(link) {
        if (!document.referrer) return;
        let from;
        try {
            from = new URL(document.referrer);
        } catch (e) {
            return;
        }
        if (from.origin !== window.location.origin || from.pathname === window.location.pathname) return;
        const entry = Array.from(document.querySelectorAll('.navbar > a:not(.navbar__brand), .nav-menu__items a'))
            .find(anchor => anchor.pathname === from.pathname);
        if (!entry) return;
        link.href = from.pathname + from.search + from.hash;
        link.textContent = `\u2190 Back to ${entry.textContent.trim().toLowerCase()}`;
    }

    // The accounts that hold uncategorised bank transactions are named for the ledger entry they take (a debit when
    // money leaves a bank account, a credit when it arrives), which means nothing to most people. Pages show these plain
    // names instead; the stored descriptions, the API, the documentation and the code keep the accounting terms.
    const ACCOUNT_DISPLAY_NAMES = {
        'uncategorised debit': 'Uncategorised money out',
        'uncategorised credit': 'Uncategorised money in'
    };

    // The name to show for a ledger account description
    function accountLabel(description) {
        return ACCOUNT_DISPLAY_NAMES[description] || description;
    }

    window.otm = { csrfHeaders, fetchJson, postJson, saveImportRule, updateImportRule, systemAccountDescription, makeColumnsResizable, fitToViewport, setStatus, setBackLink, accountLabel, formatAmount, formatDrCr, describeTransaction };

    document.addEventListener('DOMContentLoaded', () => {
        const logoutButton = document.getElementById('btnLogout');
        if (logoutButton) logoutButton.addEventListener('click', logout);

        const populateButton = document.getElementById('btnPopulate');
        if (populateButton) populateButton.addEventListener('click', () => runMonthlyPopulation(populateButton));

        const rulesButton = document.getElementById('btnApplyRules');
        if (rulesButton) rulesButton.addEventListener('click', () => runRules(rulesButton));

        const autoLinkButton = document.getElementById('btnAutoLinkTransfers');
        if (autoLinkButton) autoLinkButton.addEventListener('click', () => autoLinkTransfers(autoLinkButton));
    });

    // Close any open dropdown menu when clicking elsewhere
    document.addEventListener('click', event => {
        document.querySelectorAll('.nav-menu[open]').forEach(menu => {
            if (!menu.contains(event.target)) menu.removeAttribute('open');
        });
    });
})();
