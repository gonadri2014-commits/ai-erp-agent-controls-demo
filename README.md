# AI agent on an ERP: the controls finance needs

[Español](README.es.md)

A small, runnable example of an AI agent that classifies bank statement lines
and proposes journal entries in an ERP, built around the controls a finance
team and its auditors would ask for. All data is invented. The ERP is
simulated in memory, so it runs offline in a few seconds with no API key.

## The business problem

ERP vendors now let AI agents work inside the ledger through MCP servers and
connectors. That makes it easy to have an agent book bank fees, interest or
customer receipts. It also raises questions that a demo of "the agent posted
the entry" does not answer:

- **Who approved it?** If the agent uses a user with posting rights, the agent
  is preparer and approver at the same time.
- **What did the agent do, and why, when the auditors ask?** Connector logs
  are short lived. At the time of writing, NetSuite's AI Connector Service
  keeps its execution log for 21 days in production (7 in sandbox). The change
  itself stays in the system notes, but under the user whose role the agent
  used, without the reasoning. The year-end audit comes months later.
- **What happens on a retry?** A timeout after a write, and the agent books the
  same line twice.
- **Who can change who?** An admin who can grant roles can also grant one to
  themselves, and a denied attempt usually leaves no trace the auditor can
  read.
- **What does it cost?** Model tokens are one bill. Some ERP MCP servers meter
  each tool call separately (Dynamics 365's ERP MCP server lists 0.1 credits per
  call for agents built outside Copilot Studio).

Vendor figures are as of December 2026. Check the vendor's current
documentation before relying on them.

## What the example does

```mermaid
flowchart LR
    B[Bank lines<br/>CSV] --> A[Agent<br/>role: ai_agent]
    A -->|line + chart of accounts| M[Model<br/>mock or Claude API]
    M -->|JSON proposal| V{Validate}
    V -->|invalid, unsure<br/>or suspense| H[Manual review]
    V -->|ok| E[(Simulated ERP)]
    A -. idempotency key .-> E
    E -->|proposed entry| R[GL analyst<br/>role: gl_analyst]
    R -->|approve / reject| E
    A --> L[[External audit log<br/>hash chain, no expiry]]
    R --> L
    U[IT admin<br/>role: admin] -->|grant / change roles| E
    E -->|denied attempts,<br/>role changes| L
    L --> X[Auditor report<br/>CSV]
    A --> C[Cost meter<br/>tokens + ERP calls]
```

Five controls, each in its own module:

| Control | Where | What it does |
|---|---|---|
| Own role, propose only | `erp.py` | The agent's role can read accounts and propose entries. Only the analyst's role can post. The ERP also refuses an approval by the user who proposed the entry, whatever their role. |
| Users and roles | `erp.py` | Four roles: preparer (`ai_agent`), approver (`gl_analyst`), `admin` and read-only `auditor`. Only an admin grants or changes roles, and never their own. Every denied attempt goes to the audit log with the user and role. |
| External audit log | `audit.py` | Append-only JSON Lines file kept outside the ERP. Each record stores the hash of the previous one, so an edited or deleted record breaks the chain. It records who did what, when and under which role: the model's reply, the rationale, each decision, denied attempts and role changes. `--verify` checks the chain, and each run writes a CSV for the auditor. |
| Idempotency key | `idempotency.py`, `erp.py` | Each write carries a key built from the source line and the action. Sending the same key again returns the existing entry instead of a new one. |
| Cost per call | `cost.py` | Counts model tokens and ERP tool calls separately. Prices are inputs, not constants. |

The agent never trusts the model's text. `agent.py` checks that the reply is
JSON, that both accounts exist, that cash moves in the direction of the bank
line and that the amount matches it exactly. Anything that fails, or comes
back with low confidence, goes to a person instead of the ERP.

## Run it

Python 3.11 or later. No packages needed for the default mode.

```bash
git clone https://github.com/gonadri2014-commits/ai-erp-agent-controls-demo.git
cd ai-erp-agent-controls-demo
python3 -m erp_agent_demo
```

Output:

```text
1. Users and roles at the start (recorded in the audit log)
   agent.bank-recon   ai_agent    accounts.read, journal.propose
   gl.analyst         gl_analyst  accounts.read, journal.approve
   it.admin           admin       users.manage

2. The agent reads 8 unbooked bank lines (model: mock)
   B-001        -25.00  proposed JE-0001: Dr 6100 / Cr 1010
   B-002        412.37  proposed JE-0002: Dr 1010 / Cr 7100
   B-003        -15.00  proposed JE-0003: Dr 6100 / Cr 1010
   B-004     12,450.00  proposed JE-0004: Dr 1010 / Cr 1200
   B-005    -38,200.00  proposed JE-0005: Dr 2100 / Cr 1010
   B-006       -132.80  proposed JE-0006: Dr 7200 / Cr 1010
   B-007     -2,000.00  to manual review: low confidence (0.30): The description does not identify the counterparty or the purpose.
   B-008     -1,500.00  to manual review: low confidence (0.45): Loan payment: the split between principal and interest is not on the bank line.

3. A network error makes the agent run B-001 again
   B-001: already_proposed as JE-0001, entries in the ERP: 6

4. The analyst reviews the proposals
   B-001: JE-0001 posted by gl.analyst
   B-002: JE-0002 posted by gl.analyst
   B-003: JE-0003 posted by gl.analyst
   B-004: JE-0004 posted by gl.analyst
   B-005: JE-0005 rejected by gl.analyst
   B-006: JE-0006 posted by gl.analyst

5. Access controls at work
   agent.bank-recon tries to approve JE-0001: denied, agent.bank-recon (ai_agent) lacks journal.approve
   it.admin tries to make itself an approver: denied, it.admin cannot change their own access
   it.admin gives ext.auditor the read-only auditor role: done

6. Posted balances (debit positive)
   1010 Cash - operating account        12,689.57
   1200 Accounts receivable            -12,450.00
   6100 Bank fees                           40.00
   7100 Interest income                   -412.37
   7200 Foreign exchange loss              132.80

7. 30 days later, when the auditors ask
   ERP execution log (21-day retention): 13 records, now 0
   External audit log: 28 records, chain intact
   Auditor report: 19 rows (approvals 5, rejections 1, denied attempts 2, access changes 1)

8. What the run consumed
   Model calls: 9 (1612 input tokens, 438 output tokens), model cost USD 0.0000
   ERP calls: 16, ERP credits: 1.6

Audit log written to out/audit_log.jsonl
Auditor report written to out/auditor_report.csv
```

What to notice:

- **B-005** is payroll. The agent proposed it, and the analyst rejected it
  because payroll is booked from the payroll journal. It never reached the
  ledger.
- **B-007 and B-008** went to a person. The model could not tell what the
  transfer was, or how to split the loan payment.
- **Step 3**: the retry returns the entry that already exists. The ERP still
  has 6 entries.
- **Step 5**: the agent tries to approve its own proposal and the admin tries
  to make itself an approver. Both are refused and both attempts are logged.
- **Step 7**: after 30 days the ERP's own log is empty. The external log still
  answers what the agent did, why, who approved it and who tried something
  they were not allowed to do.

Open `out/audit_log.jsonl` to read every step, and `out/auditor_report.csv`
for the same history as a table. To check that nobody edited the log:

```bash
python3 -m erp_agent_demo --verify out/audit_log.jsonl
```

The demo starts a new log on each run.

### With a real model

The model is behind a small interface (`ModelClient` in `llm.py`), so another
provider takes one class. The example includes the Claude API:

```bash
pip install anthropic
ant auth login            # or set ANTHROPIC_API_KEY
export LLM_MODEL=<model ID from the provider's docs>
python3 -m erp_agent_demo --provider anthropic
```

To see model cost in USD, set `MODEL_INPUT_USD_PER_MTOK` and
`MODEL_OUTPUT_USD_PER_MTOK` from the provider's price list. `ERP_CREDITS_PER_CALL`
defaults to 0.1. `.env.example` lists the variables; set them in your shell.

## Tests

```bash
pip install pytest
python3 -m pytest
```

The tests cover permissions and segregation of duties, user administration
and the logging of denied attempts, the auditor report, idempotent retries,
rejected entries staying out of the balances, tampering with the audit log,
the 21-day expiry, every check on the model's reply, the review step, cost
counting and a full run on the sample data.

## Project layout

```text
erp_agent_demo/
  agent.py        asks the model, validates the reply, proposes the entry
  erp.py          simulated ERP: users and roles, segregation of duties, idempotent writes
  audit.py        external audit log with a hash chain, check and auditor report
  review.py       the analyst's approve / reject step
  idempotency.py  idempotency keys
  cost.py         tokens and ERP calls
  llm.py          mock model and Claude API client
  runner.py       runs the whole circuit and prints it
data/sample/      invented chart of accounts, users, bank lines and decisions
tests/            pytest suite
```

## Limits

This is an example of the controls, not a connector. A real integration would
call the ERP's MCP server or API, sign the audit log or write it to
write-once storage, and keep the idempotency keys in the ERP itself (for
example an external ID field). The mock model uses keyword rules so the run is
repeatable.

## License

MIT. See [LICENSE](LICENSE).
