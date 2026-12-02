# Autobid 4.0.3

Based on the working 4.0.2 project; ChatGPT response detection is unchanged.

- Workday source prompts: type LinkedIn, allow controlled input to settle, press Enter, check for a committed item, and fall back to Other. Existing folder browsing is retained. An unsuccessful prompt selection is reported rather than silently accepting search text.
- Resume upload: DOM scan now detects Attach buttons separately from file inputs. The Windows accessibility and OCR search can recognize a unique standalone Attach / Attach File(s), while prioritizing explicit resume controls and rejecting known cover-letter or ambiguous buttons. If no file input is present, the existing Windows file-dialog workflow is used, including on later application pages. An unlabeled button can still be ambiguous in a real page; verify the attachment when necessary.
- Install: close the app, extract the ZIP, remove/disable the previous extension, load the new chrome_extension folder in chrome://extensions, refresh browser tabs, run run.bat. Preserve your local configuration/profile separately.
- Tests: 68 Python attachment/form-logic tests and six Chromium fixture cases (LinkedIn, Other, four attachment cases); syntax checks. Live Workday and Windows file dialogs not tested here.
