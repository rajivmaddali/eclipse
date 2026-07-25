---
name: Bug report
about: Something in Eclipse isn't working as expected
title: "[Bug] "
labels: bug
---

**What happened**
A clear description of the incorrect behavior.

**What you expected instead**

**Steps to reproduce**
1.
2.
3.

**Environment**
- Database engine: MySQL / Oracle / MongoDB
- Connection type: Vault / Direct
- OS running Eclipse: Linux / Windows
- Browser (if UI-related):

**Logs / screenshots**
Paste the relevant lines from `logs/audit.log` (redact hostnames/usernames if needed) or a
screenshot of the UI. Never paste real PHI, real credentials, or a real Vault token here.

**Severity**
- [ ] Blocks masking / scanning entirely
- [ ] Wrong result (e.g. miscategorized column, bad mask value) but app still runs
- [ ] Cosmetic / UI only
