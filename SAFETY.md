\# Safety \& Guardrails



\- \*\*Kill Switch:\*\* Create a `STOP` file in the project root or set `PAPERTRAIL\_KILL=1` to halt execution before steps run.

\- \*\*Untrusted Input Handling:\*\* Incoming documents are scanned for prompt-injection phrases and suspicious lines are replaced with `\[BLOCKED\_UNTRUSTED\_INSTRUCTION\_LINE]` before extraction.

\- \*\*Outbound Action Gate:\*\* `enforce\_outbound\_policy()` marks external actions (`send\_email`, `make\_payment`, `submit\_form`, `delete\_file`) as `PENDING\_HUMAN\_APPROVAL` in code rather than executing them automatically.

\- \*\*Log Redaction:\*\* `redact\_sensitive\_info()` masks long digit sequences (8+ digits) in generated drafts and trace logs.

