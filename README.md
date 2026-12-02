# Autobid 2 — job description → ChatGPT → PDFs → resume attached → form autofilled (Windows + Chrome)

Step 1 of version 2: you click the two Chrome windows you'll use. Autobid draws a colored
rectangle around each one, and inside the ChatGPT window it finds and outlines the **chat box**
and the **send button**.

| Rectangle | Meaning |
|-----------|---------|
| **Red** border, tag `JOB DESCRIPTION` | the Chrome window with the job description |
| **Blue** border, tag `CHATGPT` | the Chrome window with ChatGPT |
| **Yellow** box, tag `CHAT BOX` | ChatGPT's message box (found automatically) |
| **Pink** box, tag `SEND` | ChatGPT's send button (found automatically) |
| **Green** box, tag `COPY` | the Copy code button of the newest JSON block (found during Run) |

The job page only gets its red frame. The resume button and the attached file aren't outlined.

**The chat box and send button are locked once found.** After that they're never re-detected
or moved. They're stored relative to the bottom-center of the ChatGPT window, because ChatGPT
keeps its chat box centered at the bottom, so moving or resizing the window is fine. Only
**Unlock & detect again** or **Pick chat box / Pick send button** changes them.

The rectangles follow the windows when you move or resize them. They hide when a window is
minimized, and they sit right above their own window, so another window on top covers them
as well. They're click-through, so you can keep using Chrome normally, and they're invisible
to screenshots, so they never confuse the detection.

## Install and run

1. Python 3.10+ from python.org (with "tcl/tk" ticked).
2. `install.bat`, or `py -3 -m pip install -r requirements.txt`
3. `run.bat`, or `py -3 main.py`

## Use

1. Click **◎ Target job description browser**, then click the Chrome window with the job
   description. Its tab strip or title bar is the safest place to click. The red rectangle appears.
2. Click **◎ Target ChatGPT browser**, then click the ChatGPT Chrome window. The blue rectangle
   appears, and within a second the yellow chat-box and pink send-button rectangles appear.
3. The bottom line turns green, **✔ Ready**, when everything is found.

**Esc** cancels targeting. The two roles need **two separate Chrome windows**. If ChatGPT is a
tab, drag it out into its own window.

## 2 · Blake tab (Alt+Q and Alt+1)

Blake listens with the `keyboard` library, which **ignores simulated Alt+key presses**, so no
program can trigger Blake's Alt+Q or Alt+1 by pressing keys. Autobid runs both itself. For Alt+Q, it uses
Blake's own code: it takes the **active profile's** `prompt.txt`, adds `JOB_DESCRIPTION:`, adds
the extracted job description, and pastes all of it into the ChatGPT chat box with Ctrl+V.

Click **Browse…**, choose your Blake folder (the one with Blake's `.py` script and `html_export.py`),
then click **Check**. It should show `✔ … active profile: <name>`. Switching the profile card in
Blake takes effect on the next run. Run Autobid with the Python that has Blake's packages;
`install.bat` installs them.

## 3 · Run tab: what **▶ Run** does

| # | Step | Checked by |
|---|------|------------|
| 1 | Bring the job description browser to the front | the window really became active |
| 2 | Ctrl+A, Ctrl+C | the clipboard changed; it's not just the address bar; at least 200 characters |
| 3 | Extract the job description | cleans the text and cuts "Similar jobs" / "About the company" / footer clutter, never in the first third of the page, so the job title and company stay |
| 4 | Bring the ChatGPT browser to the front | Blake's active profile is read |
| 5 | Click into the chat box | the yellow chat box is detected again at this moment, then its text line is clicked |
| 6 | **Alt+Q**: paste Blake prompt + job description | — |
| 7 | Confirm the paste is in the chat box | the send button turned into the blue arrow, or the chat box grew or changed |
| 8 | **Wait until the send button is enabled** | the button shows the blue up-arrow (`templates/send_ready.png`), matched by shape **and** color, on 2 checks in a row. The grey arrow shown while a long paste uploads doesn't count. Gives up after 120 s. |
| 9 | **Click the send button, confirm sent** | clicks the center of the locked send button. Sent means the blue arrow is gone, replaced by the stop button. If the click was ignored, it waits for the blue arrow again and clicks again, up to 4 times. |
| 10 | **Wait until the answer is finished** | while ChatGPT writes, the locked send button shows the **stop** image. Finished means it's the **basic** button again (`templates/send_idle.png`) on 3 checks in a row. Gives up after 300 s. |
| 11 | **Find the Copy code button** | the code block's copy icon (`templates/copy_code.png`) above the chat box. The lowest one is the newest answer. It's outlined with the **green** `COPY` rectangle. |
| 12 | **Click Copy code → JSON on the clipboard** | the clipboard must hold valid JSON. If the icon isn't visible, ChatGPT's own shortcut Ctrl+Shift+; (copy last code block) is used. The JSON is shown in the **Generated JSON** tab. |
| 13 | **Alt+1 with Blake: create resume + cover letter PDFs** | Blake's own code checks the JSON (`name`, `target_company` and `target_role` are required), then Blake's `html_export` writes `resume.pdf`, plus `cover_letter.pdf` if the JSON has a `cover_letter` object, to `D:\@Profiles\<name>\<Company>_<Role>\`, exactly like Blake's Alt+1. Change the output folder on the Blake tab. **Open PDF folder** on the Run tab opens it. |
| 14 | **Back to the job description browser** | makes a copy of the resume named `<First>_<Last>_Resume.pdf`, a better file name for recruiters, in the same folder |
| 15 | **Find the resume / CV attach button by browsing the page** | puts the mouse on the page, scrolls to the **top**, then reads each screen with **Windows' built-in OCR** and scrolls **down** (5 wheel notches at a time) until it finds the button or the page stops moving at the bottom. It picks the resume upload, never the cover-letter one: LinkedIn "Upload resume", Lever "ATTACH RESUME/CV", Greenhouse "Attach" under "Resume/CV", Workday "Select files", a plain "Choose File". If it isn't found, Autobid asks **you** to click the upload button and waits 90 s. |
| 16 | **Click the button, browse to the resume, click Open** | clicks the orange-outlined button and waits for the Windows "Open" file window. It puts the resume's **folder** in the File name box and clicks **Open** to go into that folder. Then it puts the **file name** there, reads the box back to check it, and clicks **Open**. The window must close. If a file window has no classic File name box, it types the full path instead. The generated JSON is then put back on the clipboard. |
| 17 | **Check the resume is attached** | looks for the file name where the button was. If it isn't there, it reads the whole page top to bottom, for up to 20 s. OCR often reads `_` as a space, which is allowed. |

## The "Autobid Fill" Chrome extension (recommended: reliable autofill)

Autobid ships with its own small Chrome extension, in the `chrome_extension` folder. It works the
way professional autofill tools work: **inside the page**, on its HTML, not on screenshots.
* **Reads** every field from the page: the real label, type, required flag and **every option**.
  Custom dropdowns (such as Greenhouse's) are opened and read to the end. Forms inside embedded
  frames are read too.
* **Fills** with the page's own events (native value setter + input/change events, real clicks,
  open + type + click for custom dropdowns), so React or Vue forms really register the values.
* **Attaches the resume** straight into the Resume/CV file field (never Cover Letter), with no
  Windows file window.

Autobid still decides every answer (profile, then ChatGPT) and shows everything on the Form tab.
The extension only talks to Autobid on your own PC (`127.0.0.1:47821`), and only the **active tab
of the targeted job-description window** gets commands.

**Install it once:**
1. In Chrome, open `chrome://extensions`.
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose the `chrome_extension` folder inside Autobid2.
4. Reload the job page. Tab 1 shows **Chrome extension "Autobid Fill": ✔ connected** while Autobid runs.

Without the extension, Autobid uses the earlier ways: UI Automation, then the screen with OCR.

## 4 · Profile tab: autofill the application form

Yes/No **button pairs** (and other pill or segmented buttons, and custom radio buttons) are read as choice questions and the right button is clicked.

**Import profile.txt** before running. See `profile.example.txt`. Lines like `Phone: +1 555 0100` are
facts; the rest is free text. The tab shows which facts were understood.

| # | Step | What happens |
|---|------|--------------|
| 18 | **Read all form fields** | reads **every** field of the application form before filling anything: label, type (text, text area, dropdown, radio buttons, checkboxes, check-lists), required or not, the current value, and the options. **Two ways:** (1) Windows UI Automation, Chrome's accessibility tree, which also gives dropdown options. (2) If Chrome doesn't expose the form, which is common, **from the screen**: it scrolls through the whole form and reads it with OCR and picture analysis. Input boxes are light-bordered rectangles; a ▼ at the right means a dropdown, and a tall box is a text area. The label is the line just above a box. Required means `*` or a red asterisk. Small circles and squares are radio buttons and checkboxes, with the question just above them. **Every dropdown is clicked and its whole list read**: the list that opens is found by comparing screenshots, read with OCR, and scrolled until no new options appear, then closed. Every field is collected once, even where screens overlap. |
| 19 | **Decide the answers** | **from the profile**: name, email, phone, LinkedIn/GitHub/website, address/city/state/country/zip, current company/title, years of experience, salary, start date, work authorization, sponsorship, relocation, remote, pronouns, how-did-you-hear. Each answer is matched to the field's exact options: "Yes" → "Yes, I am authorized", 8 → "6-10 years". Voluntary demographic questions get the "decline to self-identify" option unless the profile says otherwise. Required acknowledgement checkboxes ("I acknowledge the privacy policy") are ticked. **Everything else** goes to **ChatGPT** in **one** message with the profile, the job description and all the remaining questions with their options. ChatGPT must answer with exact options and only use facts from the profile, and its answers are checked against the options. Fields the page already filled are kept. |
| 19b | **Every required question is answered** | after the profile and ChatGPT, any required field still empty gets the most neutral real option ("Decline…", "Prefer not to say", "Other", otherwise the first option). Required checkboxes are ticked, and required text gets "N/A". Nothing waits for you. Put factual answers in profile.txt (work authorization, sponsorship …), so they never come from a fallback. |
| 20 | **Fill the form** | text: click, paste (works with React forms). Radio and checkbox: click. Dropdowns: open it, type the chosen option to narrow the list, find the option in the list (scrolling if needed) and **click it**. Enter is only a last resort. When read from the screen, it scrolls through the form again and fills each field where it is. |

The **Form** tab in Run lists every question with its answer, where the answer came from
(profile, ChatGPT, decline, consent) and whether it was confirmed. **Nothing is submitted**: review
the form and click Submit yourself.

**Autofill form** (bottom bar) runs only steps 18–21 on the job page that's open now. ChatGPT is
optional there; without it, only the profile answers are filled in.

### Buttons for the bid part

* **▶ Run** does everything. The checkbox "Bid: click the resume button, choose the PDF, click
  Open, check it is attached" is **on**. Turn it off to stop after finding the button.
* **Find resume button** only finds the button. Nothing is clicked.
* **Attach resume** does steps 14–17 only, with the last generated resume or a PDF you choose.

Step 15 needs the Windows OCR **Python packages** (`winrt-…`, installed by `install.bat`). To check
them, run:
`py -3 -c "from winrt.windows.media.ocr import OcrEngine; print(OcrEngine.try_create_from_user_profile_languages() is not None)"`
It must print `True`.

If the button isn't found, two things show what Autobid saw:
* the **Page text (what Autobid read)** tab, with the text read on every screen of the page
* **Open debug pictures**, which shows each screen as a picture. Every word OCR read is boxed
  in blue and the chosen button in orange. The pictures are saved in `debug/<date_time>/`.
If OCR itself isn't working, the log says so in red.

Autobid **does not submit** the application. Review the form and press Submit or Apply yourself.
Step 15 needs Windows OCR with an English language pack installed (Settings → Time & language →
Language, which is normally already there). Without OCR, it falls back to the page's
accessibility names. Tuning in `config.json`: `scroll_notches`, `max_scrolls`, `browser_top_px`.

The mouse is moved to the edge of the ChatGPT window while waiting, because hovering changes the
button's color. The **Job description** and **Pasted into ChatGPT** tabs show exactly what was
extracted and sent.

If step 2 copies only the address bar, click once on an empty part of the job page, or use
**Set safe click spot** on the Targets tab. That spot is then clicked before Ctrl+A. Use an
empty area with no link, because the click goes to the page.

Stop at any time with **■ Stop**, or push the mouse into a screen corner.


### Job sites: Greenhouse, Ashby, Workday, iCIMS

The extension knows how these application systems build their forms:

| Site | What is special | How Autobid fills it |
|---|---|---|
| **Greenhouse** (job-boards.greenhouse.io, classic boards, embedded) | react-select dropdowns that ignore simulated clicks, hidden "required" copies of fields, search-as-you-type *Location (City)*, an 8-box *security code* | picks dropdown options through the dropdown component itself (`page_world.js`), searches the location ("Austin, TX" → "Austin, Texas, United States"), skips the hidden copies, types the emailed code into the boxes |
| **Ashby** | the required star is drawn by CSS, Yes/No buttons, an "Autofill from resume" upload above the real resume field | reads "required" from the label's class, clicks Yes/No, puts the resume into the **Resume** field and never into the autofill box |
| **Workday** | "Select One" buttons with lists, "How did you hear" search with folders, several pages | opens each list and clicks the option, searches the prompt and opens folders (Job Board › LinkedIn), clicks **Save and Continue** and fills every page; the resume is attached on the page that asks for it |
| **iCIMS** | the form is inside a frame, dropdowns are hidden native lists behind custom widgets, several pages | fills inside the frame, sets the hidden list (the widget follows), clicks **Next** |

When the form is filled, Autobid presses **Submit** (see *Automatic Submit*). On a sign-in or create-account page it stops: sign in yourself,
then click **Autofill form**. If a page does not move on, the site's error messages are shown in the log.
Switch off "Multi-page forms" on the Profile tab to fill one page at a time.

After updating, click **Reload** on Autobid Fill in `chrome://extensions` (version 1.2 needs Chrome 111 or
newer) and refresh the job page.

### Workday: Apply, account and sign-in are automatic

After the resume PDF is made, Autobid goes back to the Workday job page and:

1. clicks **Apply**, then **Autofill with Resume** in the "Start Your Application" window
   (**Apply Manually** when there is no resume PDF);
2. on **Create Account** it types the email and password from the Profile tab
   (*Job-site account*) into Email Address / Password / Verify New Password, ticks the "I agree" box
   and clicks **Create Account**. If the email already has an account, it switches to **Sign In**;
3. if Workday sends a verification email, Autobid reads Outlook (Inbox **and** Junk), takes the
   verification link (Outlook "Safe Links" are unwrapped) and opens it in the same tab;
4. on **Sign In** it types the email and password and clicks **Sign In**;
5. on **Autofill with Resume** it uploads the resume PDF and clicks **Continue**;
6. on **My Experience** it first clears the Work Experience Workday copied from the resume: it presses
   **Delete** on every entry and checks after each one that it is really gone (if the page ignores the click,
   Autobid clicks Delete with the real mouse; if the section is still loading, it waits for it). Then it presses **Add** and fills your first job (Job Title, Company,
   Location, "I currently work here", From MM/YYYY, To MM/YYYY, Role Description), presses **Add Another**
   for the next job, and so on until every job is entered. The jobs come from the resume JSON ChatGPT
   made for this job (`last_resume.json` keeps the latest one); without it, from the
   `## WORK EXPERIENCE` section of profile.txt (one job per line:
   `Title | Company | Location | MM/YYYY | MM/YYYY or Present | Description`). Workday's date boxes take
   real key presses, so Autobid clicks them and types the digits with the keyboard;
7. then it fills every page (My Information, My Experience, Application Questions, Voluntary
   Disclosures …) and clicks **Save and Continue** page after page — pages with nothing to fill are
   passed too — until the **Submit** button shows (Review). Then it presses **Submit** (see below). If Workday
   refuses to go on, Autobid fills the fields again and retries once, then shows Workday's message.

**Errors are fixed automatically.** When Workday answers Save and Continue with the "Errors Found" box
and red text under fields, Autobid reads each field's error and gives that field a different answer:
the phone number in another format (digits only, (417) 281-4480 …), another option of a list or radio
group, a ticked box, a number without symbols, a full https:// link, a date in MM/DD/YYYY … – or asks
ChatGPT again, telling it what the page rejected. Then it clicks Save and Continue again – up to 3
rounds per page (`fix_attempts` in config.json) before it stops and shows the errors in the log.

**Yes/No questions your profile does not cover get "Yes"** - radio buttons, Yes/No lists, a lone
checkbox ("I am willing to travel …") or a text box asking "Are you … ? (Yes/No)". Where "Yes" would hurt
the application the answer is **No**: visa sponsorship, worked here before, relatives at the company,
non-compete / restrictive agreements, convictions / criminal record, debarment, government official,
conflict of interest, terminated before. EEO questions (gender, race, veteran, disability) are declined.

**Time Zone**: a `Timezone:` line in profile.txt, else **this computer's time zone** (Pacific → "(GMT-08:00)
Pacific Time (US & Canada)", not Tijuana / Baja California), else the zone of your state; if the list has
none of these, a neutral option (UTC / GMT / Prefer not to say).

**ChatGPT is only asked what your profile cannot answer.** Name, email, phone, address (also split out of
a one-line `Address:`), country, state, city, ZIP, work authorization, sponsorship, how you heard, device
type, EEO questions, consents, today's date … come from profile.txt only - ChatGPT is never asked about
you. ChatGPT gets open questions ("Why are you interested in this role?", text boxes) and required
questions your profile does not mention, all in one message. Optional questions the profile does not
cover are left empty. If a required personal detail is missing, the log names it: add it to profile.txt.

Workday details:
* **How did you hear about this opportunity? / How did you find this job? / Source …** (all sites) –
  lists, radio buttons, checkboxes: the **LinkedIn** item, else **Other**, else the closest kind of source
  (social media / online job board …); text boxes: **LinkedIn**: the LinkedIn
  item of the list (searched, or inside folders like Social Media / Job Board); if the list has no
  LinkedIn, **Other**; if neither is there, it types "LinkedIn". (A `How did you hear:` line in
  profile.txt overrides LinkedIn.)
* **Phone Device Type** – Mobile (or Cell), otherwise Work.
* **Country** – "United States" / "USA" in the profile picks **United States of America** (never "…Minor
  Outlying Islands"); long lists are scrolled to the end. State "MO" matches "Missouri".
* **Address** – `Address:` (or Street / Home address …) in profile.txt; a one-line address
  "1234 Elm Street, Apt 5, Springfield, MO 65804, USA" fills Address Line 1, Line 2, City, State and
  Postal Code.
* **Self Identify** – Name from the profile, **Date = today**. Workday's MM/DD/YYYY boxes only accept real
  key presses, so Autobid clicks the month box and types the date with the keyboard.
* **"Sign in with Google / LinkedIn … OR Sign in with email" page** (frequent) – Autobid clicks **Sign in
  with email**, then **Create Account** under the sign-in form, fills Email / Password / Verify New Password,
  ticks **I Agree** and clicks **Create Account**. Workday then shows the "Sign in with …" page again:
  **Sign in with email** → Email + Password → **Sign In** → the application.
* **Phone Number** – typed without the country code: +1 (417) 281-4480 → **(417) 281-4480** (the country
  code goes into **Country Phone Code**) - also when Workday has already filled it from the resume with +1.

Workday shows Create Account / Sign In *inside* the apply page (progress bar and all), and builds it a
moment after the bar appears. Autobid recognises these pages by their password fields, Workday's own
markers and the page heading, and only goes on once the real application form has stayed on screen for a
few seconds with no password field. If a form step ever lands on a Create Account / Sign In page, it
signs in first. Clicks that Workday ignores are repeated with the real mouse.

**Autofill form** does the same from wherever the Workday tab is (job page, sign-in page or a form page).
If the extension in the job tab is out of date, Autobid refreshes the tab once (F5); the Targets tab shows
the running extension version.
The password is stored on this PC in `config.json`.

### Email is read automatically

Once Outlook is connected (for "Outlook in Chrome": as soon as an outlook.live.com tab is open), the
Email tab reads Inbox and Junk by itself every minute, and a run reads it whenever a site sends a
verification code or link. No need to click Refresh.

### iCIMS: Apply and email are automatic (its own step, separate from Workday)

iCIMS has no account or sign-in page - only an email page. On an iCIMS job page (also when it is shown
inside a company's career site), Autobid:

1. clicks **Apply** / **Apply for this job online** - inside the iCIMS frame, where iCIMS keeps the page.
   That button opens a new window, which Chrome blocks for script clicks, so Autobid opens its link in
   the same tab instead;
2. on the **Email** page it types the job-site email from the Profile tab (or the email in profile.txt),
   ticks the "I accept the Privacy Policy" box if there is one, and clicks **Next**;
3. waits until the application form has loaded in the frame and uploads the resume. iCIMS then reads the
   resume and fills (and often redraws) the form by itself - Autobid **waits until the upload and the
   reading have finished** and the fields have stopped changing (up to 90 s), then fills only what is
   still empty. **Password / Password (re-type)** get the job-site password from the Profile tab (never
   sent to ChatGPT, shown as •••• in the Form tab); **Timezone** comes from a `Timezone:` line in
   profile.txt or this computer's time zone (see below). Then it fills every page,
   clicks **Next** page after page and finally **Submit** (see *Automatic Submit*).

Autobid stays in the iCIMS frame the whole time - boxes on the company's own page around it (search,
"join our talent community" …) are never filled or submitted.

### Other job sites (not Greenhouse / Ashby / Workday / iCIMS)

1. On the job page Autobid looks for **Apply** / **Apply Now** / **Apply for this job** … If there is none
   (the job description and the application form are on one page), it goes straight to the resume upload.
2. It clicks it (an Apply link that opens a new window is opened in the same tab instead).
3. If the site asks for an account: on a **Log In** page with **Sign up / Create account / Register** under
   it, Autobid opens the sign-up page and fills it like a form from your profile (name, email from the
   Profile tab's job-site account, phone, Password + Confirm Password, "I agree" boxes), clicks **Create
   Account / Sign up**, opens the verification email link if one is sent, then logs in on the Log In page.
   If the email already has an account, it logs in instead.
4. Then: resume upload → every question → Submit → until the thank-you message.

### Answers that sound like you

ChatGPT answers as you, in the first person, and is told never to mention a profile, missing information
or verification. Every ChatGPT answer is checked: "The detail was not provided in the profile", "I can't
verify my exact number …", "N/A", "[Company]" and the like are rejected and asked again once; if the
answer still sounds like a machine, a safe human answer is used instead.

**Citizenship**: write it in profile.txt (`Citizenship: US citizen`, or a sentence like "I am a US citizen
who is currently living in the US"). Then "Are you a U.S. person?" (export control / ITAR / EAR), "Are you
a U.S. citizen (or permanent resident)?", "Citizenship status" and "Do you live in the United States?" are
answered from it - never guessed by ChatGPT.

### Automatic Submit
There is no separate "check the filled form" step: as soon as a page is filled, Autobid clicks Next / Save and
Continue or Submit. When the site shows its confirmation ("Your application was successfully submitted",
"Thank you for applying" …) the run counts as **done** – with ▶ Run the tab is then closed and
the next job is opened.

Some sites (iCIMS) have a **Submit** button on every page: after each Submit, Autobid fills the page that
opens and presses Submit again - until the site shows "Thanks for applying" / "Thank you for your
application" (or the form disappears). At most 15 Submit presses per application.

When the last page is filled (Greenhouse and Ashby: the one page; Workday: the Review page; iCIMS: the
last page), Autobid presses **Submit** / **Submit application** by itself - no confirmation from you.
Then it watches the page:

* "Thank you for applying" / "Application submitted" / the form disappears → **submitted** (shown in the
  log and in the run result);
* errors or red fields → it fixes them and presses Submit again (up to 3 times);
* a security code is asked (Greenhouse) → the code is taken from Outlook (Inbox + Junk), typed in, and
  Submit is pressed again;
* nothing happens → it presses Submit with the real mouse.

Switch it off on the Profile tab ("Submit the application automatically …") to submit yourself.

### No real mouse (Autobid Fill 4.0)

Autobid no longer moves your mouse or uses the clipboard to work in Chrome – you can keep using the computer:

* **ChatGPT** is driven by the extension inside the ChatGPT tab: it writes Blake's prompt + the job description into
  the message box, presses Send, sees when ChatGPT has finished, and reads the **latest answer** straight from the page
  (code block or plain text). No chat-box / send-button locks, no Copy button, no scrolling or text selection.
  Keep a ChatGPT tab (chatgpt.com, signed in) as the active tab of the targeted ChatGPT window.
* The **job description** is read from the page by the extension (no Ctrl+A / Ctrl+C).
* Where a page only reacts to a genuine click or key press (Workday's date boxes, a Delete / Submit / Verify button that
  ignores script clicks), the extension sends a real click / real key presses **through Chrome's debugger**: the page
  gets them exactly like yours, but your mouse pointer and keyboard are not used. While it does this Chrome shows the bar
  “Autobid Fill started debugging this browser” – that is expected; it disappears a few seconds later.
* After the JSON is read, Blake's Alt+1 (resume + cover letter PDFs) runs as before; the JSON is also left on the
  clipboard.

The extension asks for one new permission for this (“debugger”) – Chrome shows it when you reload the extension.
If you ever want the old screen + mouse ways back as a backup, set `"real_mouse_fallback": true` (and
`"chatgpt_via_extension": false` for the old ChatGPT method) in config.json.

### Forms are read and filled only through the Chrome extension

Application questions are read and answered **only through the Autobid Fill extension** in Chrome (the page itself:
every field, option, frame and error message) – never from screenshots or the Windows UI tree. Before reading a form
Autobid checks that the job tab answers the extension; if it does not, it reloads the tab (F5) once, and waits up to
25 s for a form that is still loading. If the extension still cannot reach the page, the run stops and tells you what to
fix (extension on, Site access “On all sites”, same Chrome profile) instead of guessing from the screen.
(`"form_ext_only": false` in config.json brings back the old screen reading, if you ever need it.)

### Copying ChatGPT's JSON

When ChatGPT has finished, Autobid goes to the **bottom** of the conversation: it clicks the round **↓** button just
above the chat box (when it shows) and scrolls down. Then:
* a **Copy code** button is there → it is clicked;
* **no Copy code button** (ChatGPT wrote the JSON as plain text) → Autobid presses the mouse just after the end of the
  answer, drags up to the top of the window and holds there while the page scrolls up, releases and presses Ctrl+C.
  It only accepts the copy when the WHOLE JSON is in it (otherwise it holds a bit longer each time, starting with 1 s, so it reaches little beyond the newest answer);
* last resort: ChatGPT's copy shortcut (Ctrl+Shift+;).

Only the **newest** answer's JSON is used. If the selection also reaches older messages (your prompt, earlier
answers in the same chat), the last JSON in it is taken – the newest one. A JSON that was already copied before (an
earlier answer, or the previous job's resume) is refused, and Autobid copies the newest answer instead.

### ▶ Run = your job URL list (tab 7)

1. On tab **7 · URL list** click **Import .txt …** and choose a text file with job description URLs, one per line
   (other text in the file is ignored). **Repeats are not added:** a job already in the list, or listed twice in the
   file, is skipped – also when its URL is written differently (http/https, www., tracking tags like `?utm_source=` or
   `gh_src=`, a trailing `/apply`, Workday's language part, job-boards vs boards.greenhouse.io …). After the import a
   message tells how many were new, already in the list, or repeated in the file. **Paste URLs** adds the URLs
   on the clipboard.
2. Press **▶ Run**. Autobid opens the next URL in a **new tab** of the job description browser and runs the whole
   application there (job description → ChatGPT → Blake PDFs → Apply → account / sign-in → resume → every page → Submit).
3. **Applied** (the site showed “Thank you for applying” / “successfully submitted” …): the tab is closed.
   **Failed** (an error, or the site did not confirm): the tab stays open for you to check.
   **LinkedIn** jobs are skipped.
4. Then the next URL, until the list is done or you press **■ Stop** (the URL that was running is kept for the next Run).

The list shows every URL with its status – *pending, running, applied, failed, skipped, stopped* – the job's title,
the time and what happened. It is saved in `history/url_list.json`, so it is still there after a restart.
**Retry failed** puts failed / skipped URLs back in the queue, **Remove selected** and **Clear list** tidy it up,
**Export…** saves it as a CSV, and a double-click opens a URL in your browser.
To apply to the page that is already open (no list), use **Apply on this page**.

**Answers that never change** – “How did you hear about us?” (LinkedIn, else Other), acknowledgements /
confirmations (ticked / Yes) and Hispanic / Latino (Yes) – win over everything else: over what the page pre-filled
(e.g. Workday showing “Indeed” from an older application), over answers learned from earlier runs, and over error
fixes (they retry LinkedIn → Other / Yes, never “Decline”). After filling a page Autobid reads it again and fills
these once more if the page did not keep them.

**Hispanic / Latino:** “Are you Hispanic/Latino?” (and ethnicity / race lists that offer “Hispanic or Latino”) is
always answered **Yes** / **Hispanic or Latino** – in lists, radio buttons, check boxes and text boxes.

**Acknowledgements / confirmations** (“I confirm that I am authorized to work in the US”, “Acknowledgement”,
“I acknowledge …”, “By checking this box I agree …”, “I certify / attest / understand / have read …”) are always
**ticked**, or answered **Yes** / **I agree** / **I acknowledge** / **I certify** in lists and radio buttons, or
“Yes” in a text box – required or not, whatever the statement says. Boxes that only *look* like confirmations but
ask for data (“Confirm Email”, “Confirm your start date”) get the data, not “Yes”.

**Submit:** when the form is filled Autobid presses the button that sends it – “Submit”, “Submit application”,
“Submit Application →”, “Send application”, “Apply”, “Finish”, “Review and submit” … (also when it sits in a page
footer, is a link styled as a button, or is an `<input type=submit>`); never “Apply with LinkedIn”, “Save as draft” or a
plain “Apply now” link. Automatic Submit is always on.

**Heard Source** in profile.txt (e.g. `Heard Source: LinkedIn`) answers every “How did you hear about this
opportunity?” question: that item in lists (else LinkedIn, else Other), typed into text boxes.

**Email verification** (Outlook in Chrome, the Email tab): Autobid reads Inbox – both *Focused* and *Other* – and
Junk – always newest mail first, whatever order Outlook shows – and keeps checking for up to 7 minutes because
verification emails are sometimes late (after 100 s without a code it presses “Resend code” when the page has it). It
takes the code or link from the **newest** verification mail that arrived after the run started, never
one it already used (an earlier application's code is never typed). Pages that ask for an emailed code – one box,
or one box per digit – are filled and Verify / Continue is pressed; “Send me a code” is pressed first when the
page has it. Activation links are opened in the job tab. Keep an Outlook tab (outlook.live.com) open and signed in.

The time limit (24 h), “remote only” and “IT jobs only” can be changed on the Profile tab. The extension needs
version 3.0 (chrome://extensions → **Reload** “Autobid Fill”, then reload your tabs once).

## 5 · Email tab: verification codes from Outlook

Some applications (Greenhouse "security code", Workday, Lever …) email you a code before they accept the
application. Connect Outlook once and Autobid reads your **Inbox and Junk** folders: when the form has a
"verification / security / one-time code" field, it waits up to 3 minutes for the email, takes the newest
code that arrived since the run started and types it in. The tab also lists your latest emails, and
**Find code** copies the newest code to the clipboard.

Microsoft no longer lets programs log in to Outlook.com with a password, so there are three ways to connect:

* **Outlook in Chrome (easiest, the default, no setup).** Open <https://outlook.live.com> (or
  outlook.office.com) in Chrome, where the Autobid Fill extension is installed, sign in, and leave that tab
  open. Choose "Outlook in Chrome" and click **Connect Outlook**. When a code is needed, Autobid asks the
  extension to read the newest messages of the Inbox and the Junk Email folder in that tab. It opens the
  few that look like verification emails to read the whole message, which marks them as read, then
  returns to the Inbox. After updating the extension, click *Reload* on `chrome://extensions` and refresh
  the Outlook tab once. Your other tabs are not touched.
* **Microsoft Graph sign-in.** This needs your own app registration. A personal outlook.com or hotmail
  account can only register an app if it has an Azure directory. Without one, Microsoft shows
  *"Selected user account does not exist in tenant 'Microsoft Services'"*. Signing up for a free Azure
  account creates that directory. If you have one:
  1. Go to <https://entra.microsoft.com> → *App registrations* → *New registration*.
  2. Name it `Autobid`. Supported account types: **Accounts in any organizational directory and personal
     Microsoft accounts**. Leave the Redirect URI empty, then click *Register*.
  3. *Authentication* → **Allow public client flows = Yes** → *Save*.
  4. *API permissions* → *Add* → *Microsoft Graph* → *Delegated* → **Mail.Read**.
  5. Copy the **Application (client) ID** into Autobid and click **Connect Outlook**. Enter the short code
     on microsoft.com/devicelogin. The sign-in is saved in `mail_token.json`; keep that file private.
* **Classic Outlook desktop app.** No setup, but it only works with the *classic* Outlook for Windows. The
  new Outlook app cannot be controlled by other programs.

Autobid only reads mail. It never sends, deletes or moves anything.

## 6 · History tab: every application, and learning from mistakes

When a run ends, Autobid saves the application in the `history` folder:

* `applications.jsonl` - one line per application: site, job, result (submitted or not) and **every field**
  of every page: question, type, options, the answer, where the answer came from, the result and the
  error the site showed;
* `<date>_<site>_<job>.html` - the same as a readable report, mistakes in red (**Open report**);
* `mistakes.json` - what Autobid learned: for each question, the answers a site **rejected** (with its
  error message) and the answer that **worked** after the fix.

Next time the same question comes up - on the same site first, then on any site - Autobid gives the
answer that worked right away, and never gives a rejected answer again (it picks another option / format,
or asks ChatGPT and tells it what was rejected). **Forget learned answers** clears `mistakes.json`.

### Every question is answered

Required **and optional** questions are answered: from profile.txt, Yes/No defaults, ChatGPT for
everything the profile does not cover, and a neutral option for lists when ChatGPT is off. Left empty on
purpose when profile.txt has nothing for them: middle name, suffix/prefix, phone extension, address
line 2, preferred/nick name, secondary phone/email, social profiles other than LinkedIn/GitHub, referral
names/codes, employee IDs, "if yes, please specify" boxes.

**Education** (Greenhouse's Education block, Workday, iCIMS): School, Degree (B.S. / BSc / Bachelors →
"Bachelor's Degree"), Discipline / Major, GPA and start/end month + year come from profile.txt, e.g.

    Education: B.S. Computer Science, University of Texas at Austin, 2012 - 2016
    GPA: 3.7
    Current job start: 06/2019

(or separate `School:`, `Degree:`, `Major:`, `Graduation year:` lines). The employment block uses
`Current company`, `Current title` and `Current job start`.


## How the chat box and send button are found

* **Send button:** matched against pictures of ChatGPT's button in `templates/`. These are
  `send_ready.png` (blue up-arrow) and `send_idle.png` (blue voice button). Matching compares
  both the glyph shape and the color, at several sizes, so display scaling of 80–150% works.
  If no picture matches, for example in another theme or with the grey arrow during an upload,
  Autobid uses the rightmost round button inside the chat box.
* **Chat box:** the smallest shape around the send button that stands out from the page
  background. This works for the dark theme's filled box and the light theme's outlined box.
* Detection runs only until both are found, then they're locked.

If something is outlined wrongly, use **Pick chat box** or **Pick send button** and click it
yourself. **Detect again** brings ChatGPT to the front and detects from scratch.

## Files

```
main.py                 start the app
autobid2/app.py         main window, click-to-target, detection loop, Run controls
autobid2/runner.py      the Run steps (worker thread)
autobid2/jd_extract.py  cleans the copied page into the job description
autobid2/ocr.py         reads the words on the screen (Windows built-in OCR)
autobid2/uia.py         page area and fallback reading (Windows UI Automation)
autobid2/attach_logic.py picks the resume upload button; checks the upload shows
autobid2/profile.py     reads profile.txt
autobid2/form_logic.py  answers from the profile, ChatGPT prompt, matching answers to options
autobid2/form_uia.py    reads and fills the form (Windows UI Automation)
autobid2/form_vision.py reads and fills the form from the screen (OCR + picture analysis)
autobid2/bridge.py      local link to the Autobid Fill extension (127.0.0.1:47821)
chrome_extension/       the Autobid Fill extension (form_core.js = read / fill / attach)
tests/web/              a React application form + Playwright scripts that test the extension
autobid2/json_extract.py finds and validates the JSON in the copied text
autobid2/blake_bridge.py runs Blake's Alt+Q with Blake's own code
autobid2/config.py      settings (config.json)
autobid2/overlay.py     the colored rectangles (transparent click-through windows)
autobid2/detect.py      finds the chat box and send button in a screenshot
autobid2/winapi.py      Windows calls: window under the mouse, real window bounds, z-order
templates/              pictures of ChatGPT's send button
tests/                  detection tests (py -3 -m unittest discover -s . -p "test_*.py")
```
