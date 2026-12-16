# Browser and ATS notes

Traps found while applying by hand. Add new ones with the date.

## Always check

| Field | Common mistake |
|---|---|
| Resume | A browser extension or the site attaches a stored resume. Remove it and upload the right file. |
| School, graduation date, GPA | Prefilled "Other", a graduated flag, a rounded GPA. Set from the defaults; make the resume agree with the form. |
| Work authorization | Read every option, not just Yes or No: "will require sponsorship" can be preselected. |
| Pay | A prefilled annual figure. Use the posted rate, else the defaults wording. |
| Self-identification | Prefilled from other sites. Use the defaults or decline. |
| Consent | Marketing and SMS default to "agree". Decline. |
| Free text | Never submit text an extension generated. |
| "How did you hear" | Prefilled with the wrong source; use the standing answer. |

## By form type

- **Greenhouse:** open the `embed/job_app` URL. Phone country must be chosen from the list. Work history can prefill with a blank end year, which silently blocks submit, and a "current role" box on an ended job. Never press Return to pick a dropdown option unless the dropdown is confirmed open: a stray Return can submit the form. Overwrite essays and swap the resume before touching dropdowns. Some forms email a security code before submit: that code is the user's.
- **Ashby:** fill by hand. The first Submit click can do nothing: scroll to the button and click it again by coordinate. Decline SMS. LinkedIn is sometimes required.
- **Lever:** upload the resume, then pick the location last, since a reload clears both. Disability self-ID can ask for a typed name and date as a signature: leave it blank. A `/thanks` URL means success.
- **Workday:** needs an account. Do not create one or sign in with the user's password. Stop and hand over.
- **Paylocity, Breezy, Rippling, Workable, Jobvite:** usually no account. Paylocity ends with a certification box. Rippling's location list may lack the user's town: choose the nearest listed one. Workable prefills a wrong address.
- **SmartRecruiters:** the resume input sits in a shadow DOM; use a temporary light-DOM file input.
- **Handshake "Apply externally":** shows a fake success toast; the real application is on the employer site. Count only that confirmation.
- **LinkedIn "Easy Apply" links:** not fillable here; resolve the real ATS from the company's careers page.

## Browser mechanics

- File uploads only read folders the session was granted. Request the resume folder at the start; do not copy resumes elsewhere to dodge it.
- Native selects often ignore option clicks. Click the select, then use the arrow and Return keys, and verify with a zoom.
- Custom textareas may need the native value setter plus input events.
- Take a screenshot before every click after a dropdown opens: the layout shifts.
- A job-board side panel goes stale between pages and can show another company's "Applied" badge. Confirm the company before trusting it.
- JavaScript output that contains URL query strings may be blocked; log fields without tokens.

## Skip before opening

Graduate-degree-only, citizen-only or clearance roles, unpaid roles, roles needing a video or proof of school credit, internal-only campus programs, and any role already applied to under another name.
