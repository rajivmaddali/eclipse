## What changed and why

<!-- Focus on why -- the diff already shows what. -->

## How this was tested

- [ ] Ran a scan against test data and confirmed findings look right
- [ ] Ran a preview (no writes) and confirmed masked values look right
- [ ] Ran an actual apply against **test data only, never real PHI** and confirmed the DB rows updated correctly
- [ ] Checked the browser console for JS errors, if this touched `static/app.js` or `templates/*.html`
- [ ] N/A (docs-only change)

## Checklist

- [ ] No secrets, real credentials, or real PHI in this diff (check `connections.json`, sample data, screenshots)
- [ ] `ruff check .` passes locally
- [ ] Updated relevant docs (`README.md`, `PROMPT.md`, `ENTERPRISE_CHECKLIST.md`, etc.) if this changes behavior they describe
