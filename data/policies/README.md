# Policy documents

When a chat answer touches one of these topics, the matching PDF is offered as a download beside it. The five PDFs
here are **fictional samples** for Acme Analytics. Replace them with your own using the same names, or edit the mapping
in [`ddq_rag/policies.py`](../../ddq_rag/policies.py). `POLICIES_DIR` in `.env` points the app at another folder.

| Topic | File | Sample included |
| --- | --- | --- |
| SOC 2 | `soc2-executive-summary.pdf`, `soc2-technical-report.pdf` | summary only |
| Information security | `information-security-policy.pdf` | yes |
| Incidents and breaches | `incident-response-policy.pdf` | yes |
| Privacy and retention | `privacy-policy.pdf` | yes |
| Encryption, hosting, backups | `data-security-overview.pdf` | yes |
| Insider trading, MNPI | `insider-trading-policy.pdf` | |
| HIPAA | `hipaa-compliance.pdf` | |

Missing files are skipped. `.gitignore` keeps any other file in this folder out of git.
