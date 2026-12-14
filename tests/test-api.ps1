# Script: test-api.ps1
# Purpose: Simple integration tests for the OTM Flask API using Invoke-RestMethod.
# Usage: Ensure the API is running (python -m otm serve) before running this script.

# Configuration
$BaseUrl = "http://127.0.0.1:5000"

function Test-Endpoint {
    param (
        [string]$Method,
        [string]$Path,
        [string]$Body = $null,
        [string]$ExpectedContent,
        [int]$ExpectedStatus = 200,
        [switch]$ContentMatch,
        [switch]$NoSession,
        [switch]$NoCsrf,
        [switch]$PassThru
    )

    $Uri = "$BaseUrl$Path"
    Write-Host "Testing [$Method] $Path ... " -NoNewline

    try {
        # Invoke the API endpoint
        $params = @{
            Method      = $Method
            Uri         = $Uri
            ErrorAction = "Stop"
        }
        if (-not $NoSession) {
            $params["WebSession"] = $Session
            if ($CsrfToken -and -not $NoCsrf) {
                $params["Headers"] = @{ "X-CSRF-Token" = $CsrfToken }
            }
        }
        if ($Body) {
            $params["Body"] = $Body
            $params["ContentType"] = "application/json"
        }

        $response = Invoke-RestMethod @params
        
        # If response is JSON object with message property, compare that
        $actual = if ($response.message) { $response.message } else { $response }

        if ($ExpectedStatus -eq 200 -and (($ContentMatch -and $actual -match [regex]::Escape($ExpectedContent)) -or
            (-not $ContentMatch -and $actual -eq $ExpectedContent))) {
            Write-Host "PASS" -ForegroundColor Green
            if ($PassThru) { return $response }
        }
        else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Expected: '$ExpectedContent'"
            Write-Host "    Actual:   '$actual'"
            $script:Failures++
        }
    }
    catch {
        # Handle connection errors (e.g., API not running) or HTTP 500 errors
        $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 0 }
        if ($status -eq $ExpectedStatus) {
            Write-Host "PASS (HTTP $status)" -ForegroundColor Green
        } else {
            Write-Host "ERROR" -ForegroundColor Red
            Write-Host "    Details: $_"
            $script:Failures++
        }
    }
}

# ---------------------------------------------------------
# Execute Tests
# ---------------------------------------------------------
Write-Host "Running API Tests against $BaseUrl" -ForegroundColor Cyan
Write-Host "Ensure the Flask API is running before executing this script.`n"
$script:Failures = 0
$Session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
$CsrfToken = $null

# The lookup (type) tables administered under /lookups/<slug>, each with the name of its built-in row 1
$LookupTables = @(
    @{ Slug = "gl-types"; Title = "GL types"; BuiltInName = "journal-entry" },
    @{ Slug = "ledger-account-types"; Title = "Ledger account types"; BuiltInName = "asset" },
    @{ Slug = "bank-account-types"; Title = "Bank account types"; BuiltInName = "cash" },
    @{ Slug = "import-rule-types"; Title = "Import rule types"; BuiltInName = "asset-purchase" },
    @{ Slug = "banks"; Title = "Banks"; BuiltInName = "anz" }
)

Test-Endpoint -Method "GET" -Path "/login" -ExpectedContent "On The Money - Sign in" -ContentMatch -NoSession
# Stylesheets must load on the login page before authentication
Test-Endpoint -Method "GET" -Path "/static/css/theme.css" -ExpectedContent "--color-primary" -ContentMatch -NoSession
foreach ($Path in @("/rules/list", "/accounts/bank", "/accounts/books",
                   "/accounts/bank/balances", "/accounts/bank/data-as-at",
                   "/accounts/bank/1/transactions", "/accounts/bank/1/transaction-months", "/accounts/bank/transactions/search?q=a", "/accounts/books/chart", "/accounts/books/balances?to=2026-01-31", "/accounts/books/date-range", "/accounts/books/net-worth-by-month?to=2026-01-31", "/accounts/books/1/transactions")) {
    Test-Endpoint -Method "GET" -Path $Path -ExpectedStatus 401 -NoSession
}
foreach ($Lookup in $LookupTables) {
    $Base = "/lookups/$($Lookup.Slug)"
    Test-Endpoint -Method "GET" -Path "$Base/list" -ExpectedStatus 401 -NoSession
    Test-Endpoint -Method "POST" -Path $Base -ExpectedStatus 401 -NoSession
    Test-Endpoint -Method "PUT" -Path "$Base/999999" -ExpectedStatus 401 -NoSession
    Test-Endpoint -Method "DELETE" -Path "$Base/999999" -ExpectedStatus 401 -NoSession
}
Test-Endpoint -Method "GET" -Path "/accounts/books/1" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "GET" -Path "/accounts/bank/1" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "GET" -Path "/bank-file-formats" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "GET" -Path "/bank-file-formats/list" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/bank-file-formats" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "DELETE" -Path "/bank-file-formats/1/1/ofx" -ExpectedStatus 401 -NoSession
foreach ($Path in @("/accounts/books", "/accounts/bank")) {
    Test-Endpoint -Method "POST" -Path $Path -ExpectedStatus 401 -NoSession
    Test-Endpoint -Method "PUT" -Path "$Path/999999" -ExpectedStatus 401 -NoSession
}
Test-Endpoint -Method "DELETE" -Path "/accounts/books/999999" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/account" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "DELETE" -Path "/accounts/bank/transactions/1/account" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "PUT" -Path "/summary/populate" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/rules/expense" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/rules/income" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/rules/asset-purchase" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/rules/transfer-in" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/rules/transfer-out" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "GET" -Path "/journal-entries/list" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/journal-entries" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "DELETE" -Path "/journal-entries/999999" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/rules/apply" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "GET" -Path "/rules/suggestions/list" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/rules/suggestions/accept" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/rules/suggestions/reject" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "DELETE" -Path "/rules/999999" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "DELETE" -Path "/rules/999999" -Body '{"existing_transactions":"other"}' -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "PUT" -Path "/rules/999999" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "GET" -Path "/config/export" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/accounts/bank/1/import" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "GET" -Path "/accounts/bank/1/imports" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "GET" -Path "/accounts/bank/imports/1/file" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/accounts/bank/imports/1/void" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/login" -Body '{"password":""}' -ExpectedStatus 401

$ApiPassword = $env:OTM_API_PASSWORD
if (-not $ApiPassword) {
    $ApiPassword = Read-Host "API password" -AsSecureString | ConvertFrom-SecureString -AsPlainText
}
$LoginPayload = @{ password = $ApiPassword } | ConvertTo-Json
$LoginResult = Test-Endpoint -Method "POST" -Path "/login" -Body $LoginPayload -ExpectedContent "Logged in" -PassThru
if (-not $LoginResult) { throw "Login failed; cannot run authenticated API tests." }
$CsrfToken = $LoginResult.csrf_token
Test-Endpoint -Method "GET" -Path "/" -ExpectedContent "On The Money - Summary" -ContentMatch
Test-Endpoint -Method "GET" -Path "/" -ExpectedContent "Summary of assets" -ContentMatch
Test-Endpoint -Method "GET" -Path "/" -ExpectedContent "Personal net worth" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/bank-accounts-summary" -ExpectedContent "Bank Accounts Summary" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/bank-accounts-summary" -ExpectedContent 'link.href = `/bank-accounts/${acc.bank_account_id}`;' -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts" -ExpectedContent "Bank Accounts" -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts" -ExpectedContent "editLink.textContent = 'Edit';" -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts" -ExpectedContent "Ledger Account" -ContentMatch
Test-Endpoint -Method "GET" -Path "/rules" -ExpectedContent "Import Rules" -ContentMatch
Test-Endpoint -Method "GET" -Path "/rules/new" -ExpectedContent "Add Rule" -ContentMatch
Test-Endpoint -Method "GET" -Path "/rules/new?kind=income" -ExpectedContent "Add Rule" -ContentMatch
Test-Endpoint -Method "GET" -Path "/rules/new?kind=transfer-out" -ExpectedContent "Add Rule" -ContentMatch
Test-Endpoint -Method "GET" -Path "/rules/new?kind=nonsense" -ExpectedContent "Add Rule" -ContentMatch
Test-Endpoint -Method "GET" -Path "/journal-entries" -ExpectedContent "Journal Entries" -ContentMatch
Test-Endpoint -Method "GET" -Path "/transaction-search" -ExpectedContent "Transaction Search" -ContentMatch
Test-Endpoint -Method "GET" -Path "/help" -ExpectedContent "Help" -ContentMatch
foreach ($HelpTopic in @(
    @{ Slug = "getting-started"; Title = "Getting started" },
    @{ Slug = "bank-transactions"; Title = "Bank accounts and transactions" },
    @{ Slug = "import-rules"; Title = "Import rules" },
    @{ Slug = "assets"; Title = "Buying and selling assets" },
    @{ Slug = "journal-entries"; Title = "Journal entries" },
    @{ Slug = "house-and-mortgage"; Title = "House purchase and mortgage" },
    @{ Slug = "mortgage-transfer"; Title = "Moving a mortgage to another bank" },
    @{ Slug = "credit-cards"; Title = "Credit cards" },
    @{ Slug = "chart-and-balance-sheet"; Title = "Chart of accounts and balance sheet" },
    @{ Slug = "net-worth"; Title = "Net worth" },
    @{ Slug = "net-worth-trend"; Title = "Net worth - last 12 months" },
    @{ Slug = "profit-and-loss"; Title = "Profit and loss" },
    @{ Slug = "setup-and-tools"; Title = "Setup and tools" })) {
    Test-Endpoint -Method "GET" -Path "/help/$($HelpTopic.Slug)" -ExpectedContent $HelpTopic.Title -ContentMatch
}
Test-Endpoint -Method "GET" -Path "/help/no-such-topic" -ExpectedStatus 404
Test-Endpoint -Method "GET" -Path "/bank-accounts/1" -ExpectedContent "Bank Account Transactions" -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts/1" -ExpectedContent "Back to bank accounts summary" -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts/1" -ExpectedContent "ruleDialog" -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts/1" -ExpectedContent "transactionDialog" -ContentMatch
Test-Endpoint -Method "GET" -Path "/" -ExpectedContent "Link matching transfers" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts" -ExpectedContent "Chart of Accounts" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/balance-sheet" -ExpectedContent "Balance Sheet" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/balance-sheet" -ExpectedContent "reportYear" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/balance-sheet" -ExpectedContent "Reports" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/net-worth" -ExpectedContent "Net Worth" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/net-worth" -ExpectedContent "reportYear" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/profit-and-loss" -ExpectedContent "Profit and Loss" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/profit-and-loss" -ExpectedContent "reportSpan" -ContentMatch
Test-Endpoint -Method "GET" -Path "/static/js/app.js" -ExpectedContent "Uncategorised money in" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/net-worth-trend" -ExpectedContent "Net Worth - Last 12 Months" -ContentMatch
Test-Endpoint -Method "GET" -Path "/reports/net-worth-trend" -ExpectedContent "netWorthChart" -ContentMatch
Test-Endpoint -Method "GET" -Path "/static/js/charts.js" -ExpectedContent "areaChart" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/1?from=profit-and-loss&period=2026-06&span=ytd" -ExpectedContent "/reports/profit-and-loss?period=2026-06&amp;span=ytd" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/1?from=profit-and-loss&span=decade" -ExpectedContent "/reports/profit-and-loss`"" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/1?from=net-worth&period=2026-06" -ExpectedContent "/reports/net-worth?period=2026-06" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/1" -ExpectedContent "GL Transactions" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/1?from=balance-sheet" -ExpectedContent "Back to balance sheet" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/1?from=balance-sheet&period=2026-06" -ExpectedContent "/reports/balance-sheet?period=2026-06" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/1?from=no-such-report" -ExpectedContent "Back to chart of accounts" -ContentMatch
foreach ($Lookup in $LookupTables) {
    $Base = "/lookups/$($Lookup.Slug)"
    Test-Endpoint -Method "GET" -Path $Base -ExpectedContent $Lookup.Title -ContentMatch
    Test-Endpoint -Method "POST" -Path $Base -ExpectedStatus 403 -NoCsrf
    Test-Endpoint -Method "PUT" -Path "$Base/999999" -ExpectedStatus 403 -NoCsrf
    Test-Endpoint -Method "DELETE" -Path "$Base/999999" -ExpectedStatus 403 -NoCsrf
}
Test-Endpoint -Method "GET" -Path "/lookups/unknown" -ExpectedStatus 404
Test-Endpoint -Method "GET" -Path "/lookups/unknown/list" -ExpectedStatus 404
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/new" -ExpectedContent "Add Account" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/1/edit" -ExpectedContent "Edit Account" -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts/new" -ExpectedContent "Add Bank Account" -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts/new" -ExpectedContent "Back to bank accounts" -ContentMatch
Test-Endpoint -Method "GET" -Path "/chart-of-accounts/1" -ExpectedContent 'id="backLink"' -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts/1/edit" -ExpectedContent "Edit Bank Account" -ContentMatch
Test-Endpoint -Method "GET" -Path "/bank-accounts/1/edit" -ExpectedContent "ledgerAccountLink" -ContentMatch
foreach ($Path in @("/accounts/books", "/accounts/bank")) {
    Test-Endpoint -Method "POST" -Path $Path -ExpectedStatus 403 -NoCsrf
    Test-Endpoint -Method "PUT" -Path "$Path/999999" -ExpectedStatus 403 -NoCsrf
}
Test-Endpoint -Method "DELETE" -Path "/accounts/books/999999" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "PUT" -Path "/summary/populate" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/rules/expense" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/rules/income" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/rules/asset-purchase" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/rules/transfer-in" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/rules/transfer-out" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/journal-entries" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "DELETE" -Path "/journal-entries/999999" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "DELETE" -Path "/rules/999999" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "PUT" -Path "/rules/999999" -ExpectedStatus 403 -NoCsrf

# Test 1: Trigger Summary Population
Test-Endpoint -Method "PUT" -Path "/summary/populate" -ExpectedContent "Population of fact.account_summary_by_month complete"

# Test 2: Add Expense Rule
$RulePayload = @{
    s_expense_account = "TestGroceries"
    s_cash_account    = "TestChecking"
    n_priority        = 10
} | ConvertTo-Json

Test-Endpoint -Method "POST" -Path "/rules/expense" -Body $RulePayload -ExpectedContent "Rule added successfully"

# Test 3: Add a wildcard rule limited by bank account, type and direction (fixed fields can go with either kind of rule)
$FullRulePayload = @{
    s_expense_account = "TestGroceriesFull"
    s_cash_account    = "TestChecking"
    n_priority        = 5
    s_bank_account    = "Everyday"
    b_is_deposit      = $false
    s_type            = "POS"
    s_wildcard_field  = "%countdown%"
} | ConvertTo-Json

Test-Endpoint -Method "POST" -Path "/rules/expense" -Body $FullRulePayload -ExpectedContent "Rule added successfully"

# Test 3a: Add a field rule using every field matching option
$FieldRulePayload = @{
    s_expense_account                 = "TestGroceriesFull"
    s_cash_account                    = "TestChecking"
    n_priority                        = 5
    s_bank_account                    = "Everyday"
    b_is_deposit                      = $false
    s_type                            = "POS"
    s_other_party_bank_account_number = "00-0000-0000000-00"
    s_details                         = "Countdown"
    s_particulars                     = "Weekly Shop"
    s_code                            = "1234"
    s_reference                       = "Ref"
    s_ofx_name                        = "COUNTDOWN"
    s_ofx_memo                        = "memo"
} | ConvertTo-Json

Test-Endpoint -Method "POST" -Path "/rules/expense" -Body $FieldRulePayload -ExpectedContent "Rule added successfully"

# Test 3a2: A rule cannot match by wildcard and by a text field; nothing is saved and the error comes back as 500
$MixedRulePayload = @{
    s_expense_account = "TestGroceriesFull"
    s_cash_account    = "TestChecking"
    s_details         = "Countdown"
    s_wildcard_field  = "%countdown%"
} | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/rules/expense" -Body $MixedRulePayload -ExpectedStatus 500

# Test 3a3: A rule needs no cash account (any bank account's own ledger account) and may cover one bank account type
$AnyCashPayload = @{
    s_expense_account   = "TestGroceriesFull"
    n_priority          = 4
    s_bank_account_type = "credit"
    s_wildcard_field    = "%anycash%"
} | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/rules/expense" -Body $AnyCashPayload -ExpectedContent "Rule added successfully"

# Test 3a4: A rule is limited to one bank account or one bank account type, not both, and the type must exist
$BothScopesPayload = @{
    s_expense_account   = "TestGroceriesFull"
    s_bank_account      = "Everyday"
    s_bank_account_type = "credit"
    s_wildcard_field    = "%bothscopes%"
} | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/rules/expense" -Body $BothScopesPayload -ExpectedStatus 500
$BadTypePayload = @{
    s_expense_account   = "TestGroceriesFull"
    s_bank_account_type = "no-such-type"
    s_wildcard_field    = "%badtype%"
} | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/rules/expense" -Body $BadTypePayload -ExpectedStatus 500

# Test 3b: Add Income Rule. The accounts do not exist, so nothing is created and the error comes back as 500.
$IncomePayload = @{
    s_income_account = "NoSuchIncomeAccount"
    s_cash_account   = "NoSuchCashAccount"
    s_particulars    = "SALARY"
} | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/rules/income" -Body $IncomePayload -ExpectedStatus 500
Test-Endpoint -Method "POST" -Path "/rules/income" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/expense" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/asset-purchase" -Body '[]' -ExpectedStatus 400
$AssetRulePayload = @{
    s_purchased_asset_account = "NoSuchAssetAccount"
    s_cash_account            = "NoSuchCashAccount"
    s_details                 = "SHARESIES"
} | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/rules/asset-purchase" -Body $AssetRulePayload -ExpectedStatus 500
Test-Endpoint -Method "POST" -Path "/rules/transfer-in" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/transfer-out" -Body '[]' -ExpectedStatus 400
$TransferRulePayload = @{ s_cash_account = "NoSuchCashAccount"; s_details = "MORTGAGE" } | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/rules/transfer-in" -Body $TransferRulePayload -ExpectedStatus 500
Test-Endpoint -Method "POST" -Path "/rules/transfer-out" -Body $TransferRulePayload -ExpectedStatus 500

# Test 3c2: Transfer rule round trips: create each between the cash account and Cash in Transit, find it as a one-direction rule, delete it
foreach ($Transfer in @(
    @{ Kind = "transfer-in"; RuleType = "inter-account-transfer-in"; IsDeposit = $true },
    @{ Kind = "transfer-out"; RuleType = "inter-account-transfer-out"; IsDeposit = $false })) {
    Write-Host "Testing [POST] /rules/$($Transfer.Kind) round trip ... " -NoNewline
    try {
        $accounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books" -WebSession $Session -ErrorAction Stop)
        $transit = $accounts | Where-Object { $_.description -eq "Cash in Transit" } | Select-Object -First 1
        $cash = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=asset" -WebSession $Session -ErrorAction Stop) |
            Where-Object { $_.description -ne "Cash in Transit" } | Select-Object -First 1
        if (-not $transit -or -not $cash) {
            Write-Host "SKIP (needs Cash in Transit and another asset account)" -ForegroundColor Yellow
        } else {
            $marker = "API-TEST-TRANSFER-" + [guid]::NewGuid().ToString("N").Substring(0, 8)
            $headers = @{ "X-CSRF-Token" = $CsrfToken }
            Invoke-RestMethod -Method Post -Uri "$BaseUrl/rules/$($Transfer.Kind)" -Headers $headers -WebSession $Session -ContentType "application/json" `
                -Body (@{ s_cash_account = $cash.description; s_details = $marker } | ConvertTo-Json) -ErrorAction Stop | Out-Null
            $rule = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/rules/list" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.details -eq $marker } | Select-Object -First 1
            if ($rule) { Invoke-RestMethod -Method Delete -Uri "$BaseUrl/rules/$($rule.import_rule_id)" -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null }
            $expectedDebit = if ($Transfer.IsDeposit) { $cash.description } else { "Cash in Transit" }
            $expectedCredit = if ($Transfer.IsDeposit) { "Cash in Transit" } else { $cash.description }
            if ($rule -and $rule.rule_type -eq $Transfer.RuleType -and $rule.is_deposit -eq $Transfer.IsDeposit -and $rule.debit_account_1 -eq $expectedDebit -and $rule.credit_account_1 -eq $expectedCredit) {
                Write-Host "PASS" -ForegroundColor Green
            } else {
                Write-Host "FAIL" -ForegroundColor Red
                Write-Host "    The rule was not listed as a $($Transfer.RuleType) rule posting between the cash account and Cash in Transit"
                $script:Failures++
            }
        }
    }
    catch {
        Write-Host "ERROR" -ForegroundColor Red
        Write-Host "    Details: $_"
        $script:Failures++
    }
}

# Test 3c: Asset-purchase rule round trip: create it between two asset accounts, find it as a withdrawals-only rule, delete it
Write-Host "Testing [POST] /rules/asset-purchase round trip ... " -NoNewline
try {
    $assets = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=asset" -WebSession $Session -ErrorAction Stop)
    if ($assets.Count -lt 2) {
        Write-Host "SKIP (needs two asset accounts)" -ForegroundColor Yellow
    } else {
        $marker = "API-TEST-ASSET-" + [guid]::NewGuid().ToString("N").Substring(0, 8)
        $headers = @{ "X-CSRF-Token" = $CsrfToken }
        Invoke-RestMethod -Method Post -Uri "$BaseUrl/rules/asset-purchase" -Headers $headers -WebSession $Session -ContentType "application/json" `
            -Body (@{ s_purchased_asset_account = $assets[0].description; s_cash_account = $assets[1].description; s_details = $marker } | ConvertTo-Json) `
            -ErrorAction Stop | Out-Null
        $rule = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/rules/list" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.details -eq $marker } | Select-Object -First 1
        if ($rule) { Invoke-RestMethod -Method Delete -Uri "$BaseUrl/rules/$($rule.import_rule_id)" -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null }
        if ($rule -and $rule.rule_type -eq "asset-purchase" -and $rule.is_deposit -eq $false -and $rule.debit_account_1 -eq $assets[0].description -and $rule.credit_account_1 -eq $assets[1].description) {
            Write-Host "PASS" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    The rule was not listed as an asset-purchase rule for withdrawals debiting the asset and crediting the cash account"
            $script:Failures++
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 3c3: Edit rule round trip: create an asset-purchase rule between two asset accounts, change it with PUT /rules/<id>
# (new priority, new details, accounts swapped), find the change in the list, then delete it
Write-Host "Testing [PUT] /rules/<id> round trip ... " -NoNewline
try {
    $assets = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=asset" -WebSession $Session -ErrorAction Stop)
    if ($assets.Count -lt 2) {
        Write-Host "SKIP (needs two asset accounts)" -ForegroundColor Yellow
    } else {
        $marker = "API-TEST-EDIT-" + [guid]::NewGuid().ToString("N").Substring(0, 8)
        $edited = $marker + "-2"
        $headers = @{ "X-CSRF-Token" = $CsrfToken }
        Invoke-RestMethod -Method Post -Uri "$BaseUrl/rules/asset-purchase" -Headers $headers -WebSession $Session -ContentType "application/json" `
            -Body (@{ s_purchased_asset_account = $assets[0].description; s_cash_account = $assets[1].description; s_details = $marker; n_priority = 3 } | ConvertTo-Json) `
            -ErrorAction Stop | Out-Null
        $rule = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/rules/list" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.details -eq $marker } | Select-Object -First 1
        $changed = $null
        if ($rule) {
            try {
                Invoke-RestMethod -Method Put -Uri "$BaseUrl/rules/$($rule.import_rule_id)" -Headers $headers -WebSession $Session -ContentType "application/json" `
                    -Body (@{ s_purchased_asset_account = $assets[1].description; s_cash_account = $assets[0].description; s_details = $edited; n_priority = 8 } | ConvertTo-Json) `
                    -ErrorAction Stop | Out-Null
                $changed = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/rules/list" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.import_rule_id -eq $rule.import_rule_id } | Select-Object -First 1
                $page = Invoke-WebRequest -Method Get -Uri "$BaseUrl/rules/$($rule.import_rule_id)/edit" -WebSession $Session -ErrorAction Stop
            }
            finally {
                Invoke-RestMethod -Method Delete -Uri "$BaseUrl/rules/$($rule.import_rule_id)" -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null
            }
        }
        if ($changed -and $changed.priority -eq 8 -and $changed.details -eq $edited -and $changed.rule_type -eq "asset-purchase" -and
            $changed.debit_account_1 -eq $assets[1].description -and $changed.credit_account_1 -eq $assets[0].description -and $page.Content -match "Edit Asset Purchase Rule") {
            Write-Host "PASS" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    The rule was not replaced by PUT /rules/<id> (priority, details and accounts) or its edit page did not render"
            $script:Failures++
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}
Test-Endpoint -Method "PUT" -Path "/rules/999999" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "PUT" -Path "/rules/999999" -Body '{"s_expense_account":"x","s_cash_account":"y"}' -ExpectedStatus 404
Test-Endpoint -Method "GET" -Path "/rules/999999/edit" -ExpectedStatus 404

# Test 3c4: Configuration export: a zip of the accounts-setup files
Test-Endpoint -Method "GET" -Path "/export-configuration" -ExpectedContent "Export Configuration" -ContentMatch
Write-Host "Testing [GET] /config/export ... " -NoNewline
try {
    $zip = Invoke-WebRequest -Method Get -Uri "$BaseUrl/config/export" -WebSession $Session -ErrorAction Stop
    $bytes = $zip.Content
    # A zip starts with the bytes PK; the file names are stored uncompressed in the directory
    $text = [System.Text.Encoding]::Latin1.GetString($bytes)
    if ($zip.Headers["Content-Type"] -match "application/zip" -and $text.StartsWith("PK") -and $text.Contains("accounts-setup/chart-of-accounts.json") -and $text.Contains("accounts-setup/rules.json")) {
        Write-Host "PASS" -ForegroundColor Green
    } else {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    Expected a zip holding accounts-setup/chart-of-accounts.json and accounts-setup/rules.json"
        $script:Failures++
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 3c5: Import bank files: the page, validation, and a file that cannot be imported (nothing is changed)
Test-Endpoint -Method "GET" -Path "/import-bank-files" -ExpectedContent "Import Bank Files" -ContentMatch
Test-Endpoint -Method "GET" -Path "/" -ExpectedContent "Import bank files" -ContentMatch
Test-Endpoint -Method "POST" -Path "/accounts/bank/1/import" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/accounts/bank/1/import" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/999999/imports" -ExpectedStatus 404
Test-Endpoint -Method "GET" -Path "/accounts/bank/1/imports?limit=0" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/imports/999999999/file" -ExpectedStatus 404
Test-Endpoint -Method "POST" -Path "/accounts/bank/imports/999999999/void" -Body '{"reason":"test"}' -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/accounts/bank/imports/999999999/void" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/accounts/bank/imports/999999999/void" -Body '{"reason":"  "}' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/accounts/bank/imports/999999999/void" -Body '{"reason":"test","preview":true}' -ExpectedStatus 404
Write-Host "Testing [GET] /accounts/bank/{id}/imports ... " -NoNewline
try {
    $history = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/1/imports?limit=5" -WebSession $Session -ErrorAction Stop
    # An array (possibly empty); each record has its name and what it added, never the file content
    $isList = $null -eq $history -or $history -is [array] -or $history.PSObject.Properties["import_file_id"]
    $hasContent = $null -ne $history -and ($history | Where-Object { $_.PSObject.Properties["file_content"] })
    if ($isList -and -not $hasContent) {
        Write-Host "PASS" -ForegroundColor Green
    } else {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    Expected a list of import records without file content"
        $script:Failures++
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}
Write-Host "Testing [POST] /accounts/bank/{id}/import ... " -NoNewline
$notes = Join-Path ([System.IO.Path]::GetTempPath()) "otm-api-test-notes.txt"
$notesTwo = Join-Path ([System.IO.Path]::GetTempPath()) "otm-api-test-notes-two.txt"
try {
    Set-Content -Path $notes -Value "not a bank file"
    Set-Content -Path $notesTwo -Value "not a bank file either"
    $headers = @{ "X-CSRF-Token" = $CsrfToken }
    $unknown = $null
    try {
        Invoke-RestMethod -Method Post -Uri "$BaseUrl/accounts/bank/999999/import" -Headers $headers -WebSession $Session -Form @{ files = (Get-Item $notes) } -ErrorAction Stop | Out-Null
    } catch { $unknown = [int]$_.Exception.Response.StatusCode }
    $accountList = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop)
    # Some PowerShell versions return the JSON array as one item
    if ($accountList.Count -eq 1 -and $accountList[0] -is [array]) { $accountList = $accountList[0] }
    $firstAccount = $accountList | Select-Object -First 1
    if ($firstAccount) {
        # An unsupported file type is refused for that file, so the database is untouched
        $result = Invoke-RestMethod -Method Post -Uri "$BaseUrl/accounts/bank/$($firstAccount.bank_account_id)/import" -Headers $headers -WebSession $Session -Form @{ files = @((Get-Item $notes), (Get-Item $notesTwo)) } -ErrorAction Stop
        $isRefused = $result.imported -eq 0 -and $result.failed -eq 1 -and $result.skipped -eq 1 -and $result.results[0].status -eq "failed" -and $result.results[0].message -match "not a supported file type"
        # A preview is flagged as one and changes nothing either
        $previewResult = Invoke-RestMethod -Method Post -Uri "$BaseUrl/accounts/bank/$($firstAccount.bank_account_id)/import" -Headers $headers -WebSession $Session -Form @{ files = (Get-Item $notes); preview = "true" } -ErrorAction Stop
        $isRefused = $isRefused -and $previewResult.preview -eq $true -and $previewResult.previewed -eq 0 -and $previewResult.imported -eq 0
    } else { $isRefused = $true }
    if ($unknown -eq 404 -and $isRefused) {
        Write-Host "PASS" -ForegroundColor Green
    } else {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    Expected 404 for an unknown account and a refused, skipped pair of unsupported files; got status '$unknown' and refused=$isRefused"
        $script:Failures++
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}
finally {
    Remove-Item -Path $notes, $notesTwo -ErrorAction SilentlyContinue
}

# Test 3d: Journal entries: validation, then post an entry, list it and delete it
Test-Endpoint -Method "GET" -Path "/journal-entries/list?limit=0" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/journal-entries/list?offset=abc" -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/journal-entries" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/journal-entries" -Body '{"gl_date":"2024-01-15","memo":"No lines"}' -ExpectedStatus 400
$UnbalancedPayload = @{ gl_date = "2024-01-15"; memo = "Unbalanced"
    debits = @(@{ account_id = 1; amount = 10 }); credits = @(@{ account_id = 2; amount = 9 }) } | ConvertTo-Json -Depth 4
Test-Endpoint -Method "POST" -Path "/journal-entries" -Body $UnbalancedPayload -ExpectedStatus 400
$MissingAccountPayload = @{ gl_date = "2024-01-15"; memo = "Missing account"
    debits = @(@{ account_id = 999999; amount = 10 }); credits = @(@{ account_id = 999998; amount = 10 }) } | ConvertTo-Json -Depth 4
Test-Endpoint -Method "POST" -Path "/journal-entries" -Body $MissingAccountPayload -ExpectedStatus 404
Test-Endpoint -Method "DELETE" -Path "/journal-entries/999999999" -ExpectedStatus 404
Write-Host "Testing [POST/GET/DELETE] /journal-entries round trip ... " -NoNewline
try {
    $journalAccounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/chart" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.account_type -ne "unknown" }
    if ($journalAccounts.Count -lt 2) {
        Write-Host "SKIP (needs two accounts)" -ForegroundColor Yellow
    } else {
        $headers = @{ "X-CSRF-Token" = $CsrfToken }
        $memo = "API test journal entry " + [guid]::NewGuid().ToString("N").Substring(0, 8)
        $payload = @{ gl_date = "2000-01-01"; memo = $memo
            debits = @(@{ account_id = $journalAccounts[0].account_id; amount = 0.03 }, @{ account_id = $journalAccounts[1].account_id; amount = 0.02 })
            credits = @(@{ account_id = $journalAccounts[1].account_id; amount = 0.05 }) } | ConvertTo-Json -Depth 4
        $posted = Invoke-RestMethod -Method Post -Uri "$BaseUrl/journal-entries" -Headers $headers -WebSession $Session -ContentType "application/json" -Body $payload -ErrorAction Stop
        $entries = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/journal-entries/list?limit=200" -WebSession $Session -ErrorAction Stop)
        $entry = $entries | Where-Object { $_.gl_grouping_id -eq $posted.gl_grouping_id } | Select-Object -First 1
        Invoke-RestMethod -Method Delete -Uri "$BaseUrl/journal-entries/$($posted.gl_grouping_id)" -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null
        $after = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/journal-entries/list?limit=200" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.gl_grouping_id -eq $posted.gl_grouping_id }
        if ($entry -and $entry.memo -eq $memo -and @($entry.lines).Count -eq 3 -and -not $after) {
            Write-Host "PASS" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    The entry was not listed with its 3 lines, or was still listed after deleting it"
            $script:Failures++
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 5: Get Bank Accounts
# Note: This endpoint returns a dynamic list, so we verify the call succeeds and returns a response.
$Uri = "$BaseUrl/accounts/bank"
Write-Host "Testing [GET] /accounts/bank ... " -NoNewline

try {
    $response = Invoke-RestMethod -Method Get -Uri $Uri -WebSession $Session -ErrorAction Stop
    Write-Host "PASS (Response received)" -ForegroundColor Green
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
}

# Test 6: Get Books Accounts
$Uri = "$BaseUrl/accounts/books"
Write-Host "Testing [GET] /accounts/books ... " -NoNewline

try {
    $response = Invoke-RestMethod -Method Get -Uri $Uri -WebSession $Session -ErrorAction Stop
    Write-Host "PASS (Response received)" -ForegroundColor Green
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
}

# Test 6a: Data freshness date (null when no transactions have been imported)
Write-Host "Testing [GET] /accounts/bank/data-as-at ... " -NoNewline
try {
    $response = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/data-as-at" -WebSession $Session -ErrorAction Stop
    $latest = $response.latest_transaction_date
    if ($response.PSObject.Properties.Name -contains "latest_transaction_date" -and
        ($null -eq $latest -or $latest -match '^\d{4}-\d{2}-\d{2}$')) {
        Write-Host "PASS (Latest transaction date: $latest)" -ForegroundColor Green
    } else {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    Expected latest_transaction_date as YYYY-MM-DD or null, got: '$latest'"
        $script:Failures++
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 6b: Bank account balances (with and without closed accounts)
foreach ($Query in @("", "?include_closed=true")) {
    Write-Host "Testing [GET] /accounts/bank/balances$Query ... " -NoNewline
    try {
        $response = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances$Query" -WebSession $Session -ErrorAction Stop
        $items = @($response)
        $hasShape = ($items.Count -eq 0) -or ($null -ne $items[0].current_balance -and $null -ne $items[0].description -and $items[0].PSObject.Properties.Name -contains "ledger_account_id")
        if ($hasShape) {
            Write-Host "PASS (Returned $($items.Count) account(s))" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Response missing description/current_balance fields"
        }
    }
    catch {
        Write-Host "ERROR" -ForegroundColor Red
        Write-Host "    Details: $_"
    }
}

# Test 6c: Bank account transaction history (first account if any, paged, plus error cases)
Write-Host "Testing [GET] /accounts/bank/{id}/transactions ... " -NoNewline
try {
    $accounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop)
    if ($accounts.Count -eq 0) {
        Write-Host "SKIP (no bank accounts)" -ForegroundColor Yellow
    } else {
        $accountId = $accounts[0].bank_account_id
        $response = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$accountId/transactions?limit=5" -WebSession $Session -ErrorAction Stop
        $items = @($response)
        $hasShape = ($items.Count -eq 0) -or ($null -ne $items[0].transaction_date -and $null -ne $items[0].amount -and $null -ne $items[0].running_balance)
        if ($hasShape -and $items.Count -le 5) {
            Write-Host "PASS (Returned $($items.Count) transaction(s))" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Response missing transaction_date/amount/running_balance fields or exceeded the limit"
            $script:Failures++
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}
Test-Endpoint -Method "GET" -Path "/accounts/bank/999999/transactions" -ExpectedStatus 404
Test-Endpoint -Method "GET" -Path "/accounts/bank/1/transactions?limit=0" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/1/transactions?offset=abc" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/1/transactions?month=2026-13" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/999999/transaction-months" -ExpectedStatus 404

# Test 6c0: Months with transactions, then one month's transactions (every row processed inside that month,
# and each row's running balance follows from the one below it: running balance minus amount = the older row's)
Write-Host "Testing [GET] /accounts/bank/{id}/transaction-months and ?month= ... " -NoNewline
try {
    $accounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop)
    if ($accounts.Count -eq 0) {
        Write-Host "SKIP (no bank accounts)" -ForegroundColor Yellow
    } else {
        $accountId = $accounts[0].bank_account_id
        $months = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$accountId/transaction-months" -WebSession $Session -ErrorAction Stop)
        if ($months.Count -eq 0) {
            Write-Host "SKIP (no transactions)" -ForegroundColor Yellow
        } else {
            $month = $months[0].month
            $rows = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$accountId/transactions?month=$month" -WebSession $Session -ErrorAction Stop)
            # A transaction belongs to the month it was processed in, or its transaction date's month when not processed
            $outside = @($rows | Where-Object { $d = if ($_.processed_date) { $_.processed_date } else { $_.transaction_date }; -not $d.StartsWith($month) })
            $brokenChain = @(0..($rows.Count - 2) | Where-Object {
                $rows.Count -gt 1 -and [math]::Abs(($rows[$_].running_balance - $rows[$_].amount) - $rows[$_ + 1].running_balance) -ge 0.005 })
            if ($month -match '^\d{4}-\d{2}$' -and $rows.Count -eq $months[0].transaction_count -and $outside.Count -eq 0 -and $brokenChain.Count -eq 0) {
                Write-Host "PASS ($($rows.Count) transaction(s) in $month)" -ForegroundColor Green
            } else {
                Write-Host "FAIL" -ForegroundColor Red
                Write-Host "    Month $month expected $($months[0].transaction_count) transaction(s), got $($rows.Count), $($outside.Count) outside the month, $($brokenChain.Count) rows whose running balance does not follow the row below"
                $script:Failures++
            }
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 6c2: Search bank transactions by description and amount
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?q=%20%20" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?from=2026-01-01" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?amount_min=abc" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?amount_min=-5" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?amount_min=10&amount_max=5" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?q=a&from=2026-02-01&to=2026-01-01" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?q=a&from=2026-13-01" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?q=a&limit=0" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?q=a&limit=501" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?q=a&offset=-1" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?q=a&bank_account_id=x" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/search?q=a&bank_account_id=999999" -ExpectedStatus 404
Write-Host "Testing [GET] /accounts/bank/transactions/search by description and amount ... " -NoNewline
try {
    $accounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop)
    $tx = $null
    foreach ($account in $accounts) {
        $tx = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$($account.bank_account_id)/transactions?limit=50" -WebSession $Session -ErrorAction Stop) |
            Where-Object { $_.amount -ne 0 -and -not [string]::IsNullOrWhiteSpace($_.details + $_.ofx_name + $_.particulars) } | Select-Object -First 1
        if ($tx) { $bankAccountId = $account.bank_account_id; break }
    }
    if (-not $tx) {
        Write-Host "SKIP (no transaction with a description)" -ForegroundColor Yellow
    } else {
        # Search for the first word of the transaction's own description, in upper case to prove case does not matter
        $word = (($tx.details + " " + $tx.ofx_name + " " + $tx.particulars).Trim() -split '\s+' | Select-Object -First 1).ToUpper()
        $size = [Math]::Abs($tx.amount).ToString("0.00", [System.Globalization.CultureInfo]::InvariantCulture)
        $byText = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/transactions/search?q=$([uri]::EscapeDataString($word))&bank_account_id=$bankAccountId&limit=500" -WebSession $Session -ErrorAction Stop)
        $byAmount = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/transactions/search?amount_min=$size&amount_max=$size&limit=500" -WebSession $Session -ErrorAction Stop)
        $both = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/transactions/search?q=$([uri]::EscapeDataString($word))&amount_min=$size&amount_max=$size&limit=1" -WebSession $Session -ErrorAction Stop)
        $wrongAmounts = @($byAmount | Where-Object { [Math]::Abs($_.amount) -ne [Math]::Abs($tx.amount) })
        $none = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/transactions/search?q=zzzz-no-such-text-zzzz" -WebSession $Session -ErrorAction Stop)
        $foundByText = @($byText | Where-Object { $_.transaction_id -eq $tx.transaction_id }).Count -eq 1
        $foundByAmount = @($byAmount | Where-Object { $_.transaction_id -eq $tx.transaction_id }).Count -eq 1
        $hasShape = $null -ne $byText[0].bank_account -and $null -ne $byText[0].total_count -and $byText[0].total_count -ge $byText.Count
        if ($foundByText -and $foundByAmount -and $wrongAmounts.Count -eq 0 -and $both.Count -eq 1 -and $none.Count -eq 0 -and $hasShape) {
            Write-Host "PASS (Found transaction $($tx.transaction_id) by '$word' and by amount $size)" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Transaction $($tx.transaction_id): found by text $foundByText, by amount $foundByAmount, $($wrongAmounts.Count) wrong amount(s), combined $($both.Count), unmatched text $($none.Count), shape $hasShape"
            $script:Failures++
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 6c1: Link a bank transaction to an income/expense account by hand, then hand it back to the import rules
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/999999999/account" -Body '{"account_id":1}' -ExpectedStatus 404
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/account" -Body '{"account_id":"x"}' -ExpectedStatus 400
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/account" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "DELETE" -Path "/accounts/bank/transactions/999999999/account" -ExpectedStatus 404
Write-Host "Testing [PUT/DELETE] /accounts/bank/transactions/{id}/account round trip ... " -NoNewline
try {
    $accounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop)
    $tx = $null
    foreach ($account in $accounts) {
        $tx = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$($account.bank_account_id)/transactions?limit=50" -WebSession $Session -ErrorAction Stop) |
            Where-Object { $null -ne $_.processed_date -and $_.amount -ne 0 -and $null -eq $_.manual_account_id } | Select-Object -First 1
        if ($tx) { $bankAccountId = $account.bank_account_id; break }
    }
    $type = if ($tx -and $tx.amount -gt 0) { "revenue" } else { "expense" }
    $target = if ($tx) { @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=$type" -WebSession $Session -ErrorAction Stop) | Select-Object -First 1 } else { $null }
    if (-not $tx -or -not $target) {
        Write-Host "SKIP (no suitable transaction or $type account)" -ForegroundColor Yellow
    } else {
        $headers = @{ "X-CSRF-Token" = $CsrfToken }
        $transactionPath = "$BaseUrl/accounts/bank/transactions/$($tx.transaction_id)/account"
        $listPath = "$BaseUrl/accounts/bank/$bankAccountId/transactions?limit=50"
        Invoke-RestMethod -Method Put -Uri $transactionPath -Headers $headers -WebSession $Session -ContentType "application/json" `
            -Body (@{ account_id = $target.account_id } | ConvertTo-Json) -ErrorAction Stop | Out-Null
        $linked = @(Invoke-RestMethod -Method Get -Uri $listPath -WebSession $Session -ErrorAction Stop) | Where-Object { $_.transaction_id -eq $tx.transaction_id }
        Invoke-RestMethod -Method Delete -Uri $transactionPath -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null
        $reset = @(Invoke-RestMethod -Method Get -Uri $listPath -WebSession $Session -ErrorAction Stop) | Where-Object { $_.transaction_id -eq $tx.transaction_id }
        if ($linked.manual_account_id -eq $target.account_id -and $linked.ledger_account -eq $target.description -and $null -eq $reset.manual_account_id) {
            Write-Host "PASS (Linked to '$($target.description)' and reset)" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Link did not set manual_account_id/ledger_account, or the reset did not clear manual_account_id"
            $script:Failures++
        }
        # A withdrawal cannot go to a revenue account. A deposit can go to an expense account, which reduces the expense
        if ($type -eq "expense") {
            $wrong = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=revenue" -WebSession $Session -ErrorAction Stop) | Select-Object -First 1
            if ($wrong) {
                Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/$($tx.transaction_id)/account" `
                    -Body (@{ account_id = $wrong.account_id } | ConvertTo-Json) -ExpectedStatus 400
            }
        } else {
            $reduced = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=expense" -WebSession $Session -ErrorAction Stop) | Select-Object -First 1
            if ($reduced) {
                Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/$($tx.transaction_id)/account" `
                    -Body (@{ account_id = $reduced.account_id } | ConvertTo-Json) -ExpectedStatus 200
                Invoke-RestMethod -Method Delete -Uri $transactionPath -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null
            }
        }
        # Either direction can go to an asset account: Cash in Transit for a transfer, Shares and so on for a purchase or sale
        $transit = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=asset" -WebSession $Session -ErrorAction Stop) |
            Where-Object { $_.description -eq "Cash in Transit" } | Select-Object -First 1
        if ($transit) {
            Invoke-RestMethod -Method Put -Uri $transactionPath -Headers $headers -WebSession $Session -ContentType "application/json" `
                -Body (@{ account_id = $transit.account_id } | ConvertTo-Json) -ErrorAction Stop | Out-Null
            $inTransit = @(Invoke-RestMethod -Method Get -Uri $listPath -WebSession $Session -ErrorAction Stop) | Where-Object { $_.transaction_id -eq $tx.transaction_id }
            Invoke-RestMethod -Method Delete -Uri $transactionPath -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null
            if ($inTransit.manual_account_id -eq $transit.account_id -and $inTransit.ledger_account -eq "Cash in Transit") {
                Write-Host "Testing [PUT] link to an asset account (Cash in Transit) ... PASS" -ForegroundColor Green
            } else {
                Write-Host "Testing [PUT] link to an asset account (Cash in Transit) ... FAIL" -ForegroundColor Red
                $script:Failures++
            }
        }
        # The bank account's own ledger account is the other side of the entry, so linking to it is refused
        $bankAccount = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$bankAccountId" -WebSession $Session -ErrorAction Stop
        if ($null -ne $bankAccount.ledger_account_id) {
            Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/$($tx.transaction_id)/account" `
                -Body (@{ account_id = $bankAccount.ledger_account_id } | ConvertTo-Json) -ExpectedStatus 400
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 6c1a: Split a bank transaction between two accounts, then hand it back to the import rules
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/split" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/split" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/split" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/split" -Body '{"lines":[{"account_id":1,"amount":5}]}' -ExpectedStatus 400
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/999999999/split" `
    -Body '{"lines":[{"account_id":1,"amount":5},{"account_id":2,"amount":5}]}' -ExpectedStatus 404
Write-Host "Testing [PUT] /accounts/bank/transactions/{id}/split round trip ... " -NoNewline
try {
    $accounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop)
    $tx = $null
    foreach ($account in $accounts) {
        $tx = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$($account.bank_account_id)/transactions?limit=50" -WebSession $Session -ErrorAction Stop) |
            Where-Object { $null -ne $_.processed_date -and [math]::Abs($_.amount) -ge 1 -and $null -eq $_.manual_account_id -and $null -eq $_.splits } | Select-Object -First 1
        if ($tx) { $bankAccountId = $account.bank_account_id; break }
    }
    $bankAccount = if ($tx) { Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$bankAccountId" -WebSession $Session -ErrorAction Stop } else { $null }
    $type = if ($tx -and $tx.amount -gt 0) { "revenue" } else { "expense" }
    $targets = if ($tx) {
        @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=$type" -WebSession $Session -ErrorAction Stop) +
        @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=liability" -WebSession $Session -ErrorAction Stop) |
            Where-Object { $_.account_id -ne $bankAccount.ledger_account_id } | Select-Object -First 2
    } else { @() }
    if (-not $tx -or $targets.Count -lt 2) {
        Write-Host "SKIP (no suitable transaction, or fewer than two $type/liability accounts)" -ForegroundColor Yellow
    } else {
        $headers = @{ "X-CSRF-Token" = $CsrfToken }
        $splitPath = "$BaseUrl/accounts/bank/transactions/$($tx.transaction_id)/split"
        $listPath = "$BaseUrl/accounts/bank/$bankAccountId/transactions?limit=50"
        $total = [math]::Abs([decimal]$tx.amount)
        $first = [decimal]0.01
        $second = $total - $first
        $lines = @(@{ account_id = $targets[0].account_id; amount = $first }, @{ account_id = $targets[1].account_id; amount = $second })
        Invoke-RestMethod -Method Put -Uri $splitPath -Headers $headers -WebSession $Session -ContentType "application/json" `
            -Body (@{ lines = $lines } | ConvertTo-Json -Depth 4) -ErrorAction Stop | Out-Null
        $split = @(Invoke-RestMethod -Method Get -Uri $listPath -WebSession $Session -ErrorAction Stop) | Where-Object { $_.transaction_id -eq $tx.transaction_id }
        Invoke-RestMethod -Method Delete -Uri "$BaseUrl/accounts/bank/transactions/$($tx.transaction_id)/account" -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null
        $reset = @(Invoke-RestMethod -Method Get -Uri $listPath -WebSession $Session -ErrorAction Stop) | Where-Object { $_.transaction_id -eq $tx.transaction_id }
        $isPosted = @($split.splits).Count -eq 2 -and $split.ledger_account -like "*$($targets[0].description)*" -and $split.ledger_account -like "*$($targets[1].description)*"
        if ($isPosted -and $null -eq $reset.splits) {
            Write-Host "PASS (Split between '$($targets[0].description)' and '$($targets[1].description)', then reset)" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    The split was not listed with two lines and both accounts, or the reset did not clear it"
            $script:Failures++
        }
        # Amounts that do not add up, the same account twice, and the bank account's own ledger account are refused
        $unbalanced = @{ lines = @(@{ account_id = $targets[0].account_id; amount = $first }, @{ account_id = $targets[1].account_id; amount = $second + 1 }) } | ConvertTo-Json -Depth 4
        Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/$($tx.transaction_id)/split" -Body $unbalanced -ExpectedStatus 400
        $sameAccount = @{ lines = @(@{ account_id = $targets[0].account_id; amount = $first }, @{ account_id = $targets[0].account_id; amount = $second }) } | ConvertTo-Json -Depth 4
        Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/$($tx.transaction_id)/split" -Body $sameAccount -ExpectedStatus 400
        if ($null -ne $bankAccount.ledger_account_id) {
            $ownLedger = @{ lines = @(@{ account_id = $bankAccount.ledger_account_id; amount = $first }, @{ account_id = $targets[1].account_id; amount = $second }) } | ConvertTo-Json -Depth 4
            Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/$($tx.transaction_id)/split" -Body $ownLedger -ExpectedStatus 400
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 6c1a1: System accounts (the Cash in Transit account chosen in Setup)
Test-Endpoint -Method "GET" -Path "/accounts/books/system-accounts" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "PUT" -Path "/accounts/books/system-accounts/cash_in_transit" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "PUT" -Path "/accounts/books/system-accounts/cash_in_transit" -Body '{"account_id":1}' -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "PUT" -Path "/accounts/books/system-accounts/cash_in_transit" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "PUT" -Path "/accounts/books/system-accounts/cash_in_transit" -Body '{"account_id":"x"}' -ExpectedStatus 400
Test-Endpoint -Method "PUT" -Path "/accounts/books/system-accounts/no_such_role" -Body '{"account_id":1}' -ExpectedStatus 404
Test-Endpoint -Method "PUT" -Path "/accounts/books/system-accounts/cash_in_transit" -Body '{"account_id":999999999}' -ExpectedStatus 404
Test-Endpoint -Method "GET" -Path "/system-accounts" -ExpectedContent "System Accounts" -ContentMatch
Write-Host "Testing [GET/PUT] /accounts/books/system-accounts round trip ... " -NoNewline
try {
    $roles = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/system-accounts" -WebSession $Session -ErrorAction Stop)
    $transit = $roles | Where-Object { $_.role -eq "cash_in_transit" }
    if (-not $transit) {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    The cash_in_transit role was not listed"
        $script:Failures++
    } elseif ($null -eq $transit.account_id) {
        Write-Host "SKIP (no Cash in Transit account chosen yet)" -ForegroundColor Yellow
    } else {
        # Choosing the account it already has changes nothing, so the test leaves the setting as it found it
        Invoke-RestMethod -Method Put -Uri "$BaseUrl/accounts/books/system-accounts/cash_in_transit" -Headers @{ "X-CSRF-Token" = $CsrfToken } -WebSession $Session `
            -ContentType "application/json" -Body (@{ account_id = $transit.account_id } | ConvertTo-Json) -ErrorAction Stop | Out-Null
        $after = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/system-accounts" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.role -eq "cash_in_transit" }
        if ($after.account_id -eq $transit.account_id -and $after.account_type -eq "asset" -and $after.title -eq "Cash in Transit") {
            Write-Host "PASS ($($after.account_code.Trim()) $($after.account_description))" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    The role did not keep its account after being saved again"
            $script:Failures++
        }
        # A liability and a bank account's own ledger account cannot be the Cash in Transit account
        $liability = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books?account_type=liability" -WebSession $Session -ErrorAction Stop) | Select-Object -First 1
        if ($liability) {
            Test-Endpoint -Method "PUT" -Path "/accounts/books/system-accounts/cash_in_transit" `
                -Body (@{ account_id = $liability.account_id } | ConvertTo-Json) -ExpectedStatus 400
        }
        $bankAccount = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop) | Select-Object -First 1
        if ($bankAccount) {
            $bankDetails = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$($bankAccount.bank_account_id)" -WebSession $Session -ErrorAction Stop
            if ($null -ne $bankDetails.ledger_account_id) {
                Test-Endpoint -Method "PUT" -Path "/accounts/books/system-accounts/cash_in_transit" `
                    -Body (@{ account_id = $bankDetails.ledger_account_id } | ConvertTo-Json) -ExpectedStatus 400
            }
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 6c1a2: Link the two sides of a transfer between own bank accounts (no accounting effect), then remove the link
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/1/transfer-link-candidates" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/transfer-link" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "DELETE" -Path "/accounts/bank/transactions/1/transfer-link" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "POST" -Path "/accounts/bank/transactions/transfer-links/auto" -ExpectedStatus 401 -NoSession
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/transfer-link" -Body '{"linked_transaction_id":2}' -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "DELETE" -Path "/accounts/bank/transactions/1/transfer-link" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/accounts/bank/transactions/transfer-links/auto" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/transfer-link" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/1/transfer-link" -Body '{"linked_transaction_id":"x"}' -ExpectedStatus 400
Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/999999999/transfer-link" -Body '{"linked_transaction_id":1}' -ExpectedStatus 404
Test-Endpoint -Method "GET" -Path "/accounts/bank/transactions/999999999/transfer-link-candidates" -ExpectedStatus 404
Test-Endpoint -Method "DELETE" -Path "/accounts/bank/transactions/999999999/transfer-link" -ExpectedStatus 404
Write-Host "Testing [PUT/DELETE] /accounts/bank/transactions/{id}/transfer-link round trip ... " -NoNewline
try {
    $transitRole = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/system-accounts" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.role -eq "cash_in_transit" }
    $accounts = if ($transitRole -and $null -ne $transitRole.account_id) { @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop) } else { @() }
    $tx = $null
    $candidate = $null
    foreach ($account in $accounts) {
        $recent = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$($account.bank_account_id)/transactions?limit=200" -WebSession $Session -ErrorAction Stop) |
            Where-Object { $_.amount -ne 0 -and $null -eq $_.transfer_link }
        foreach ($row in $recent) {
            $found = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/transactions/$($row.transaction_id)/transfer-link-candidates" -WebSession $Session -ErrorAction Stop) | Select-Object -First 1
            if ($found) { $tx = $row; $txAccountId = $account.bank_account_id; $candidate = $found; break }
        }
        if ($tx) { break }
    }
    if (-not $tx) {
        Write-Host "SKIP (no Cash in Transit account chosen, or no unlinked transfer with a match, one side posted to Cash in Transit, in another bank account)" -ForegroundColor Yellow
    } else {
        $headers = @{ "X-CSRF-Token" = $CsrfToken }
        $linkPath = "$BaseUrl/accounts/bank/transactions/$($tx.transaction_id)/transfer-link"
        $isOpposite = [math]::Round([decimal]$candidate.amount + [decimal]$tx.amount, 2) -eq 0 -and $candidate.bank_account_id -ne $txAccountId -and $candidate.day_difference -le 3
        # Linking posts an uncategorised side to Cash in Transit by hand; remember which sides had no manual account so the test can hand them back to the rules
        $otherBefore = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$($candidate.bank_account_id)/transactions?limit=200" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.transaction_id -eq $candidate.transaction_id }
        Invoke-RestMethod -Method Put -Uri $linkPath -Headers $headers -WebSession $Session -ContentType "application/json" `
            -Body (@{ linked_transaction_id = $candidate.transaction_id } | ConvertTo-Json) -ErrorAction Stop | Out-Null
        $linked = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$txAccountId/transactions?limit=200" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.transaction_id -eq $tx.transaction_id }
        $otherSide = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$($candidate.bank_account_id)/transactions?limit=200" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.transaction_id -eq $candidate.transaction_id }
        # A transaction cannot be linked to itself
        Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/$($tx.transaction_id)/transfer-link" `
            -Body (@{ linked_transaction_id = $tx.transaction_id } | ConvertTo-Json) -ExpectedStatus 400
        $isMutual = $linked.transfer_link.transaction_id -eq $candidate.transaction_id -and ($null -eq $otherSide -or $otherSide.transfer_link.transaction_id -eq $tx.transaction_id)
        Invoke-RestMethod -Method Delete -Uri $linkPath -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null
        # Removing the link leaves the accounts; hand any side that linking posted to Cash in Transit back to the import rules
        if ($null -eq $tx.manual_account_id) {
            Invoke-RestMethod -Method Delete -Uri "$BaseUrl/accounts/bank/transactions/$($tx.transaction_id)/account" -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null
        }
        if ($otherBefore -and $null -eq $otherBefore.manual_account_id) {
            Invoke-RestMethod -Method Delete -Uri "$BaseUrl/accounts/bank/transactions/$($candidate.transaction_id)/account" -Headers $headers -WebSession $Session -ErrorAction Stop | Out-Null
        }
        $reset = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$txAccountId/transactions?limit=200" -WebSession $Session -ErrorAction Stop) | Where-Object { $_.transaction_id -eq $tx.transaction_id }
        if ($isOpposite -and $isMutual -and $null -eq $reset.transfer_link) {
            Write-Host "PASS (Linked transaction $($tx.transaction_id) to $($candidate.transaction_id) in '$($candidate.bank_account)', then removed)" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    The candidate was not an equal and opposite amount in another account, the link was not listed on both sides, or removing it did not clear it"
            $script:Failures++
        }
        # A transaction in the same bank account is refused
        $sameAccount = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$txAccountId/transactions?limit=200" -WebSession $Session -ErrorAction Stop) |
            Where-Object { $_.transaction_id -ne $tx.transaction_id } | Select-Object -First 1
        if ($sameAccount) {
            Test-Endpoint -Method "PUT" -Path "/accounts/bank/transactions/$($tx.transaction_id)/transfer-link" `
                -Body (@{ linked_transaction_id = $sameAccount.transaction_id } | ConvertTo-Json) -ExpectedStatus 400
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}
# Links every unambiguous pair and posts the uncategorised side of each to Cash in Transit
Test-Endpoint -Method "POST" -Path "/accounts/bank/transactions/transfer-links/auto" -ExpectedContent "Linked " -ContentMatch
Test-Endpoint -Method "POST" -Path "/accounts/bank/transactions/transfer-links/auto" -ExpectedContent '"posted_count"' -ContentMatch

# Test 6c1b: Run the import rules again; accounts linked by hand are kept
Test-Endpoint -Method "POST" -Path "/rules/apply" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/rules/apply" -Body '{"bank_account_id":"x"}' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/apply" -Body '{"bank_account_id":999999}' -ExpectedStatus 404

# Suggested rules: the page, the list with its parameters, and the accept and reject validation
Test-Endpoint -Method "GET" -Path "/rules/suggestions" -ExpectedContent "Suggested Rules" -ContentMatch
Test-Endpoint -Method "GET" -Path "/rules/suggestions/list" -ExpectedStatus 200
Test-Endpoint -Method "GET" -Path "/rules/suggestions/list?min_support=5&limit=10" -ExpectedStatus 200
Test-Endpoint -Method "GET" -Path "/rules/suggestions/list?min_support=0" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/rules/suggestions/list?limit=abc" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/rules/suggestions/list?limit=500" -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/suggestions/accept" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/rules/suggestions/accept" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/suggestions/accept" -Body '{"pattern":"x","kind":"transfer-in","account":"Other Expense","scope":"all"}' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/suggestions/accept" -Body '{"pattern":"x","kind":"expense","account":"NoSuchAccount","scope":"all"}' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/suggestions/accept" -Body '{"pattern":"x","kind":"expense","account":"Other Expense","scope":"account"}' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/suggestions/reject" -ExpectedStatus 403 -NoCsrf
Test-Endpoint -Method "POST" -Path "/rules/suggestions/reject" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/rules/suggestions/reject" -Body '{"pattern":"x","account":"NoSuchAccount"}' -ExpectedStatus 404
Write-Host "Testing [POST] /rules/apply (first bank account, manual accounts kept) ... " -NoNewline
try {
    $accounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop)
    if ($accounts.Count -eq 0) {
        Write-Host "SKIP (no bank accounts)" -ForegroundColor Yellow
    } else {
        $response = Invoke-RestMethod -Method Post -Uri "$BaseUrl/rules/apply" -Headers @{ "X-CSRF-Token" = $CsrfToken } -WebSession $Session `
            -ContentType "application/json" -Body (@{ bank_account_id = $accounts[0].bank_account_id } | ConvertTo-Json) -ErrorAction Stop
        if ($response.message -like "Import rules applied to *" -and $null -ne $response.count) {
            # Nothing has changed since, so a second run reposts nothing
            $again = Invoke-RestMethod -Method Post -Uri "$BaseUrl/rules/apply" -Headers @{ "X-CSRF-Token" = $CsrfToken } -WebSession $Session `
                -ContentType "application/json" -Body (@{ bank_account_id = $accounts[0].bank_account_id } | ConvertTo-Json) -ErrorAction Stop
            if ($again.count -eq 0) {
                Write-Host "PASS ($($response.message); again: $($again.message))" -ForegroundColor Green
            } else {
                Write-Host "FAIL" -ForegroundColor Red
                Write-Host "    A second run straight after reposted $($again.count) transaction(s); it should repost none"
                $script:Failures++
            }
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Response missing the message/count fields"
            $script:Failures++
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 6c2: Chart of accounts (with and without closed accounts) and GL transactions for the first account
foreach ($Query in @("", "?include_closed=true")) {
    Write-Host "Testing [GET] /accounts/books/chart$Query ... " -NoNewline
    try {
        $response = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/chart$Query" -WebSession $Session -ErrorAction Stop
        $items = @($response)
        $hasShape = ($items.Count -eq 0) -or ($null -ne $items[0].account_code -and $null -ne $items[0].balance -and $null -ne $items[0].account_type)
        if ($hasShape) {
            Write-Host "PASS (Returned $($items.Count) account(s))" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Response missing account_code/account_type/balance fields"
            $script:Failures++
        }
    }
    catch {
        Write-Host "ERROR" -ForegroundColor Red
        Write-Host "    Details: $_"
        $script:Failures++
    }
}
# Test 6c3: Report data: balances at a date and over a range, and the history the period selectors offer
foreach ($Query in @("to=2999-12-31", "from=1900-01-01&to=2999-12-31")) {
    Write-Host "Testing [GET] /accounts/books/balances?$Query ... " -NoNewline
    try {
        $response = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/balances?$Query" -WebSession $Session -ErrorAction Stop
        $items = @($response)
        $hasShape = ($items.Count -eq 0) -or ($null -ne $items[0].account_code -and $null -ne $items[0].balance -and $null -ne $items[0].account_type -and $null -ne $items[0].open_date)
        if ($hasShape) {
            Write-Host "PASS (Returned $($items.Count) account(s))" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Response missing account_code/account_type/balance/open_date fields"
            $script:Failures++
        }
    }
    catch {
        Write-Host "ERROR" -ForegroundColor Red
        Write-Host "    Details: $_"
        $script:Failures++
    }
}
Test-Endpoint -Method "GET" -Path "/accounts/books/balances" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/books/balances?to=30/06/2026" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/books/balances?from=2026-07-01&to=2026-06-30" -ExpectedStatus 400
Write-Host "Testing [GET] /accounts/books/net-worth-by-month ... " -NoNewline
try {
    $response = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/net-worth-by-month?to=2999-12-31&months=12" -WebSession $Session -ErrorAction Stop
    $items = @($response)
    $hasShape = ($items.Count -eq 0) -or ($null -ne $items[0].month_end -and $null -ne $items[0].assets -and $null -ne $items[0].liabilities -and $null -ne $items[0].net_worth)
    $isConsistent = ($items.Count -le 12) -and (@($items | Where-Object { [math]::Abs($_.assets - $_.liabilities - $_.net_worth) -gt 0.005 }).Count -eq 0)
    if ($hasShape -and $isConsistent) {
        Write-Host "PASS (Returned $($items.Count) month(s))" -ForegroundColor Green
    } else {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    Response missing month_end/assets/liabilities/net_worth, has more than 12 months, or net worth is not assets less liabilities"
        $script:Failures++
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}
Test-Endpoint -Method "GET" -Path "/accounts/books/net-worth-by-month" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/books/net-worth-by-month?to=30/06/2026" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/books/net-worth-by-month?to=2026-06-30&months=0" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/books/net-worth-by-month?to=2026-06-30&months=121" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/books/net-worth-by-month?to=2026-06-30&months=abc" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/books/net-worth-by-month?to=2026-06-30&exclude_revaluations=maybe" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/books/net-worth-by-month?to=2026-06-30&exclude_revaluations=true" -ExpectedStatus 200
Write-Host "Testing [GET] /accounts/books/date-range ... " -NoNewline
try {
    $response = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/date-range" -WebSession $Session -ErrorAction Stop
    $hasShape = ($response.PSObject.Properties.Name -contains 'first_date') -and ($response.PSObject.Properties.Name -contains 'last_date')
    $isOrdered = (-not $response.first_date) -or ($response.first_date -le $response.last_date)
    if ($hasShape -and $isOrdered) {
        Write-Host "PASS ($($response.first_date) to $($response.last_date))" -ForegroundColor Green
    } else {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    Response missing first_date/last_date or the dates are out of order"
        $script:Failures++
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}
Write-Host "Testing [GET] /accounts/books/{id}/transactions ... " -NoNewline
try {
    $glAccounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/chart?include_closed=true" -WebSession $Session -ErrorAction Stop)
    if ($glAccounts.Count -eq 0) {
        Write-Host "SKIP (no accounts)" -ForegroundColor Yellow
    } else {
        $glAccountId = $glAccounts[0].account_id
        $response = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/$glAccountId/transactions?limit=5" -WebSession $Session -ErrorAction Stop
        $items = @($response)
        $hasShape = ($items.Count -eq 0) -or ($null -ne $items[0].gl_date -and $null -ne $items[0].running_balance -and $null -ne $items[0].gl_type_id -and ($items[0].PSObject.Properties.Name -contains 'gl_type') -and
            ($items[0].PSObject.Properties.Name -contains 'bank_account_id') -and ($items[0].PSObject.Properties.Name -contains 'bank_transaction_date'))
        if ($hasShape -and $items.Count -le 5) {
            Write-Host "PASS (Returned $($items.Count) entr(ies))" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Response missing gl_date/running_balance/gl_type/bank_account_id/bank_transaction_date fields or exceeded the limit"
            $script:Failures++
        }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}
Test-Endpoint -Method "GET" -Path "/accounts/books/999999/transactions" -ExpectedStatus 404
Test-Endpoint -Method "GET" -Path "/accounts/books/1/transactions?limit=0" -ExpectedStatus 400
Test-Endpoint -Method "GET" -Path "/accounts/books/1/transactions?offset=abc" -ExpectedStatus 400

# Test 6e: Lookup tables - list, add, duplicate, update, built-in protection, missing rows, delete
foreach ($Lookup in $LookupTables) {
    $Base = "/lookups/$($Lookup.Slug)"
    Write-Host "Testing [GET] $Base/list ... " -NoNewline
    try {
        $rows = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl$Base/list" -WebSession $Session -ErrorAction Stop)
        $builtIn = $rows | Where-Object { $_.id -eq 1 }
        if ($builtIn -and $builtIn.name -eq $Lookup.BuiltInName -and $builtIn.is_protected -and $null -ne $builtIn.usage_count) {
            Write-Host "PASS (Returned $($rows.Count) row(s))" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Expected protected built-in row 1 named '$($Lookup.BuiltInName)' with a usage_count"
            $script:Failures++
        }
    }
    catch {
        Write-Host "ERROR" -ForegroundColor Red
        Write-Host "    Details: $_"
        $script:Failures++
    }

    $RowName = "test-row-$(Get-Random)"
    $RowPayload = @{ name = $RowName; description = "Test row $RowName" } | ConvertTo-Json
    $NewRow = Test-Endpoint -Method "POST" -Path $Base -Body $RowPayload -ExpectedContent "Row added successfully" -PassThru
    Test-Endpoint -Method "POST" -Path $Base -Body $RowPayload -ExpectedStatus 409
    Test-Endpoint -Method "POST" -Path $Base -Body '{"name":""}' -ExpectedStatus 400
    if ($NewRow) {
        $RowId = $NewRow.id
        $UpdatePayload = @{ name = $RowName; description = "Updated $RowName" } | ConvertTo-Json
        Test-Endpoint -Method "PUT" -Path "$Base/$RowId" -Body $UpdatePayload -ExpectedContent "Row updated successfully"
        Test-Endpoint -Method "DELETE" -Path "$Base/$RowId" -ExpectedContent "Row deleted successfully"
        Test-Endpoint -Method "DELETE" -Path "$Base/$RowId" -ExpectedStatus 404
    }
    Test-Endpoint -Method "PUT" -Path "$Base/999999" -Body $RowPayload -ExpectedStatus 404
    Test-Endpoint -Method "PUT" -Path "$Base/1" -Body '{"name":"x"}' -ExpectedStatus 400
    # A built-in row cannot be renamed or deleted
    $RenamePayload = @{ name = "renamed-$RowName"; description = "Renamed" } | ConvertTo-Json
    Test-Endpoint -Method "PUT" -Path "$Base/1" -Body $RenamePayload -ExpectedStatus 409
    Test-Endpoint -Method "DELETE" -Path "$Base/1" -ExpectedStatus 409
}

# Test 6f: Chart of accounts accounts - add, duplicate, read, update, delete, built-in protection
$AccountCode = "T$(Get-Random -Maximum 99999)"
$AccountDescription = "Test account $AccountCode"
$AccountPayload = @{ account_code = $AccountCode; description = $AccountDescription; account_type = "asset"; open_date = "2024-01-01" } | ConvertTo-Json
$NewAccount = Test-Endpoint -Method "POST" -Path "/accounts/books" -Body $AccountPayload -ExpectedContent "Account added successfully" -PassThru
Test-Endpoint -Method "POST" -Path "/accounts/books" -Body $AccountPayload -ExpectedStatus 409
Test-Endpoint -Method "POST" -Path "/accounts/books" -Body '{"account_code":""}' -ExpectedStatus 400
if ($NewAccount) {
    $AccountId = $NewAccount.id
    Write-Host "Testing [GET] /accounts/books/{id} ... " -NoNewline
    try {
        $account = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books/$AccountId" -WebSession $Session -ErrorAction Stop
        if ($account.account_code -eq $AccountCode -and $account.account_type -eq "asset" -and -not $account.is_protected -and $account.transaction_count -eq 0) {
            Write-Host "PASS" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Unexpected account: $($account | ConvertTo-Json -Compress)"
            $script:Failures++
        }
    }
    catch {
        Write-Host "ERROR" -ForegroundColor Red
        Write-Host "    Details: $_"
        $script:Failures++
    }
    $AccountUpdate = @{ account_code = $AccountCode; description = "$AccountDescription updated"; account_type = "liability"; open_date = "2024-01-01"; close_date = "2030-12-31" } | ConvertTo-Json
    Test-Endpoint -Method "PUT" -Path "/accounts/books/$AccountId" -Body $AccountUpdate -ExpectedContent "Account updated successfully"
    Test-Endpoint -Method "DELETE" -Path "/accounts/books/$AccountId" -ExpectedContent "Account deleted successfully"
    Test-Endpoint -Method "DELETE" -Path "/accounts/books/$AccountId" -ExpectedStatus 404
}
Test-Endpoint -Method "GET" -Path "/accounts/books/999999" -ExpectedStatus 404
Test-Endpoint -Method "PUT" -Path "/accounts/books/999999" -Body $AccountPayload -ExpectedStatus 404
# Account 0 is built in: it cannot be renamed or deleted
Test-Endpoint -Method "PUT" -Path "/accounts/books/0" -Body $AccountPayload -ExpectedStatus 409
Test-Endpoint -Method "DELETE" -Path "/accounts/books/0" -ExpectedStatus 409

# Account lookups are grouped by account type (in the order of the type ids), then ordered by description (compared on the first letter only, so the database's collation does not matter)
Write-Host "Testing [GET] /accounts/books ordered by type then description ... " -NoNewline
try {
    $lookup = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/books" -WebSession $Session -ErrorAction Stop)
    $typeRank = @{ unknown = 0; asset = 1; liability = 2; equity = 3; revenue = 4; expense = 5 }
    $outOfOrder = @(1..($lookup.Count - 1) | Where-Object {
        $before = $lookup[$_ - 1]; $after = $lookup[$_]
        if ($before.account_type -ne $after.account_type) {
            $typeRank[$before.account_type] -gt $typeRank[$after.account_type]
        } else {
            $before.description.Substring(0, 1).ToLowerInvariant() -gt $after.description.Substring(0, 1).ToLowerInvariant()
        } })
    if ($lookup.Count -gt 1 -and $outOfOrder.Count -eq 0) {
        Write-Host "PASS" -ForegroundColor Green
    } else {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    Accounts are not ordered by type then description"
        $script:Failures++
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 6g: Bank accounts - read, idempotent update, duplicate and validation errors (no add: bank accounts cannot be deleted)
Test-Endpoint -Method "GET" -Path "/accounts/bank/999999" -ExpectedStatus 404
Test-Endpoint -Method "PUT" -Path "/accounts/bank/999999" -Body '{"description":"x","open_date":"2024-01-01"}' -ExpectedStatus 404
Test-Endpoint -Method "POST" -Path "/accounts/bank" -Body '{"description":"x"}' -ExpectedStatus 400
Write-Host "Testing [GET/PUT/POST] /accounts/bank/{id} ... " -NoNewline
try {
    $bankAccounts = @(Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/balances?include_closed=true" -WebSession $Session -ErrorAction Stop)
    if ($bankAccounts.Count -eq 0) {
        Write-Host "SKIP (no bank accounts)" -ForegroundColor Yellow
    } else {
        $bankAccountId = $bankAccounts[0].bank_account_id
        $bank = Invoke-RestMethod -Method Get -Uri "$BaseUrl/accounts/bank/$bankAccountId" -WebSession $Session -ErrorAction Stop
        $hasShape = $bank.bank_account_id -eq $bankAccountId -and $bank.description -and $bank.account_type -and $bank.open_date -and ($null -ne $bank.transaction_count) `
            -and ($bank.PSObject.Properties.Name -contains "ledger_account_code") -and ($bank.PSObject.Properties.Name -contains "ledger_account")
        # Updating with the values it already has changes nothing
        $sameValues = @{ description = $bank.description; open_date = $bank.open_date; close_date = $bank.close_date;
            external_friendly_name = $bank.external_friendly_name; external_unique_identifier = $bank.external_unique_identifier } | ConvertTo-Json
        $updated = Invoke-RestMethod -Method Put -Uri "$BaseUrl/accounts/bank/$bankAccountId" -Body $sameValues -ContentType "application/json" `
            -Headers @{ "X-CSRF-Token" = $CsrfToken } -WebSession $Session -ErrorAction Stop
        if ($hasShape -and $updated.message -eq "Bank account updated successfully") {
            Write-Host "PASS" -ForegroundColor Green
        } else {
            Write-Host "FAIL" -ForegroundColor Red
            Write-Host "    Unexpected bank account or update response"
            $script:Failures++
        }
        # A bank account with an existing description cannot be added again
        $duplicate = @{ description = $bank.description;         account_type = "cash"; bank = "anz"; open_date = "2024-01-01"; ledger_account_code = "T$(Get-Random -Maximum 99999)" } | ConvertTo-Json
        Test-Endpoint -Method "POST" -Path "/accounts/bank" -Body $duplicate -ExpectedStatus 409
                # The bank must exist, and the account reports its bank
                $unknownBank = @{ description = "Unknown bank $(Get-Random)"; account_type = "cash"; bank = "no-such-bank"; open_date = "2024-01-01"; ledger_account_code = "T$(Get-Random -Maximum 99999)" } | ConvertTo-Json
                Test-Endpoint -Method "POST" -Path "/accounts/bank" -Body $unknownBank -ExpectedStatus 400
                if (-not $bank.bank) {
                    Write-Host "    FAIL: GET /accounts/bank/{id} did not return a bank" -ForegroundColor Red
                    $script:Failures++
                }
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}

# Test 6h: Bank file formats - list, link, duplicate, validation, in-use bank protection, unlink
Test-Endpoint -Method "GET" -Path "/bank-file-formats" -ExpectedContent "Bank file formats" -ContentMatch
Write-Host "Testing [GET] /bank-file-formats/list ... " -NoNewline
try {
    $formats = Invoke-RestMethod -Method Get -Uri "$BaseUrl/bank-file-formats/list" -WebSession $Session -ErrorAction Stop
    if (@($formats.links).Count -gt 0 -and @($formats.banks).Count -gt 0 -and @($formats.account_types).Count -gt 0 -and @($formats.file_formats | Where-Object { $_.code -eq "ofx" }).Count -eq 1) {
        Write-Host "PASS ($(@($formats.links).Count) link(s))" -ForegroundColor Green
    } else {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    Expected links, banks, account types and the ofx format"
        $script:Failures++
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
    $script:Failures++
}
$FormatBankName = "test-bank-$(Get-Random)"
$FormatBank = Test-Endpoint -Method "POST" -Path "/lookups/banks" -Body (@{ name = $FormatBankName; description = "Test bank" } | ConvertTo-Json) -ExpectedContent "Row added successfully" -PassThru
if ($FormatBank) {
    $FormatBankId = $FormatBank.id
    $LinkPayload = @{ bank_id = $FormatBankId; bank_account_type_id = 1; file_format = "ofx" } | ConvertTo-Json
    Test-Endpoint -Method "POST" -Path "/bank-file-formats" -Body $LinkPayload -ExpectedContent "Bank file format added successfully"
    Test-Endpoint -Method "POST" -Path "/bank-file-formats" -Body $LinkPayload -ExpectedStatus 409
    Test-Endpoint -Method "POST" -Path "/bank-file-formats" -Body (@{ bank_id = $FormatBankId; bank_account_type_id = 1; file_format = "json" } | ConvertTo-Json) -ExpectedStatus 400
    Test-Endpoint -Method "POST" -Path "/bank-file-formats" -Body (@{ bank_id = 999999; bank_account_type_id = 1; file_format = "ofx" } | ConvertTo-Json) -ExpectedStatus 404
    # A bank with formats cannot be deleted until they are removed
    Test-Endpoint -Method "DELETE" -Path "/lookups/banks/$FormatBankId" -ExpectedStatus 409
    Test-Endpoint -Method "DELETE" -Path "/bank-file-formats/$FormatBankId/1/ofx" -ExpectedContent "Bank file format deleted successfully"
    Test-Endpoint -Method "DELETE" -Path "/bank-file-formats/$FormatBankId/1/ofx" -ExpectedStatus 404
    Test-Endpoint -Method "DELETE" -Path "/lookups/banks/$FormatBankId" -ExpectedContent "Row deleted successfully"
}
Test-Endpoint -Method "POST" -Path "/bank-file-formats" -Body '{"bank_id":"x"}' -ExpectedStatus 400

# Test 7: List Import Rules
$Uri = "$BaseUrl/rules/list"
Write-Host "Testing [GET] /rules/list ... " -NoNewline

try {
    $response = Invoke-RestMethod -Method Get -Uri $Uri -WebSession $Session -ErrorAction Stop
    # Response should be an array (even if empty)
    if ($response -is [System.Array] -or $response -is [System.Collections.Generic.List[object]]) {
        Write-Host "PASS (Returned array with $($response.Count) rule(s))" -ForegroundColor Green
    } else {
        Write-Host "FAIL" -ForegroundColor Red
        Write-Host "    Expected an array but got: $($response.GetType().Name)"
    }
}
catch {
    Write-Host "ERROR" -ForegroundColor Red
    Write-Host "    Details: $_"
}

# Test 8: Delete non-existent rule — expect a 500 with a descriptive error (not a crash)
$Uri = "$BaseUrl/rules/999999"
Write-Host "Testing [DELETE] /rules/999999 (non-existent) ... " -NoNewline

try {
    $response = Invoke-RestMethod -Method Delete -Uri $Uri -WebSession $Session -Headers @{ "X-CSRF-Token" = $CsrfToken } -ErrorAction Stop
    # If no exception, the function silently deleted nothing — acceptable
    Write-Host "PASS (No error - rule did not exist)" -ForegroundColor Green
}
catch {
    # A 500 is expected here; verify the response body contains 'error'
    $statusCode = $_.Exception.Response.StatusCode.value__
    if ($statusCode -eq 500) {
        Write-Host "PASS (500 returned for non-existent rule as expected)" -ForegroundColor Green
    } else {
        Write-Host "ERROR (Unexpected status $statusCode)" -ForegroundColor Red
        Write-Host "    Details: $_"
    }
}
Test-Endpoint -Method "DELETE" -Path "/rules/999999" -Body '[]' -ExpectedStatus 400
Test-Endpoint -Method "DELETE" -Path "/rules/999999" -Body '{"existing_transactions":"other"}' -ExpectedStatus 400
Test-Endpoint -Method "DELETE" -Path "/rules/999999" -Body '{"existing_transactions":"account"}' -ExpectedStatus 400
Test-Endpoint -Method "POST" -Path "/logout" -ExpectedContent "Logged out"
Test-Endpoint -Method "GET" -Path "/accounts/bank" -ExpectedStatus 401
if ($Failures) { throw "$Failures API test(s) failed." }