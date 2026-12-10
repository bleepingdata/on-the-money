// Shared plumbing for the report pages (balance sheet and the reports that follow it): the year and month selector,
// statement rows, and the links from a report line to its ledger entries.
(function () {
    const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June',
        'July', 'August', 'September', 'October', 'November', 'December'];
    const PERIOD_PATTERN = /^(\d{4})-(0[1-9]|1[0-2])$/;
    const SPANS = ['month', 'ytd', 'year'];

    function pad(value) {
        return String(value).padStart(2, '0');
    }

    // Rounded to cents so floating point drift never shows as a difference
    function sum(values) {
        return Math.round(values.reduce((total, value) => total + value, 0) * 100) / 100;
    }

    // Adds a statement row. className is '', 'section-heading' or 'subtotal'; amount is null for a heading;
    // href makes the label a link (to an account's ledger entries)
    function addRow(body, className, code, label, amount, href) {
        const row = document.createElement('tr');
        if (className) row.className = className;
        const codeCell = document.createElement('td');
        codeCell.textContent = code;
        const labelCell = document.createElement('td');
        if (href === undefined) {
            labelCell.textContent = label;
        } else {
            const link = document.createElement('a');
            link.href = href;
            link.textContent = label;
            labelCell.appendChild(link);
        }
        const amountCell = document.createElement('td');
        amountCell.className = amount < 0 ? 'num negative' : 'num';
        amountCell.textContent = amount === null ? '' : otm.formatAmount(amount);
        row.append(codeCell, labelCell, amountCell);
        body.appendChild(row);
    }

    // Fills the year and month selectors with every year that has ledger entries and selects the period from the
    // page address (?period=YYYY-MM) or, failing that, the latest month with entries. A report that covers a span of
    // time has a third selector, #reportSpan ('month', 'ytd' for January to the month, or 'year'; ?span=). Calls
    // onChange whenever the selection changes, and returns the current selection for the page to read.
    async function setupPeriod(onChange) {
        const yearSelect = document.getElementById('reportYear');
        const monthSelect = document.getElementById('reportMonth');
        const spanSelect = document.getElementById('reportSpan');
        const range = await otm.fetchJson('/accounts/books/date-range');
        const today = new Date();
        const first = range.first_date ? new Date(range.first_date + 'T00:00:00') : today;
        const last = range.last_date ? new Date(range.last_date + 'T00:00:00') : today;

        for (let year = first.getFullYear(); year <= last.getFullYear(); year++) {
            yearSelect.add(new Option(String(year), String(year)));
        }
        MONTH_NAMES.forEach((name, index) => monthSelect.add(new Option(name, pad(index + 1))));

        const query = new URLSearchParams(window.location.search);
        const requested = PERIOD_PATTERN.exec(query.get('period') || '');
        const isRequestedInRange = requested && requested[1] >= first.getFullYear() && requested[1] <= last.getFullYear();
        yearSelect.value = isRequestedInRange ? requested[1] : String(last.getFullYear());
        monthSelect.value = isRequestedInRange ? requested[2] : pad(last.getMonth() + 1);
        if (spanSelect && SPANS.includes(query.get('span'))) spanSelect.value = query.get('span');
        yearSelect.disabled = false;
        if (spanSelect) spanSelect.disabled = false;
        // A whole year does not depend on the month
        const syncMonth = () => { monthSelect.disabled = spanSelect !== null && spanSelect.value === 'year'; };
        syncMonth();

        const year = () => Number(yearSelect.value);
        const month = () => Number(monthSelect.value);
        const monthEnd = () => `${yearSelect.value}-${monthSelect.value}-${pad(new Date(year(), month(), 0).getDate())}`;
        const selection = {
            // 'YYYY-MM', also the value of the page address's period parameter
            period: () => `${yearSelect.value}-${monthSelect.value}`,
            // 'month', 'ytd' or 'year' for a report with a span selector, otherwise null
            span: () => (spanSelect ? spanSelect.value : null),
            // Last day of the selected month as YYYY-MM-DD, for a balance at a date
            monthEnd,
            // First and last day of the selected span as YYYY-MM-DD, for the movement over a period
            dates: () => {
                if (selection.span() === 'year') return { from: `${year()}-01-01`, to: `${year()}-12-31` };
                const from = selection.span() === 'ytd' ? `${year()}-01-01` : `${yearSelect.value}-${monthSelect.value}-01`;
                return { from, to: monthEnd() };
            },
            label: () => {
                if (selection.span() === 'year') return String(year());
                const monthName = MONTH_NAMES[month() - 1];
                return selection.span() === 'ytd' ? `January to ${monthName} ${year()}` : `${monthName} ${year()}`;
            }
        };
        const changed = () => {
            syncMonth();
            const address = new URL(window.location.href);
            address.searchParams.set('period', selection.period());
            if (spanSelect) address.searchParams.set('span', spanSelect.value);
            window.history.replaceState(null, '', address);
            onChange();
        };
        yearSelect.addEventListener('change', changed);
        monthSelect.addEventListener('change', changed);
        if (spanSelect) spanSelect.addEventListener('change', changed);
        return selection;
    }

    // Address of an account's ledger entries, with a back link to this report at the period and span being shown
    function accountHref(accountId, reportSlug, selection) {
        const span = selection.span() === null ? '' : `&span=${encodeURIComponent(selection.span())}`;
        return `/chart-of-accounts/${accountId}?from=${encodeURIComponent(reportSlug)}&period=${encodeURIComponent(selection.period())}${span}`;
    }

    // Adds a headed group of accounts with a total row and returns the total. Ledger balances are debits minus credits,
    // so sign is -1 to show liabilities, equity and income as positive amounts. extraLines are { label, amount } rows without an
    // account; selection is the value returned by setupPeriod, used for the account links.
    function addSection(body, reportSlug, selection, title, accounts, sign, totalLabel, extraLines) {
        addRow(body, 'section-heading', '', title, null);
        accounts.forEach(account => addRow(body, '', account.account_code, otm.accountLabel(account.description), sign * account.balance,
            accountHref(account.account_id, reportSlug, selection)));
        extraLines.forEach(line => addRow(body, '', '', line.label, line.amount));
        const total = sum([...accounts.map(account => sign * account.balance), ...extraLines.map(line => line.amount)]);
        addRow(body, 'subtotal', '', totalLabel, total);
        return total;
    }

    window.otmReports = { sum, addRow, addSection, setupPeriod };
})();
