# ChatGPT detection update (4.0.2)

The legacy message selectors can return zero even after the Stop button disappears.
The extension now checks alternate role attributes and snapshots code/markdown content before sending, allowing newly appearing JSON blocks to be detected even without message-role attributes. It excludes unchanged pre-existing blocks and prompt text. The desktop runner waits for stable content and complete JSON on the fallback path, retrieves a fresh answer with retries, and logs the detection method. Clipboard writing remains in the desktop application.

Install: stop Autobid, extract this archive to a new folder, remove/disable the old unpacked extension, load this folder's chrome_extension from chrome://extensions, refresh the ChatGPT tab, and run the updated desktop application. If needed, copy your own local settings from the old installation. Do not install two versions simultaneously.

Verification: JavaScript syntax and Python compilation passed. Headless Chromium simulated legacy code, plain text, virtualized history and a code-block response with no role attributes; all four detected the expected new response. This is not a live ChatGPT or Windows clipboard test. If the actual UI uses none of the fallback markup, further DOM diagnostics will be necessary.
