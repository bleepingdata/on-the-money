// Shared browser helpers for every On The Money page.
(function () {
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.content : '';

    const plainAmount = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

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

    // Show a message in a status element, styled by kind ('success', 'error' or '')
    function setStatus(element, message, kind) {
        element.textContent = message;
        element.className = kind ? 'status status--' + kind : 'status';
    }

    async function logout() {
        const response = await fetch('/logout', { method: 'POST', headers: csrfHeaders() });
        if (response.ok) window.location.assign('/login');
    }

    async function runMonthlyPopulation(button) {
        const status = document.getElementById('globalStatus');
        const menu = button.closest('.nav-menu');
        if (menu) menu.removeAttribute('open');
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
        const menu = button.closest('.nav-menu');
        if (menu) menu.removeAttribute('open');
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

    window.otm = { csrfHeaders, fetchJson, setStatus, formatAmount, formatDrCr };

    document.addEventListener('DOMContentLoaded', () => {
        const logoutButton = document.getElementById('btnLogout');
        if (logoutButton) logoutButton.addEventListener('click', logout);

        const populateButton = document.getElementById('btnPopulate');
        if (populateButton) populateButton.addEventListener('click', () => runMonthlyPopulation(populateButton));

        const rulesButton = document.getElementById('btnApplyRules');
        if (rulesButton) rulesButton.addEventListener('click', () => runRules(rulesButton));
    });

    // Close any open dropdown menu when clicking elsewhere
    document.addEventListener('click', event => {
        document.querySelectorAll('.nav-menu[open]').forEach(menu => {
            if (!menu.contains(event.target)) menu.removeAttribute('open');
        });
    });
})();
